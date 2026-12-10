"""The database core: migration, row access, transactions, and the unconditional write of a posting (design, §1 and
§2.3: every discovered posting is stored before anything judges it)."""

import sqlite3

import pytest

from jobagent import db

POSTING = {"title": "Backend Engineer", "location": "Denver, CO", "url": "https://jobs.example/1",
           "jd": "Build things.", "remote": None, "jd_html": "<p>Build things.</p>"}


def company(conn, name="Northwind"):
    return db.insert(conn, "company", {"name": name})


def test_migrate_is_safe_to_run_again(conn):
    assert db.migrate(conn) == len(db.MIGRATIONS)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_a_database_newer_than_the_code_is_refused(conn):
    conn.execute(f"PRAGMA user_version = {len(db.MIGRATIONS) + 1}")
    with pytest.raises(RuntimeError, match="this code knows"):
        db.migrate(conn)


def test_json_columns_are_encoded_and_decoded_in_one_place(conn):
    job_id = db.insert(conn, "job", {"kind": "poll_all", "payload": {"a": [1, 2]}})
    assert db.get(conn, "job", job_id)["payload"] == {"a": [1, 2]}
    assert conn.execute("SELECT payload FROM job").fetchone()[0] == '{"a": [1, 2]}'


def test_unknown_columns_tables_and_rows_are_refused(conn):
    with pytest.raises(ValueError, match="no columns"):
        db.insert(conn, "company", {"name": "x", "mood": "good"})
    with pytest.raises(ValueError, match="no such table"):
        db.get(conn, "sqlite_master", 1)
    with pytest.raises(db.MissingRow):
        db.update(conn, "company", 99, {"name": "x"})
    with pytest.raises(ValueError, match="no columns to update"):
        db.update(conn, "company", 1, {})


def test_stamp_takes_the_statements_own_clock(conn):
    cid = company(conn)
    db.update(conn, "company", cid, {"resolved_at": db.STAMP, "last_polled_at": db.STAMP})
    row = db.get(conn, "company", cid)
    assert row["resolved_at"] == row["last_polled_at"] and row["resolved_at"].endswith("Z")


def test_a_transaction_rolls_back_whole_and_an_inner_one_joins(conn):
    with pytest.raises(RuntimeError):
        with db.transaction(conn):
            company(conn, "kept?")
            with db.transaction(conn):
                company(conn, "also?")
            raise RuntimeError("stop")
    assert conn.execute("SELECT count(*) FROM company").fetchone()[0] == 0
    assert not conn.in_transaction


def test_the_schema_refuses_a_verdict_or_state_it_does_not_know(conn):
    pid = db.add_postings(conn, company(conn), [POSTING], source="poll")["new"][0]
    with pytest.raises(sqlite3.IntegrityError):
        db.update(conn, "posting", pid, {"triage_verdict": "maybe"})
    with pytest.raises(sqlite3.IntegrityError):
        db.update(conn, "posting", pid, {"triage_score": 101})


def test_a_posting_is_stored_untriaged_and_never_twice(conn):
    cid = company(conn)
    first = db.add_postings(conn, cid, [POSTING], source="poll")
    again = db.add_postings(conn, cid, [POSTING], source="poll")
    assert len(first["new"]) == 1 and again == {"new": [], "seen": 1}
    row = db.get(conn, "posting", first["new"][0])
    assert row["state"] == "discovered" and row["triage_verdict"] is None and row["jd_text"] == "Build things."
    assert row["triage_flags"] == [] and row["triage_fields"] == {}


def test_a_rejected_posting_that_expires_comes_back_rejected_not_new(conn):
    cid = company(conn)
    pid = db.add_postings(conn, cid, [POSTING], source="poll")["new"][0]
    db.update(conn, "posting", pid, {"triage_verdict": "skip", "state": "rejected"})
    other = {**POSTING, "url": "https://jobs.example/2"}
    assert db.expire_missing(conn, "https://jobs.example/", {other["url"]}) == 1
    assert db.get(conn, "posting", pid)["state"] == "expired"
    db.add_postings(conn, cid, [POSTING], source="poll")
    assert db.get(conn, "posting", pid)["state"] == "rejected"      # its verdict was kept, so no second model call
    assert db.untriaged(conn) == []


def test_a_board_that_lists_nothing_expires_nothing(conn):
    db.add_postings(conn, company(conn), [POSTING], source="poll")
    assert db.expire_missing(conn, "https://jobs.example/", set()) == 0


def test_seeding_reads_names_and_links_and_reports_bad_lines(conn, tmp_path):
    seeds = tmp_path / "seeds.txt"
    seeds.write_text("# a comment\nNorthwind https://job-boards.greenhouse.io/northwind\nTidewater Labs\n"
                     "https://nameless.example\nBad Link https://\n", encoding="utf-8")
    errors = []
    assert len(db.seed_companies(conn, seeds, errors=errors)) == 2
    assert [e["error"] for e in errors] == ["a URL with no name before it", "a URL with no host"]
    assert db.seed_companies(conn, seeds) == []                     # the same list again inserts nothing
    assert db.company_by_name(conn, "tidewater labs")["careers_url"] is None


def test_a_board_link_resolves_its_company_and_one_board_has_one_company(conn, tmp_path):
    seeds = tmp_path / "seeds.txt"
    seeds.write_text("Northwind https://job-boards.greenhouse.io/northwind\nNorthwind Two https://boards.greenhouse.io/Northwind\n"
                     "Somewhere https://somewhere.example/careers\n", encoding="utf-8")
    db.seed_companies(conn, seeds)
    assert len(db.resolve_from_links(conn)) == 1
    first = db.company_by_slug(conn, "greenhouse", "NORTHWIND")
    assert first["name"] == "Northwind" and first["resolution_method"] == "manual"
    assert db.company_by_name(conn, "Somewhere")["ats_slug"] is None


def test_the_empty_board_alarm_reads_the_streak(conn):
    cid = company(conn)
    db.update(conn, "company", cid, {"ats": "greenhouse", "ats_slug": "nortwind", "empty_streak": 3})
    assert db.empty_boards(conn, 4) == []
    assert db.empty_boards(conn, 3)[0]["slug"] == "nortwind"
