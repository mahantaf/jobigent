"""The ycombinator board: a company's jobs page read as its board, at a pace, with only two page kinds ever asked for."""

import html
import json

import httpx
import pytest

from jobagent import ats
from jobagent.ats import ycombinator

BOARD = "https://www.ycombinator.com/companies/lanternfish/jobs"


def page(props: dict) -> str:
    """A page carrying its data the way YC's do: JSON in a data-page attribute."""
    return f'<html><body><div id="app" data-page="{html.escape(json.dumps({"props": props}))}"></div></body></html>'


JOBS = {"company": {"website": "https://lanternfish.example", "one_liner": "Schema diffs for SQLite.",
                    "long_description": "Lanternfish compares two SQLite schemas.", "team_size": 4},
        "jobPostings": [
            {"title": "Backend Engineer", "location": "Remote", "url": "/companies/lanternfish/jobs/aB3-backend-engineer",
             "description": "## What you will do\n\nBuild the **diff** engine &amp; its CLI."},
            {"title": "Designer", "location": None, "url": "/companies/lanternfish/jobs/cD4-designer"},
            {"title": "Broken", "url": "/somewhere/else"}]}


def test_listings_in_the_canonical_shape(served):
    client, seen = served(lambda request: httpx.Response(200, text=page(JOBS)))
    postings, errors = ats.fetch_board("ycombinator", "lanternfish", client=client)
    assert [str(r.url) for r in seen] == [BOARD]
    assert postings[0] == {"title": "Backend Engineer", "location": "Remote", "url": f"{BOARD}/aB3-backend-engineer",
                           "jd": "What you will do\n\nBuild the diff engine & its CLI.", "remote": None,
                           "jd_html": JOBS["jobPostings"][0]["description"]}
    assert postings[1]["jd"] is None                      # no description on the board: its own page is read later
    assert errors == [{"url": None, "error": "ValueError: url: not a YC job page: '/somewhere/else'"}]


def test_the_company_block_keeps_three_fields_only(served):
    client, _ = served(lambda request: httpx.Response(200, text=page(JOBS)))
    _, _, about = ycombinator.board("lanternfish", client=client)
    assert about == {"site": "https://lanternfish.example", "one_liner": "Schema diffs for SQLite.",
                     "description": "Lanternfish compares two SQLite schemas."}


def test_describe_reads_one_job_page(served):
    client, _ = served(lambda request: httpx.Response(200, text=page({"job": {"description": "Write **Go**."}})))
    assert ycombinator.describe(f"{BOARD}/cD4-designer", client=client) == ("Write Go.", "Write **Go**.")
    client, _ = served(lambda request: httpx.Response(200, text=page({"job": {"description": "  "}})))
    with pytest.raises(ats.BoardError, match="description: empty"):
        ycombinator.describe(f"{BOARD}/cD4-designer", client=client)


def test_a_wrong_slug_answers_404(served):
    client, _ = served(lambda request: httpx.Response(404))
    with pytest.raises(ats.BoardError) as e:
        ycombinator.listings("lanternfsh", client=client)
    assert e.value.status == 404


def test_a_429_waits_and_a_second_blocks(served, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(ycombinator, "clock", lambda: now[0])
    client, seen = served(lambda request: httpx.Response(429, headers={"retry-after": "120"}))
    with pytest.raises(ycombinator.Limited) as e:
        ycombinator.listings("lanternfish", client=client)
    assert e.value.retry_after == 120
    with pytest.raises(ycombinator.Limited) as e:         # while the wait runs nothing is sent
        ycombinator.listings("lanternfish", client=client)
    assert e.value.retry_after == 120 and len(seen) == 1
    now[0] = 200.0
    with pytest.raises(ycombinator.Blocked) as e:
        ycombinator.listings("lanternfish", client=client)
    assert e.value.stop() == {"status": 429, "why": "YC answered 429 (too many requests) twice in a row"}


def test_a_403_blocks_at_once(served):
    client, _ = served(lambda request: httpx.Response(403))
    with pytest.raises(ycombinator.Blocked) as e:
        ycombinator.listings("lanternfish", client=client)
    assert e.value.status == 403


def test_only_the_two_page_kinds_are_ever_requested(served):
    client, seen = served(lambda request: httpx.Response(200, text="never sent"))
    assert ycombinator.allowed(BOARD) and ycombinator.allowed(f"{BOARD}/aB3-backend-engineer")
    assert not ycombinator.allowed("https://www.ycombinator.com/companies/lanternfish")
    assert not ycombinator.allowed(f"{BOARD}?page=2")
    with pytest.raises(ycombinator.Refused):
        client.get("https://www.ycombinator.com/companies?batch=all")
    assert seen == []


def test_requests_are_paced(served, monkeypatch):
    now, slept = [10.0], []
    monkeypatch.setattr(ycombinator, "clock", lambda: now[0])
    monkeypatch.setattr(ycombinator, "sleep", slept.append)
    client, _ = served(lambda request: httpx.Response(200, text=page(JOBS)))
    ycombinator.listings("lanternfish", client=client)
    now[0] = 11.5
    ycombinator.listings("lanternfish", client=client)
    assert slept == [ycombinator.GAP - 1.5]
