"""A locked database delays the worker and never ends it. Tests docs/architecture.md §1 (Transactions)
and §2.1 (The claim): the worker's connection is patient, every other connection fails fast."""

import shutil
import sqlite3

import pytest

from jobagent import db, jobs, worker


@pytest.fixture
def two(tmp_path, migrated):
    """The worker's patient connection and a second connection, as cli backlog-hold would hold one, on one file, a copy
    of the migrated template (issue 242). The worker's busy_timeout is 0, so each try fails at once and the test waits
    on no clock."""
    path = tmp_path / "pipeline.db"
    shutil.copyfile(migrated, path)
    patient, other = db.connect(path, patient=True), db.connect(path)
    patient.execute("PRAGMA busy_timeout = 0")
    other.execute("PRAGMA busy_timeout = 0")
    yield patient, other
    patient.close()
    other.close()


def test_the_worker_waits_on_a_write_held_across_its_claim_and_then_claims(two, monkeypatch, capsys):
    patient, other = two
    monkeypatch.setattr(jobs, "HANDLERS", {"poll_all": "jobagent.agents.poll:run"})
    queued = jobs.enqueue(patient, "poll_all", {})
    other.execute("BEGIN IMMEDIATE")                 # a second connection's write, held open
    other.execute("UPDATE job SET priority = priority WHERE id = ?", (queued,))
    waits = []

    def sleep(seconds):                              # the other writer commits while the worker waits
        waits.append(seconds)
        if len(waits) == 3:
            other.execute("COMMIT")

    monkeypatch.setattr(db, "busy_sleep", sleep)
    claimed = jobs.claim(patient)
    assert claimed["id"] == queued and claimed["state"] == "running"
    assert waits == [1, 2, 4]                        # doubling from BUSY_WAIT_FIRST
    log = capsys.readouterr().out.splitlines()
    assert log == [f"database busy at BEGIN IMMEDIATE: waiting {w} s (try {n})" for n, w in enumerate(waits, 1)]


def test_the_wait_doubles_to_its_cap_and_never_gives_up(two, monkeypatch, capsys):
    patient, other = two
    other.execute("BEGIN IMMEDIATE")
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 12:
            other.execute("COMMIT")

    monkeypatch.setattr(db, "busy_sleep", sleep)
    with db.transaction(patient):
        patient.execute("SELECT 1")
    assert waits == [1, 2, 4, 8, 16, 32, 60, 60, 60, 60, 60, 60] and max(waits) == db.BUSY_WAIT_CAP


def test_any_other_connection_still_fails_fast_on_a_locked_database(two, monkeypatch):
    """What the worker did on Nov 2, and what the API and the CLI still do: so the tests above can fail."""
    patient, other = two
    impatient = db.connect(patient.execute("PRAGMA database_list").fetchone()[2])
    impatient.execute("PRAGMA busy_timeout = 0")
    other.execute("BEGIN IMMEDIATE")
    monkeypatch.setattr(db, "busy_sleep", lambda s: pytest.fail("an impatient connection never waits"))
    with pytest.raises(sqlite3.OperationalError, match="database is locked"):
        with db.transaction(impatient):
            pass
    other.execute("ROLLBACK")
    impatient.close()


def test_any_other_error_at_begin_still_raises_on_the_patient_connection(two, monkeypatch):
    patient, _ = two
    patient.execute("BEGIN")                         # BEGIN inside a transaction: an error, not a lock
    monkeypatch.setattr(db, "busy_sleep", lambda s: pytest.fail("only a locked database is waited out"))
    with pytest.raises(sqlite3.OperationalError, match="within a transaction"):
        db.begin(patient)
    patient.execute("ROLLBACK")


def test_the_worker_opens_its_connection_patient(monkeypatch, tmp_path):
    opened = {}

    def connect(path, **kw):
        opened.update(kw)
        raise SystemExit("stop here")                # enough: we only need how it was opened

    monkeypatch.setattr(worker, "start_errors", lambda lane="main": [])
    monkeypatch.setattr(worker, "hold_lock", lambda path, lane="main": None)
    monkeypatch.setattr(db, "connect", connect)
    with pytest.raises(SystemExit):
        worker.main(tmp_path / "pipeline.db")
    assert opened == {"patient": True}
