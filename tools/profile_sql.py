#!/usr/bin/env python3
"""
profile_sql.py: every SQL statement one GET makes, with the bytes of the database it asks and its time, the largest first
(docs/architecture.md §5, The time budget; docs/build-guide.md, The read budget; issue 1820).

    python -m tests.read_budget 2000 out/seed-2000.db              # a seeded database, the guard's own
    python tools/profile_sql.py out/seed-2000.db /api/stats
    python tools/profile_sql.py out/seed-2000.db '/api/costs?days=7' --top 20 --chars 400

DB is a scratch database or a sqlite3 .backup copy, never a checkout's data/pipeline.db: it refuses that one. The bytes
are Linux's `rchar` around the statement and its rows, as tests/read_budget.py counts a whole request, so the statement
at the top of a read over its budget is the one to change. The API runs in this process under the tests' policy file,
with no worker, no model call and no key. Run it in the project's venv, from the repository's root.
"""

import argparse
import os
import sqlite3
import sys
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MB = 1_000_000


class Rows(list):
    """A statement's rows, read already, answering as its cursor would."""

    def fetchone(self):
        return self.pop(0) if self else None

    def fetchall(self):
        rows = list(self)
        self.clear()
        return rows


@contextmanager
def logged(asked, log: list):
    """Inside, every statement a new connection runs adds (bytes asked, seconds, its words) to `log`; `asked` gives the
    bytes this process has asked of its files so far. A connection by URI, the API's own watch, is left alone."""
    class Logged(sqlite3.Connection):
        def execute(self, sql, *args):
            before, began = asked(), time.perf_counter()
            cursor = super().execute(sql, *args)
            rows = Rows(cursor.fetchall()) if sql.lstrip().upper().startswith(("SELECT", "WITH")) else None
            log.append((asked() - before, time.perf_counter() - began, " ".join(sql.split())))
            return cursor if rows is None else rows

    real = sqlite3.connect

    def connect(*args, **options):
        if options.get("factory") in (None, sqlite3.Connection) and not options.get("uri"):
            options["factory"] = Logged
        return real(*args, **options)
    sqlite3.connect = connect
    try:
        yield
    finally:
        sqlite3.connect = real


def profile(path: Path, route: str) -> tuple[list[tuple[int, float, str]], float]:
    """(each statement of GET `route` over the database at `path`, the largest first; the request's seconds). It is asked
    once before, for Python's imports, and the API's kept reads are dropped, as any write drops them."""
    from fastapi.testclient import TestClient
    from jobagent import api, db
    client = TestClient(api.create_app(path), base_url="http://127.0.0.1")   # not entered: no migration and no keeper
    log: list = []
    with logged(lambda: api.io_read()[1], log):
        for _ in range(2):
            db._KEPT.clear()
            log.clear()
            began = time.perf_counter()
            reply = client.get(route)
            wall = time.perf_counter() - began
            if reply.status_code != 200:
                raise SystemExit(f"GET {route} answered {reply.status_code}: {reply.text[:300]}")
    return sorted(log, reverse=True), wall


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Every SQL statement one GET makes, with the bytes it asks and its time.")
    ap.add_argument("db", type=Path, help="a scratch database or a .backup copy")
    ap.add_argument("route", help="the path a page asks, its query included")
    ap.add_argument("--top", type=int, default=6, help="statements to print (6)")
    ap.add_argument("--chars", type=int, default=230, help="characters of each statement (230)")
    a = ap.parse_args(argv)
    if not a.db.is_file():
        raise SystemExit(f"no database at {a.db}")
    if a.db.resolve().name == "pipeline.db":
        raise SystemExit(f"{a.db} is a checkout's own database: profile a sqlite3 .backup copy of it")
    from jobagent import api, llm
    if held := [name for name in (llm.KEY_ENV, llm.GATEWAY_KEY_ENV) if name in os.environ]:
        raise SystemExit(f"{' and '.join(held)} is in the environment: unset it first")
    if api.io_read() is None:
        raise SystemExit("this needs Linux's /proc/self/io")
    kept, llm.PROFILE_PATH = llm.PROFILE_PATH, ROOT / "tests" / "fixtures" / "profile_policy.yaml"
    try:
        log, wall = profile(a.db, a.route)
    finally:
        llm.PROFILE_PATH = kept
    print(f"{a.route}: {len(log)} statements, {sum(b for b, _, _ in log) / MB:.1f} MB asked of the database, "
          f"{sum(s for _, s, _ in log) * 1000:.0f} ms in SQL of {wall * 1000:.0f} ms")
    for asked, seconds, sql in log[:a.top]:
        print(f"  {asked / MB:8.2f} MB {seconds * 1000:7.0f} ms  {sql[:a.chars]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
