"""What a bench run does before its first page, done once in a test process (issue 1560). A module's fixture:

    pytest_plugins = ("tests.bench_once",)
    pytestmark = pytest.mark.usefixtures("bench_once")

Under it db.migrate fills an empty scratch database from conftest's `migrated` template, the same schema and rows its
migrations would write one by one, and runs the real migrations on any other; and bench.bank_source asks git about a
bank's folder once, since no test changes this checkout's commit or its bank. tests/test_db.py and the tests of a
migration take neither. PYTEST_DONT_REWRITE: modules import it before pytest takes it as a plugin."""

import sqlite3
from pathlib import Path

import pytest

from jobagent import bench, db


def from_template(real, template):
    """`real`, db.migrate, but an empty database, with no path of its own to read, is copied from `template`."""
    def migrate(conn, **paths):
        empty = not paths and not conn.in_transaction and not conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] \
            and conn.execute("PRAGMA user_version").fetchone()[0] == 0
        if not empty:
            return real(conn, **paths)
        template.backup(conn)
        return conn.execute("PRAGMA user_version").fetchone()[0]

    return migrate


def bank_asked_once(real):
    kept = {}

    def bank_source(latex_dir):
        folder = str(Path(latex_dir).resolve())
        if folder not in kept:
            kept[folder] = real(latex_dir)
        return kept[folder]

    return bank_source


@pytest.fixture(scope="session")
def bench_kept(migrated):
    """The two, the bank's own folder already asked about, so the test map gives each test under it bank_source, as
    `migrated` gives it db.migrate."""
    template = sqlite3.connect(migrated, check_same_thread=False)
    source = bank_asked_once(bench.bank_source)
    source(db.ROOT / "config" / "latex")
    yield from_template(db.migrate, template), source
    template.close()


@pytest.fixture(scope="module")
def bench_once(bench_kept):
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(db, "migrate", bench_kept[0])
        mp.setattr(bench, "bank_source", bench_kept[1])
        yield
