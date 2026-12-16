"""
Two processes migrating at once (docs/architecture.md §1, Migrations; issue 287): a process whose SQL
migrations stop at a data step runs that step only by the number its own transaction stopped at. When another
process runs the step between the first one's COMMIT and its next statement, the first goes on to the end with
no KeyError, and the step is written once. Deterministic: the second connection runs inside the first's trace
callback, at the first statement after its COMMIT, with no sleep and no thread.
"""

import pytest

from jobagent import db

LATEST = len(db.MIGRATIONS)


@pytest.mark.parametrize("step", sorted(db.DATA_STEPS))
def test_a_data_step_run_by_another_connection_after_the_commit_is_written_once(tmp_path, step):
    path = tmp_path / "pipeline.db"
    first, second = db.connect(path), db.connect(path)
    statements, failures, ran = [], [], []
    stopped = {"at": None, "committed": False}

    def other_process_runs_the_step(sql):
        statements.append(sql)
        if sql.strip() == f"PRAGMA user_version = {step}":
            stopped["at"] = step                     # the first's transaction reached the step
        elif sql.strip() == "COMMIT" and stopped["at"] == step:
            stopped["committed"] = True
        elif stopped["committed"] and not ran:       # the first statement after that COMMIT
            ran.append(step)
            try:
                db._data_step(second, step)
                assert second.execute("PRAGMA user_version").fetchone()[0] == step + 1
            except BaseException as e:               # a trace callback swallows exceptions: recorded instead
                failures.append(e)

    first.set_trace_callback(other_process_runs_the_step)
    try:
        assert db.migrate(first) == LATEST
    finally:
        first.set_trace_callback(None)
    assert ran == [step] and failures == []
    assert first.execute("PRAGMA user_version").fetchone()[0] == LATEST
    # the step's transaction moved user_version past it once, on the second connection; the first wrote nothing
    assert f"PRAGMA user_version = {step + 1}" not in [s.strip() for s in statements]
    first.close()
    second.close()

