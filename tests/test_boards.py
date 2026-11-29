"""The three board adapters on hand-written replies, and what a failed board looks like (design, rule 7: an empty
result is a state to explain, never one to accept)."""

import json

import httpx
import pytest

from jobagent import ats
from jobagent.ats import ashby, greenhouse, lever

CANONICAL = {"title", "location", "url", "jd", "remote", "jd_html"}


def test_greenhouse_board_to_the_canonical_shape(board):
    postings, errors = greenhouse.parse(board("greenhouse_board"), "northwind")
    assert [p["title"] for p in postings] == ["Backend Engineer, Dispatch", "Platform Engineer"]
    first = postings[0]
    assert set(first) == CANONICAL
    assert first["url"] == "https://job-boards.greenhouse.io/northwind/jobs/4100001"
    assert first["location"] == "Denver, CO" and first["remote"] is None
    assert "You will build the dispatch API." in first["jd"]
    assert "Python and PostgreSQL" in first["jd"].splitlines()
    assert "track()" not in first["jd"]                   # script text is never shown
    assert first["jd_html"].startswith("<h2>About the role</h2>")


def test_greenhouse_keeps_the_board_when_one_posting_will_not_parse(board):
    postings, errors = greenhouse.parse(board("greenhouse_board"), "northwind")
    assert postings[1]["location"] is None                # an optional field of the wrong type becomes None, noted
    by_url = {e["url"]: e["error"] for e in errors}
    assert by_url["https://job-boards.greenhouse.io/northwind/jobs/4100002"] == "location.name: expected str, got int; set to None"
    assert by_url["https://job-boards.greenhouse.io/northwind/jobs/4100003"] == "ValueError: title: empty"
    assert by_url["https://job-boards.greenhouse.io/northwind/jobs/4100004"].startswith("KeyError")


def test_lever_joins_the_description_its_lists_and_the_closing(board):
    postings, errors = lever.parse(board("lever_board"), "tidewater")
    assert [p["title"] for p in postings] == ["Software Engineer, Evaluation", "Developer Advocate"]
    first = postings[0]
    assert first["url"] == "https://jobs.lever.co/tidewater/0b6f0c1e-1111-4222-8333-444455556666"
    assert first["jd"].split("\n\n")[0] == "Tidewater Labs builds test tooling for LLM products."
    assert "What we look for\nPython" in first["jd"] and first["jd"].endswith("We read every application.")
    assert first["remote"] is False and postings[1]["remote"] is True
    assert "<h3>What you will do</h3>" in first["jd_html"]
    assert errors == [{"url": "https://jobs.lever.co/tidewater/5c5c5c5c-0000-4000-8000-123412341234",
                       "error": "TypeError: descriptionPlain: expected str, got int"}]
    assert lever.apply_url("tidewater", "abc") == "https://jobs.lever.co/tidewater/abc/apply"


def test_ashby_remote_only_from_an_explicit_boolean(board):
    postings, errors = ashby.parse(board("ashby_board"), "northwind")
    assert [(p["title"], p["remote"]) for p in postings] == [("Software Engineer, Routing", False),
                                                            ("Site Reliability Engineer", None)]
    assert postings[0]["jd"] == "Rewrite the route planner as a Go service.\n\nRequirements:\nGo and Kafka."
    assert postings[1]["jd_html"] is None
    assert errors == [{"url": postings[1]["url"], "error": "isRemote: expected bool, got str; set to None"}]


def test_fetch_board_reads_a_board_through_the_one_client(board, served):
    client, seen = served(lambda request: httpx.Response(200, json=board("greenhouse_board")))
    postings, errors = ats.fetch_board("greenhouse", "northwind", client=client)
    assert len(postings) == 2 and len(errors) == 3
    assert str(seen[0].url) == "https://boards-api.greenhouse.io/v1/boards/northwind/jobs?content=true"
    assert seen[0].headers["user-agent"] == ats.USER_AGENT


def test_a_wrong_slug_is_an_error_not_an_empty_board(served):
    client, _ = served(lambda request: httpx.Response(404, json={"status": 404}))
    with pytest.raises(ats.BoardError) as e:
        ats.fetch_board("greenhouse", "nortwind", client=client)
    assert str(e.value) == "HTTP 404" and e.value.status == 404 and e.value.answered is True


def test_an_empty_board_is_valid_and_looks_like_no_openings(served):
    client, _ = served(lambda request: httpx.Response(200, json={"jobs": []}))
    assert ats.fetch_board("ashby", "northwind", client=client) == ([], [])   # the caller counts it; see README, alarms


def test_no_answer_is_told_apart_from_a_bad_answer(served):
    def down(request):
        raise httpx.ConnectError("connection refused", request=request)
    client, _ = served(down)
    with pytest.raises(ats.BoardError) as e:
        ats.fetch_board("lever", "tidewater", client=client)
    assert e.value.answered is False and e.value.status is None

    client, _ = served(lambda request: httpx.Response(200, text="<html>maintenance</html>"))
    with pytest.raises(ats.BoardError) as e:
        ats.fetch_board("lever", "tidewater", client=client)
    assert e.value.answered is True and str(e.value).startswith("unexpected response")


def test_a_board_over_the_size_limit_is_an_error(served, monkeypatch):
    monkeypatch.setattr(ats, "BOARD_LIMIT", 100)
    client, _ = served(lambda request: httpx.Response(200, content=json.dumps({"jobs": [], "pad": "x" * 500}).encode()))
    with pytest.raises(ats.BoardError, match="body over 100 bytes"):
        ats.fetch_board("greenhouse", "northwind", client=client)


def test_a_fetch_past_its_deadline_stops(served, monkeypatch):
    ticks = iter([0, 0, 1000, 1000, 1000])
    monkeypatch.setattr(ats, "clock", lambda: next(ticks))
    client, _ = served(lambda request: httpx.Response(200, json={"jobs": []}))
    with pytest.raises(ats.BoardError, match="deadline"):
        ats.fetch_board("greenhouse", "northwind", client=client)


def test_a_search_platform_is_never_read_as_one_board(served):
    client, _ = served(lambda request: httpx.Response(200, json={}))
    with pytest.raises(ats.BoardError, match="read from its company's searches"):
        ats.fetch_board("workday", "northwind.wd5.myworkdayjobs.com/careers", client=client)
