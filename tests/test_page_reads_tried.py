"""
page_reads.py as the runner's program (issue 1914; docs/server.md, Releases): every read of the consoles' pages asked of
an API that runs, each route that takes words twice more, a 500 or no answer in ten seconds a failure. An API that is a
function here; and once this checkout's own, over a copy of a scratch database, on a free port of this machine.
"""

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from jobagent import keeper, page_reads
from jobagent.page_reads import NO_MATCH, PAGES, WITH_WORDS

BASE = "http://127.0.0.1:1"
REPLIES = {"/api/postings": {"rows": [{"id": 41, "company": "Lattice & Works"}]},
           "/api/applications/page": {"sent": [], "filled": [{"id": 17}]},
           "/api/activity": {"night": {"parked": [{"job_id": 90}]}}}


class API:
    """Answers REPLIES, but `broken` (a function of the url: a status, or an exception to raise), and keeps what it was
    asked; its clock moves a second a read, or `slow`'s seconds."""

    def __init__(self, broken=lambda url: None, replies=REPLIES, slow=lambda url: 1):
        self.broken, self.replies, self.slow, self.asked, self.now = broken, replies, slow, [], 0

    def get(self, url):
        url = url.removeprefix(BASE)
        self.asked.append(url)
        self.now += self.slow(url)
        said = self.broken(url)
        if isinstance(said, Exception):
            raise said
        return said or 200, json.dumps(self.replies.get(urlsplit(url).path, {})).encode() if not said else b"Internal Server Error"

    def tried(self, run=page_reads.try_all, **k):
        return run(BASE, self.get, lambda: self.now, **k)


def words(url: str) -> str | None:
    return parse_qs(urlsplit(url).query).get("q", [None])[0]


def test_every_read_is_asked_and_each_search_with_no_match_and_a_company():
    api = API()
    got = api.tried()
    assert got == {"tried": len(api.asked), "of": len(api.asked), "failed": []}
    listed = {read for page in PAGES.values() for read in page}
    assert {read.url_with({"posting_id": 41, "application_id": 17, "job_id": 90}) for read in listed} <= set(api.asked)
    for route in WITH_WORDS:
        assert {NO_MATCH, "Lattice & Works"} <= {words(url) for url in api.asked if urlsplit(url).path == route}
    assert len(api.asked) == len(listed) + 2 * len(WITH_WORDS)


def test_every_route_that_takes_words_is_named(api):
    takes = {path for path, on in api.app.openapi()["paths"].items()
             for p in on.get("get", {}).get("parameters", []) if (p["in"], p["name"]) == ("query", "q")}
    assert takes == set(WITH_WORDS)


def test_an_empty_database_is_searched_for_what_matches_nothing_alone():
    api = API(replies={})
    assert api.tried()["failed"] == []
    assert sum(words(url) == NO_MATCH for url in api.asked) == len(WITH_WORDS)
    assert "/api/postings/1" in api.asked


def test_a_500_is_named_with_its_url_and_a_404_or_a_409_is_an_answer():
    api = API(lambda url: 500 if words(url) == NO_MATCH and "/search" in url else 409 if "/compare" in url else
              404 if "/jobs/" in url else None)
    got = api.tried()
    assert got["failed"] == [{"url": "/api/search?q=zqxjv+wkqzy", "error": "500 Internal Server Error"}]
    assert got["tried"] == got["of"]


@pytest.mark.parametrize("broken, slow, error", [
    (ConnectionResetError("reset"), 1, "no answer: reset"), (TimeoutError("timed out"), 10, "no answer in 10 s"),
    (None, 11, "no answer in 10 s")])
def test_no_answer_in_ten_seconds_is_a_failure(broken, slow, error):
    api = API(lambda url: broken if "/funnel" in url else None, slow=lambda url: slow if "/funnel" in url else 0)
    assert api.tried()["failed"] == [{"url": "/api/funnel", "error": error}]


def test_it_ends_within_two_minutes_and_says_what_was_left():
    api = API(slow=lambda url: 9)
    got = api.tried()
    assert api.now <= 120 and got["failed"] == [] and got["tried"] == len(api.asked) < got["of"]


def test_it_waits_for_the_api_to_answer_and_one_that_never_does_failed():
    left = [3]

    def starting(url):
        left[0] -= 1
        return ConnectionRefusedError("refused") if left[0] >= 0 else None
    assert API(starting).tried(page_reads.try_at, sleep=lambda s: None)["failed"] == []
    (failed,) = API(lambda url: ConnectionRefusedError("refused")).tried(page_reads.try_at, sleep=lambda s: None)["failed"]
    assert failed == {"url": "/api/meta", "error": "the API didn't answer in 300 s"}


def test_a_tracebacks_last_line_is_the_servers_error():
    text = ("INFO: started\nTraceback (most recent call last):\n  File \"x.py\", line 1, in <module>\n    raise ValueError\n"
            "sqlite3.OperationalError: near \")\": syntax error\n") * 2
    assert page_reads.errors_in(text) == ['sqlite3.OperationalError: near ")": syntax error']


def test_its_reads_write_no_slow_line_and_it_runs_alone_with_the_standard_library():
    assert page_reads.WARM == keeper.WARM_HEADER
    r = subprocess.run([sys.executable, "-I", "-S", page_reads.__file__, "--help"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "--at" in r.stdout                                # -S: no installed package to import


@pytest.mark.slow                                    # a server of its own: over 1.4 s
def test_it_tries_this_checkouts_api_over_a_copy_and_leaves_none(migrated, tmp_path, monkeypatch):
    source, temp = tmp_path / "source.db", tmp_path / "temp"
    source.write_bytes(Path(migrated).read_bytes())
    temp.mkdir()
    for key in ("JOBAGENT_ANTHROPIC_API_KEY", "JOBAGENT_AI_GATEWAY_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    # The lab's run on the server's SQLite preloads that library, which this machine's newer sqlite3 command, the one
    # that makes the copy, can't load (issue 1894): the command goes without it, and the API tried stays on it.
    command = tmp_path / "bin" / "sqlite3"
    command.parent.mkdir()
    command.write_text(f'#!/bin/sh\nunset LD_PRELOAD\nexec "{shutil.which("sqlite3")}" "$@"\n')
    command.chmod(0o755)
    env = {**os.environ, "TMPDIR": str(temp), "PATH": f"{command.parent}{os.pathsep}{os.environ['PATH']}"}
    ask = [sys.executable, "-m", "jobagent.page_reads", "--copy", str(source)]
    r = subprocess.run(ask, capture_output=True, text=True, timeout=120, env=env)
    got = json.loads(r.stdout)
    assert got["failed"] == [] and got["errors"] == [] and got["tried"] == got["of"] > 40
    assert list(temp.glob("jobagent-copy-*")) == []
    with sqlite3.connect(source) as conn:            # a table the search reads is gone: its error is named
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("ALTER TABLE company RENAME TO gone")
    r = subprocess.run(ask, capture_output=True, text=True, timeout=120, env=env)
    got = json.loads(r.stdout)
    assert any(f["url"].startswith("/api/search") and f["error"].startswith("500") for f in got["failed"])
    assert any(re.match(r"sqlite3\.OperationalError: no such table", e) for e in got["errors"])
    r = subprocess.run([*ask[:-1], str(tmp_path / "none.db")], capture_output=True, text=True, timeout=120, env=env)
    assert r.returncode != 0 and "found no database" in r.stderr
