"""
A stop that reaches the API while its start waits for the write lock (docs/architecture.md §1, Storage mechanics;
issue 1614): the wait ends between two tries with no transaction open, a migration that has begun is finished, the
event loop runs meanwhile, and a real server ends within 2 seconds of a SIGTERM. Scratch files only.
"""

import asyncio
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from jobagent import api, db
from tests.ui import load_retry

STEP = ("ALTER TABLE company ADD COLUMN extra TEXT",)
WAITING = "migrate: another process holds the database's write lock"
SERVER = """
import sys
import uvicorn
from jobagent import api, db
db.MIGRATIONS = db.MIGRATIONS + [("ALTER TABLE company ADD COLUMN extra TEXT",)]
uvicorn.run(api.create_app(sys.argv[1]), host="127.0.0.1", port=0)
"""


@pytest.fixture
def held(tmp_path, migrated):
    """A database one migration behind the code each test runs, `other` holding its write lock."""
    path = tmp_path / "pipeline.db"
    shutil.copyfile(migrated, path)
    other = db.connect(path)
    other.execute("BEGIN IMMEDIATE")
    yield SimpleNamespace(path=path, other=other, version=len(db.MIGRATIONS))
    if other.in_transaction:
        other.execute("ROLLBACK")
    other.close()


@pytest.fixture
def behind(held, monkeypatch):
    monkeypatch.setattr(db, "MIGRATIONS", db.MIGRATIONS + [STEP])
    return held


def version(conn):
    return conn.execute("PRAGMA user_version").fetchone()[0]


def test_a_stop_ends_the_wait_with_no_transaction_open_and_nothing_changed(behind, monkeypatch):
    tries, conn = [], db.connect(behind.path)
    monkeypatch.setattr(db, "busy_sleep", tries.append)
    with pytest.raises(db.Stopped):
        db.migrate(conn, stop=lambda: len(tries) == 3)
    assert len(tries) == 3 and not conn.in_transaction and version(conn) == behind.version
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    conn.close()


def test_a_stop_never_cuts_a_migration_that_has_the_lock(behind):
    behind.other.execute("ROLLBACK")
    conn = db.connect(behind.path)
    assert db.migrate(conn, stop=lambda: True) == behind.version + 1 == version(conn)
    conn.close()


def test_the_stop_is_read_from_the_server_whose_handler_takes_the_signal(monkeypatch):
    class Server:
        should_exit = False

        def handle_exit(self, sig, frame):
            self.should_exit = True

    server = Server()
    monkeypatch.setattr(api.signal, "getsignal", lambda sig: server.handle_exit)
    assert not api.server_stopping()
    server.handle_exit(signal.SIGTERM, None)
    assert api.server_stopping()
    monkeypatch.setattr(api.signal, "getsignal", lambda sig: signal.SIG_DFL)      # no uvicorn: never stopping
    assert not api.server_stopping()


def test_the_event_loop_runs_while_the_start_waits_and_one_thread_has_the_connection(behind, monkeypatch):
    waiting, threads, connect = threading.Event(), [], db.connect

    def sleep(seconds):
        threads.append(threading.current_thread())
        waiting.set()
        time.sleep(0.005)

    def connecting(*args, **kwargs):
        threads.append(threading.current_thread())
        return connect(*args, **kwargs)

    monkeypatch.setattr(db, "busy_sleep", sleep)
    monkeypatch.setattr(db, "connect", connecting)
    app = api.create_app(behind.path)

    async def run():
        async def release():                           # it runs only if the wait leaves the loop free
            while not waiting.is_set():
                await asyncio.sleep(0.001)
            behind.other.execute("ROLLBACK")

        task = asyncio.create_task(release())
        async with app.router.lifespan_context(app):
            assert version(behind.other) == behind.version + 1
        await task

    asyncio.run(run())
    assert len(set(threads)) == 1 and threads[0] is not threading.main_thread()


def test_a_canceled_start_leaves_no_thread_waiting(behind, monkeypatch):
    waiting = threading.Event()

    def sleep(seconds):
        waiting.set()
        time.sleep(0.005)

    monkeypatch.setattr(db, "busy_sleep", sleep)
    app = api.create_app(behind.path)

    async def run():
        async def start():
            async with app.router.lifespan_context(app):
                pytest.fail("the lock is still held")

        task = asyncio.create_task(start())
        while not waiting.is_set():
            await asyncio.sleep(0.001)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())                                 # returns only once its threads have ended
    assert behind.other.in_transaction and version(behind.other) == behind.version


@pytest.fixture
def server(held, tmp_path):
    """A real uvicorn on the held database, its code one migration ahead, up to the line that says it waits."""
    log = tmp_path / "server.log"
    with open(log, "wb") as out:
        process = subprocess.Popen([sys.executable, "-c", SERVER, str(held.path)], cwd=db.ROOT, stdout=out,
                                   stderr=subprocess.STDOUT)

    def says(words, seconds=30):
        end = time.monotonic() + seconds
        while time.monotonic() < end and process.poll() is None:
            if re.search(words, log.read_text()):
                return True
            time.sleep(0.02)
        return bool(re.search(words, log.read_text()))

    try:
        load_retry.holds(says(re.escape(WAITING)), "the server's start waits for the lock within 30 s")
        yield SimpleNamespace(process=process, says=says, log=log)
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()


@pytest.mark.slow
def test_a_sigterm_during_the_wait_ends_the_server_within_2_seconds(held, server):
    began = time.monotonic()
    server.process.send_signal(signal.SIGTERM)
    code = server.process.wait(30)
    load_retry.within(time.monotonic() - began, high=2, said="the server's end after a SIGTERM during its wait, s")
    log = server.log.read_text()
    assert code == -signal.SIGTERM, log                # as uvicorn's own stop ends, which systemd counts as clean
    assert "told to stop while waiting" in log and "Traceback" not in log and "Uvicorn running" not in log
    assert held.other.in_transaction and version(held.other) == held.version


@pytest.mark.slow
def test_the_server_starts_once_the_lock_goes(held, server):
    held.other.execute("ROLLBACK")
    load_retry.holds(server.says("Uvicorn running"), "the server is up within 30 s of the lock going")
    assert version(held.other) == held.version + 1
    server.process.send_signal(signal.SIGTERM)
    assert server.process.wait(30) == -signal.SIGTERM
