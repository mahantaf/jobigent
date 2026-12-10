"""The job table: claim order, lanes, the handler contract, parking, deferral, retry and recovery (design, §2.1)."""

import pytest

from jobagent import db, jobs


@pytest.fixture
def handlers(monkeypatch):
    """Replace each kind's handler for one test: handlers(poll_all=fn, ...)."""
    def use(**by_kind):
        monkeypatch.setattr(jobs, "handler", lambda kind: by_kind[kind])
    return use


def state(conn, job_id):
    return db.get(conn, "job", job_id)


def test_the_claim_takes_priority_first_then_a_check_then_the_oldest(conn):
    old = jobs.enqueue(conn, "triage_posting", {"posting_id": 1})
    check = jobs.enqueue(conn, "check_evidence", {"posting_id": 1})
    urgent = jobs.enqueue(conn, "poll_all", priority=10)
    assert [jobs.claim(conn)["id"] for _ in range(3)] == [urgent, check, old]
    assert jobs.claim(conn) is None


def test_a_lane_claims_only_its_own_kinds(conn):
    poll = jobs.enqueue(conn, "poll_all")
    triage = jobs.enqueue(conn, "triage_posting", {"posting_id": 1})
    assert jobs.claim(conn, lane=jobs.MAIN) is None
    assert jobs.claim(conn, lane=jobs.TRIAGE, by="triage")["id"] == triage
    assert jobs.claim(conn, lane=jobs.FETCH)["id"] == poll
    assert state(conn, triage)["claimed_by"] == "triage"
    with pytest.raises(ValueError, match="no lane"):
        jobs.claim(conn, lane="night")


def test_a_job_waiting_out_run_after_is_not_claimed(conn):
    jobs.enqueue(conn, "poll_all", run_after="2999-01-01T00:00:00Z")
    assert jobs.claim(conn) is None and jobs.claimable(conn) == 0


def test_a_done_job_enqueues_its_successors_at_its_own_priority(conn, handlers):
    handlers(poll_all=lambda payload, *, conn, job_id: {"new": 1, "enqueue": [
        {"kind": "triage_posting", "payload": {"posting_id": 7}}]})
    parent = jobs.enqueue(conn, "poll_all", priority=5)
    assert jobs.run_next(conn) == parent
    assert state(conn, parent)["state"] == "done" and state(conn, parent)["result"]["new"] == 1
    child = conn.execute("SELECT * FROM job WHERE parent_job_id = ?", (parent,)).fetchone()
    assert (child["kind"], child["priority"], child["state"]) == ("triage_posting", 5, "queued")


def test_needs_input_parks_the_job_with_its_reason(conn, handlers):
    def ask(payload, *, conn, job_id):
        raise jobs.NeedsInput("token_ceiling", detail={"spent": 9})
    handlers(triage_posting=ask)
    job_id = jobs.enqueue(conn, "triage_posting", {"posting_id": 1})
    jobs.run_next(conn)
    row = state(conn, job_id)
    assert row["state"] == "needs_input" and row["result"]["reason"] == "token_ceiling" and row["attempts"] == 0
    assert jobs.claim(conn) is None                                # parked: nothing retries it


def test_a_deferred_job_waits_without_spending_an_attempt(conn, handlers):
    def wait(payload, *, conn, job_id):
        raise jobs.Defer("later", run_after="2999-01-01T00:00:00Z")
    handlers(poll_all=wait)
    job_id = jobs.enqueue(conn, "poll_all")
    jobs.run_next(conn)
    row = state(conn, job_id)
    assert (row["state"], row["attempts"], row["run_after"]) == ("queued", 0, "2999-01-01T00:00:00Z")


def test_a_failing_job_is_retried_with_a_delay_then_fails_for_good(conn, handlers):
    def boom(payload, *, conn, job_id):
        db.begin(conn)                                             # an open transaction is rolled back for it
        raise KeyError("slug")
    handlers(poll_all=boom)
    job_id = jobs.enqueue(conn, "poll_all")
    for attempt in (1, 2):
        jobs.run_next(conn)
        row = state(conn, job_id)
        assert (row["state"], row["attempts"]) == ("queued", attempt) and "KeyError" in row["error"]
        assert jobs.claim(conn) is None                            # run_after is in the future
        conn.execute("UPDATE job SET run_after = NULL WHERE id = ?", (job_id,))
    jobs.run_next(conn)
    assert (state(conn, job_id)["state"], state(conn, job_id)["attempts"]) == ("failed", 3)
    assert not conn.in_transaction


@pytest.mark.parametrize("result, said", [
    ("done", "not dict"),
    ({"x": {1, 2}}, "does not serialize"),
    ({"enqueue": [{"kind": "send_email", "payload": {}}]}, "is not a"),
    ({"enqueue": [{"kind": "poll_all"}]}, "missing ['payload']"),
    ({"enqueue": [{"kind": "poll_all", "payload": {}, "priority": True}]}, "priority is bool"),
])
def test_a_result_that_breaks_the_contract_fails_without_a_retry(conn, handlers, result, said):
    handlers(poll_all=lambda payload, *, conn, job_id: result)
    job_id = jobs.enqueue(conn, "poll_all")
    jobs.run_next(conn)
    row = state(conn, job_id)
    assert row["state"] == "failed" and said in row["error"]
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == 1     # nothing half-enqueued


def test_a_job_left_running_by_a_crash_is_recovered_by_its_own_lane_only(conn):
    poll = jobs.enqueue(conn, "poll_all")
    triage = jobs.enqueue(conn, "triage_posting", {"posting_id": 1})
    jobs.claim(conn, lane=jobs.FETCH)
    jobs.claim(conn, lane=jobs.TRIAGE)
    assert jobs.recover(conn, jobs.TRIAGE) == [triage]
    assert state(conn, triage)["state"] == "queued" and "crashed" in state(conn, triage)["error"]
    assert state(conn, poll)["state"] == "running"


def test_one_poll_at_a_time(conn):
    first, new = jobs.enqueue_poll(conn)
    assert new and jobs.enqueue_poll(conn) == (first, False)
