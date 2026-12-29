"""
A start while another process holds the write lock (docs/architecture.md §1, Storage mechanics; issue 1558): a
database already at the code's version is opened with no write lock and no check of every table; one that isn't waits
for the lock past 30 seconds, up to db.MIGRATION_WAIT, saying so once, and takes another start's migration as its own.
Two connections on one scratch file and a fake clock: nothing here waits.
"""

import shutil
import sqlite3
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from jobagent import api, db

STEP = ("ALTER TABLE company ADD COLUMN extra TEXT",)
SAID = "migrate: another process holds the database's write lock, waiting for it to end, "


@pytest.fixture
def held(tmp_path, migrated, monkeypatch):
    """A database at the code's version, `other` holding its write lock, and a clock that only busy_sleep moves:
    `at(seconds, do)` runs `do` once the wait has lasted that long."""
    path = tmp_path / "pipeline.db"
    shutil.copyfile(migrated, path)
    other = db.connect(path)
    other.execute("BEGIN IMMEDIATE")
    clock = SimpleNamespace(now=0.0, due=[])

    def sleep(seconds):
        clock.now += seconds
        while clock.due and clock.now >= clock.due[0][0]:
            clock.due.pop(0)[1]()

    monkeypatch.setattr(db, "busy_sleep", sleep)
    monkeypatch.setattr(db, "busy_clock", lambda: clock.now)
    yield SimpleNamespace(path=path, other=other, clock=clock, at=lambda s, do: clock.due.append((s, do)))
    if other.in_transaction:
        other.execute("ROLLBACK")
    other.close()


@pytest.fixture
def behind(held, monkeypatch):
    """The same with one more migration in the code than the database has."""
    monkeypatch.setattr(db, "MIGRATIONS", db.MIGRATIONS + [STEP])
    return held


def start(path, *, patient=False):
    """One service's migrate: the version it came up at and the statements it ran."""
    conn, ran = db.connect(path, patient=patient), []
    conn.set_trace_callback(lambda sql: ran.append(sql.strip()))
    try:
        version = db.migrate(conn)
        conn.set_trace_callback(None)
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == db.BUSY_TIMEOUT_MS
        assert not conn.in_transaction
        return version, ran
    finally:
        conn.close()


@pytest.mark.parametrize("patient", [False, True], ids=["api", "worker"])
def test_a_database_at_its_version_starts_while_another_connection_holds_the_lock(held, patient, capsys):
    version, ran = start(held.path, patient=patient)
    assert version == len(db.MIGRATIONS) and held.other.in_transaction
    assert not [sql for sql in ran if sql.startswith("BEGIN") or "foreign_key_check" in sql]
    assert held.clock.now == 0 and capsys.readouterr().out == ""


def test_the_api_comes_up_while_another_connection_holds_the_lock(held):
    with TestClient(api.create_app(held.path), base_url="http://127.0.0.1") as client:
        assert client.get("/api/meta").status_code == 200
    assert held.other.in_transaction and held.clock.now == 0


@pytest.mark.parametrize("patient", [False, True], ids=["api", "worker"])
def test_a_start_waits_past_30_seconds_for_anothers_migration_and_takes_it(behind, patient, capsys):
    def migrated_by_the_other():
        behind.other.execute(STEP[0])
        behind.other.execute(f"PRAGMA user_version = {len(db.MIGRATIONS)}")
        behind.other.execute("COMMIT")
        behind.other.execute("BEGIN IMMEDIATE")      # the next writer has the lock at once: the start needs none

    behind.at(45, migrated_by_the_other)
    version, ran = start(behind.path, patient=patient)
    assert version == len(db.MIGRATIONS) and 45 <= behind.clock.now < 46
    assert STEP[0] not in ran and "PRAGMA foreign_key_check" not in ran
    (line,) = capsys.readouterr().out.splitlines()   # once, however many tries
    assert line == SAID + ("for as long as it takes" if patient else f"up to {db.MIGRATION_WAIT} s")


def test_a_start_that_waited_out_a_plain_write_migrates_itself(behind):
    behind.at(45, lambda: behind.other.execute("COMMIT"))
    version, ran = start(behind.path)
    assert version == len(db.MIGRATIONS) and 45 <= behind.clock.now < 46
    assert ran.count(STEP[0]) == 1 and ran.count("PRAGMA foreign_key_check") == 1


def test_past_the_limit_the_api_fails_naming_the_wait_and_changes_nothing(behind):
    with pytest.raises(sqlite3.OperationalError, match=f"database is locked.*{db.MIGRATION_WAIT} s"):
        start(behind.path)
    assert db.MIGRATION_WAIT <= behind.clock.now < db.MIGRATION_WAIT + 1
    assert behind.other.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS) - 1


def test_the_worker_waits_past_the_limit(behind):
    behind.at(db.MIGRATION_WAIT + 100, lambda: behind.other.execute("COMMIT"))
    assert start(behind.path, patient=True)[0] == len(db.MIGRATIONS)
    assert behind.clock.now > db.MIGRATION_WAIT


def test_an_owed_step_waits_for_the_lock_and_is_paid_though_the_version_is_current(held):
    held.other.execute("INSERT INTO owed_step (name, why) VALUES ('rescore_reviews', 'the checks')")
    held.other.execute("COMMIT")
    held.other.execute("BEGIN IMMEDIATE")
    held.at(45, lambda: held.other.execute("COMMIT"))
    assert start(held.path)[0] == len(db.MIGRATIONS)
    assert held.clock.now >= 45 and held.other.execute("SELECT count(*) FROM owed_step").fetchone()[0] == 0
