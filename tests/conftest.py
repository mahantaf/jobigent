"""Shared fixtures. Every test runs offline: opening a socket fails the test, no reader ever sleeps, no model is
called, and every database is a scratch file."""

import json
import socket
from pathlib import Path

import httpx
import pytest

from jobagent import ats, db, jobs, llm
from jobagent.agents import poll
from jobagent.ats import eightfold, sites, workday, ycombinator
from jobagent.yamlio import load_yaml

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
EXAMPLE = ROOT / "examples" / "candidate"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """No network and no waiting: a real connection raises, the pace's sleep returns at once, and each test starts
    with no pace remembered."""
    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    for module in (sites, ycombinator, workday, eightfold):
        monkeypatch.setattr(module, "sleep", lambda seconds: None)
    sites.reset()
    ycombinator.reset()
    yield
    sites.reset()
    ycombinator.reset()


@pytest.fixture(autouse=True)
def fenced(monkeypatch, tmp_path):
    """No test touches a database or a key outside its own folder: the default database is a scratch file, no key
    is set, no recordings and no transport are left over from another test, and no lane is set."""
    monkeypatch.setenv("JOBAGENT_DB", str(tmp_path / "scratch.db"))
    monkeypatch.delenv("JOBAGENT_CONFIG", raising=False)
    monkeypatch.delenv(llm.KEY_ENV, raising=False)
    monkeypatch.setattr(llm, "REPLAY_DIR", None)
    monkeypatch.setattr(llm, "RECORD_DIR", None)
    monkeypatch.setattr(poll, "TRANSPORT", None)
    monkeypatch.setattr(jobs, "LANE", None)
    monkeypatch.setattr(db, "busy_sleep", lambda seconds: None)


@pytest.fixture
def conn(tmp_path):
    """A migrated scratch database."""
    c = db.connect(tmp_path / "test.db")
    db.migrate(c)
    yield c
    c.close()


@pytest.fixture
def own_config(monkeypatch, tmp_path):
    """A copy of the example candidate's folder a test may edit, set as the folder the code reads."""
    import shutil
    folder = tmp_path / "candidate"
    shutil.copytree(EXAMPLE, folder)
    monkeypatch.setenv("JOBAGENT_CONFIG", str(folder))
    return folder


@pytest.fixture
def board():
    """A hand-written board reply by name, parsed."""
    return lambda name: json.loads((FIXTURES / "ats" / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture
def served():
    """An ats.client whose every request is answered by `handler`, and the list of requests it saw."""
    def make(handler):
        seen = []

        def record(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return handler(request)
        return ats.client(httpx.MockTransport(record)), seen
    return make


@pytest.fixture
def ledger():
    """The example candidate's ledger, read fresh so a test may change it."""
    return load_yaml((EXAMPLE / "claims.yaml").read_text(encoding="utf-8"))


@pytest.fixture
def bank_path():
    return str(EXAMPLE / "bullets.tex")


@pytest.fixture
def candidate_path():
    return str(EXAMPLE / "candidate.md")
