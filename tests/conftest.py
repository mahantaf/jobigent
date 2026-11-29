"""Shared fixtures. Every test runs offline: opening a socket fails the test, and no reader ever sleeps."""

import json
import socket
from pathlib import Path

import httpx
import pytest

from jobagent import ats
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
