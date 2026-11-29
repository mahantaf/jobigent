"""What the search platforms share (ats/sites.py): one request at a time to a site, a 429's wait, and the stop."""

import types

import httpx
import pytest

from jobagent import ats
from jobagent.ats import sites


def platform(now, slept):
    """A platform's pace knobs on a clock the test holds: sleeping moves the clock and is recorded."""
    def sleep(seconds):
        slept.append(seconds)
        now[0] += seconds
    return types.SimpleNamespace(GAP=1.0, RETRY_AFTER=600, MAX_WAIT=600, clock=lambda: now[0], sleep=sleep)


def test_requests_to_one_host_wait_for_the_gap_and_other_hosts_do_not():
    now, slept = [100.0], []
    p = platform(now, slept)
    sites.pace("careers.northwind.example", p)
    now[0] = 100.4
    sites.pace("careers.tidewater.example", p)
    assert slept == []
    sites.pace("careers.northwind.example", p)
    assert slept == [pytest.approx(0.6)]


def test_a_429_is_sent_once_more_after_its_wait(served):
    now, slept = [0.0], []
    replies = iter([httpx.Response(429, headers={"retry-after": "30"}), httpx.Response(200, json={"ok": True})])
    client, seen = served(lambda request: next(replies))
    status, body = sites.fetch(client, "https://careers.northwind.example/api", platform=platform(now, slept))
    assert status == 200 and sites.as_json(status, body, "search") == {"ok": True}
    assert slept == [30.0] and len(seen) == 2


def test_a_second_429_or_a_long_wait_stops_the_read(served):
    now, slept = [0.0], []
    client, _ = served(lambda request: httpx.Response(429))
    with pytest.raises(sites.Stopped, match="twice in a row") as e:
        sites.fetch(client, "https://careers.northwind.example/api", platform=platform(now, slept))
    assert e.value.status == 429 and slept == [600.0]     # no Retry-After: the platform's own wait
    client, _ = served(lambda request: httpx.Response(429, headers={"retry-after": "7200"}))
    with pytest.raises(sites.Stopped, match="over 600s"):
        sites.fetch(client, "https://careers.northwind.example/api", platform=platform(now, []))


def test_a_link_keeps_its_own_query_and_params_are_added_after():
    assert sites.address("https://x.example/search?team=eng&team=data", [("start", "10")]) == \
        "https://x.example/search?team=eng&team=data&start=10"
    assert sites.address("https://x.example/search", [("q", "back end")]) == "https://x.example/search?q=back+end"
    assert sites.address("https://x.example/search?q=a") == "https://x.example/search?q=a"


def test_as_json_refuses_other_statuses_and_other_bodies():
    with pytest.raises(ats.BoardError, match="search: HTTP 500") as e:
        sites.as_json(500, b"", "search")
    assert e.value.status == 500
    with pytest.raises(ats.BoardError, match="unexpected response"):
        sites.as_json(200, b"<html>", "search")


def test_no_answer_is_a_board_error(served):
    def down(request):
        raise httpx.ReadTimeout("timed out", request=request)
    client, _ = served(down)
    with pytest.raises(ats.BoardError) as e:
        sites.fetch(client, "https://careers.northwind.example/api", platform=platform([0.0], []))
    assert e.value.answered is False
