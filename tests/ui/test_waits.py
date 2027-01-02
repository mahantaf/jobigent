"""
What the user waits for, timed in a real browser (issue 1923; docs/architecture.md §6, The frame, What the user waits for): the build
answered from ui/sample/, one read held back on the server's side, so a slow page and a slow search are each sent once
with their shares, and a fast one, a hidden tab's and a second one in the same minute aren't. The rules one by one:
ui/test/waits.test.ts.
"""

import time

import pytest

from tests.ui.harness import browsers, harness  # noqa: F401

pytestmark = pytest.mark.slow                        # the build, in a real browser

HELD = 1.3                                           # seconds a held read takes: past the second on any machine
ROWS = "#view [data-table]:not([aria-busy]) [data-row]"


def hold(h, part: str, seconds: float = HELD) -> None:
    """Every request whose address holds `part` answered `seconds` late."""
    def late(route):
        time.sleep(seconds)
        h._handle(route)
    h.page.route(lambda url: part in url, late)


def settled(h) -> None:
    """Past the moment a slow wait is sent."""
    h.page.wait_for_timeout(600)


def test_a_slow_page_is_sent_once_with_its_name_and_times_alone(harness):  # noqa: F811
    h = harness(waits=True)
    hold(h, "/api/postings?")
    h.open("#/postings")
    h.page.wait_for_selector(ROWS)
    settled(h)
    (sent,) = [w for w in h.waited if w["page"] == "postings"]
    assert set(sent) == {"page", "kind", "ms", "server_ms", "download_ms", "rest_ms", "bytes"}
    assert sent["kind"] == "open" and sent["ms"] >= HELD * 1000
    assert sent["ms"] == sent["server_ms"] + sent["download_ms"] + sent["rest_ms"]
    assert sent["server_ms"] >= 1000, sent           # the read was held before its first byte
    h.page.evaluate("location.hash = '#/settings'")
    h.page.wait_for_selector("[data-page].set-body")
    h.page.evaluate("location.hash = '#/postings'")  # inside the minute, its rows kept: nothing more
    h.page.wait_for_selector(ROWS)
    settled(h)
    assert len([w for w in h.waited if w["page"] == "postings"]) == 1


def test_a_pages_code_held_back_is_in_its_shares_and_not_the_browsers_own_work(harness):  # noqa: F811
    h = harness(waits=True)
    h.open("#/settings")
    h.page.wait_for_selector("[data-page].set-body")
    settled(h)
    h.waited.clear()
    held = []

    def late(route):                                 # the first file alone is held: the others wait behind it
        if not held:
            time.sleep(HELD)
        held.append(route.request.url)
        h._handle(route)
    h.page.route(lambda url: "/next/assets/" in url, late)   # asked for just before the frame hears of the move
    h.page.evaluate("location.hash = '#/postings'")
    h.page.wait_for_selector(ROWS)
    settled(h)
    assert held, "no code was asked for: the test held nothing"
    (sent,) = [w for w in h.waited if w["page"] == "postings"]
    assert sent["ms"] >= HELD * 1000
    assert sent["server_ms"] + sent["download_ms"] >= 1000 and sent["rest_ms"] < 1000, sent


def test_a_slow_search_is_timed_from_its_last_keystroke_and_holds_no_word(harness):  # noqa: F811
    h = harness(waits=True)
    h.open("#/postings")
    h.page.wait_for_selector(ROWS)
    settled(h)
    h.waited.clear()
    h.page.evaluate("localStorage.removeItem('proof.waited')")
    hold(h, "q=north")
    h.page.locator("[data-search]").press_sequentially("north", delay=20)
    h.page.wait_for_function("() => document.querySelector('[data-table][aria-busy]') !== null")
    h.page.wait_for_selector("#view [data-table]:not([aria-busy])")
    settled(h)
    (sent,) = h.waited
    assert (sent["page"], sent["kind"]) == ("postings", "search") and sent["ms"] >= HELD * 1000
    assert sent["rest_ms"] >= 200, sent              # the box waits 220 ms for the user's next key
    assert "north" not in str(sent)


def test_a_page_whose_tab_was_hidden_meanwhile_is_not_sent(harness):  # noqa: F811
    h = harness(waits=True)
    h.open("#/settings")
    settled(h)
    h.waited.clear()
    held = []

    def asked(url: str) -> bool:
        return "/api/postings?" in url
    h.page.route(asked, lambda route: held.append(route))   # answered only once the tab was hidden
    h.page.evaluate("location.hash = '#/postings'")
    h.page.wait_for_selector("#view [data-table][aria-busy]")
    h.page.evaluate("""() => { let state = 'hidden';
        Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => state});
        document.dispatchEvent(new Event('visibilitychange')); state = 'visible'; }""")
    h.page.wait_for_timeout(HELD * 1000)             # long enough to be sent, had the tab not been hidden
    assert held, "no rows were asked for: the test held nothing"
    h.page.unroute(asked)
    for route in held:
        h._handle(route)
    h.page.wait_for_selector(ROWS)
    settled(h)
    assert h.waited == []


def test_the_harness_keeps_a_slow_wait_in_the_page_unless_it_is_asked_for(harness):  # noqa: F811
    h, sent = harness(), []
    h.page.on("request", lambda r: sent.append(r.url) if r.method == "POST" else None)
    hold(h, "/api/postings?")
    h.open("#/postings")
    h.page.wait_for_selector(ROWS)
    settled(h)
    assert h.page.evaluate("localStorage.getItem('proof.waited')")   # timed over a second, and given to fetch
    assert sent == [] and h.waited == []
