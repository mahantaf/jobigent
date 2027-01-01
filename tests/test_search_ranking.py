"""
How a search ranks what holds its words (issue 1965; docs/architecture.md §5, GET /api/search; search_index._find): each
of the index's tables is asked once with bm25, since every such statement counts the words through the whole index, and
the rows are those the postings and the other kinds would give asked apart, at the limits too. And the shelf lays a
source down whole or not at all. No network and no model.
"""

import json

import pytest

from jobagent import db, search_index
from jobagent.search_index import Entry, Shelf, among

TITLES = ("Falcon Engineer", "Engineer", "Senior Falcon Engineer, Payments", "Falcon falcon keeper", "Baker")


@pytest.fixture
def filled(conn):
    """60 postings of 12 companies, some named for the bird, every fifth with an application."""
    with db.transaction(conn):
        for i in range(1, 13):
            conn.execute("INSERT INTO company (id, name) VALUES (?, ?)", (i, f"Falcon {i}" if i % 3 == 0 else f"Heron {i}"))
        for i in range(1, 61):
            conn.execute("INSERT INTO posting (id, company_id, url, title, source, jd_text) VALUES (?, ?, ?, ?, 'poll', ?)",
                         (i, 1 + i % 12, f"https://x.example/{i}", TITLES[i % 5], "a falcon " * (i % 4) + "and a wren"))
            if i % 5 == 0:
                conn.execute("INSERT INTO application (posting_id, resume_path) VALUES (?, ?)", (i, f"out/{i}.pdf"))
    return conn


def apart(conn, table: str, phrase: str, first: int, last: int, leave_out: list[int], most: int) -> list[int]:
    """The ranking a statement of its own gives: the newest `most` in the run of ids, by bm25, then the newest."""
    return [r[0] for r in conn.execute(
        f"""SELECT id FROM (SELECT rowid AS id, bm25({table}) AS score FROM {table} WHERE {table} MATCH ?
              AND rowid BETWEEN ? AND ? AND rowid NOT IN (SELECT value FROM json_each(?)) ORDER BY rowid DESC LIMIT ?)
            ORDER BY score, id DESC""", (phrase, first, last, json.dumps(leave_out), most))]


def ranking_statements(conn, q: str) -> list[str]:
    seen = []
    conn.set_trace_callback(seen.append)
    try:
        search_index.groups(conn, q)
    finally:
        conn.set_trace_callback(None)
    return [s for s in seen if "bm25(" in s]


def test_a_search_counts_its_words_once_in_each_table(filled):
    asked = ranking_statements(filled, "falcon")
    assert [sum(f"bm25({table})" in s for s in asked) for table in ("search_name", "search_text")] == [1, 1]
    asked = ranking_statements(filled, "wren")       # in no name, so the texts give the postings too
    assert sum("bm25(search_text)" in s for s in asked) == 1


@pytest.mark.parametrize("ranked, rest", [(1_000, 5_000), (7, 5_000), (1_000, 4), (9, 3)])
@pytest.mark.parametrize("table", ["search_name", "search_text"])
def test_one_statement_gives_what_two_gave(filled, monkeypatch, table, ranked, rest):
    monkeypatch.setattr(search_index, "RANKED_REST", rest)
    first, last = among("posting")
    out = [first + i for i in (58, 57, 53)]          # left out before the newest are counted
    others, posts = search_index._holding(filled, table, ['"falcon"'], True, ranked + len(out))
    assert search_index._ranked(posts, out, ranked) == apart(filled, table, '"falcon"', first, last, out, ranked) != []
    assert search_index._ranked(others, (), rest) == apart(filled, table, '"falcon"', last + 1, among("company_page")[1], [], rest) != []


def test_only_what_is_asked_for_is_read(filled):
    others, posts = search_index._holding(filled, "search_name", ['"falcon"'], False, 3)
    assert others == [] and len(posts) == 3 and all(i <= among("posting")[1] for i, _ in posts)
    others, posts = search_index._holding(filled, "search_name", ['"falcon"'], True, 0)
    assert posts == [] and others and all(i > among("posting")[1] for i, _ in others)
    assert search_index._holding(filled, "search_name", [], True, 5) == ([], [])


def test_a_posting_shown_as_an_application_leaves_its_place_to_the_next(filled):
    groups = {g["kind"]: g for g in search_index.groups(filled, "engineer")}
    shown = {filled.execute("SELECT posting_id FROM application WHERE id = ?", (r["id"],)).fetchone()[0]
             for r in groups["application"]["rows"]}
    found = [r["id"] for r in groups["posting"]["rows"]]
    assert len(shown) == len(found) == search_index.ROWS and not shown & set(found) and groups["posting"]["more"]


def test_a_source_goes_on_the_shelf_whole_or_not_at_all():
    shelf, good = Shelf(), Entry("story", "nest", "The nest", "a hoatzin", "/you")
    shelf.put("stories", [good, good._replace(id="two")])
    assert not shelf.conn.in_transaction
    with pytest.raises(Exception):
        shelf.put("topics", [good._replace(id="three"), good._replace(id="four", company=object())])
    assert not shelf.conn.in_transaction
    assert shelf.conn.execute("SELECT count(*) FROM record").fetchone()[0] == 2
    assert [r["id"] for r in shelf.groups(("story",), search_index.words("hoatzin"))[0]["rows"]] == ["nest", "two"]
    shelf.conn.close()
