"""tests/bench_once.py gives an empty scratch database what db.migrate gives it, and any other the real migrations
(issue 1560; docs/architecture.md §1)."""

import pytest

from jobagent import db

pytest_plugins = ("tests.bench_once",)


def held(conn) -> tuple:
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
    return ([tuple(r) for r in conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name")],
            {t: conn.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] for t in tables},
            [conn.execute(f"PRAGMA {p}").fetchone()[0] for p in ("user_version", "journal_mode", "foreign_keys", "busy_timeout")])


def test_an_empty_database_ends_as_the_migrations_leave_it(bench_kept, tmp_path):
    real, copied = db.connect(tmp_path / "real.db"), db.connect(tmp_path / "copied.db")
    assert db.migrate(real) == bench_kept[0](copied) == len(db.MIGRATIONS)
    assert held(copied) == held(real)
    db.insert(copied, "company", {"name": "Acme"})   # a writable one of its own: the next copy holds none of it
    again = db.connect(tmp_path / "again.db")
    bench_kept[0](again)
    assert held(again) == held(real)
    for conn in (real, copied, again):
        conn.close()


def test_a_database_that_is_not_empty_takes_the_real_migrations(bench_kept, tmp_path):
    conn = db.connect(tmp_path / "newer.db")
    conn.execute(f"PRAGMA user_version = {len(db.MIGRATIONS) + 1}")
    with pytest.raises(RuntimeError, match="this code knows"):
        bench_kept[0](conn)
    conn.close()
