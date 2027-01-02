"""
Issue 858: the top bar shows only what the user started (docs/architecture.md §6, Proof, the new interface: Progress and
loading; docs/console/progress.md), on the harness's fixtures (tests/ui/harness.py) in Chromium, on the page's own
paused clock. Tonight's timed refresh of GET /api/tonight, held 400 ms of the page's clock, never turns the bar on; a
move to Activity, its code already loaded and its reply already kept, still shows the bar for as long as the read the
page asks as it opens is held. Marked slow: they need the build and a browser.
"""

import time

import pytest

from tests.ui.harness import browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

BAR = ".topprog"
OFF = "document.querySelector('.topprog')?.dataset.busy === 'off'"
# Every state the bar takes, from before the app runs.
WATCH = """
window.__busy = [];
new MutationObserver((changes) => {
  for (const c of changes) window.__busy.push(c.target.getAttribute('data-busy'));
}).observe(document, { subtree: true, attributes: true, attributeFilter: ['data-busy'] });
"""


def held(page, path: str) -> list:
    """`GET path` held until the test lets it go: the routes held, in order."""
    waiting: list = []
    page.route(f"**{path}", lambda route: waiting.append(route))
    return waiting


def run(page, ms: int, step: int = 50) -> None:
    """Runs the page's clock on `ms`, a step at a time, each step given a moment of real time."""
    for _ in range(ms // step):
        page.clock.run_for(step)
        page.wait_for_timeout(10)
    page.clock.run_for(ms % step)
    page.wait_for_timeout(30)


def settled(page, what: str, steps: int = 200) -> None:
    for _ in range(steps):
        if page.evaluate(OFF) and page.evaluate("document.getElementById('view')?.dataset.phase === 'showing'"):
            return
        page.clock.run_for(16)
        page.wait_for_timeout(16)
    raise AssertionError(f"the page never settled after {what}")


def until_held(page, waiting: list, what: str) -> None:
    for _ in range(250):
        if waiting:
            return
        page.wait_for_timeout(20)
    raise AssertionError(f"the page never asked for {what}")


def start(harness):
    h = harness("chromium", clock=True)
    h.page.add_init_script(WATCH)
    h.page.clock.pause_at(time.time() + 60)
    page = h.open("#/tonight")
    settled(page, "opening Tonight")
    return h, page


def test_a_timed_refresh_of_400_ms_shows_no_bar(harness):
    h, page = start(harness)
    asked = h.asked("GET", "/api/tonight")
    assert asked >= 1, "Tonight never read GET /api/tonight"
    before = len(page.evaluate("window.__busy"))
    waiting = held(page, "/api/tonight")
    run(page, 5_000)                                     # Tonight's timer: every 5 s
    until_held(page, waiting, "GET /api/tonight on its timer")
    run(page, 400)
    assert page.get_attribute(BAR, "data-busy") == "off", "a timed refresh 400 ms in turned the bar on"
    for route in list(waiting):
        route.fallback()
    waiting.clear()
    run(page, 600)
    assert page.evaluate(f"window.__busy.slice({before})").count("on") == 0, "the bar ran on a timed refresh"
    page.unroute("**/api/tonight")


def test_a_move_to_a_page_whose_reply_is_kept_still_shows_the_bar(harness):
    h, page = start(harness)
    page.evaluate("location.hash = '#/activity'")       # its code loaded and its reply kept once
    page.wait_for_selector("main h1:text('Activity')")
    settled(page, "opening Activity")
    page.evaluate("location.hash = '#/tonight'")
    page.wait_for_selector("main h1:text('Tonight')")
    settled(page, "going back to Tonight")
    waiting = held(page, "/api/activity")
    page.evaluate("location.hash = '#/activity'")
    until_held(page, waiting, "GET /api/activity as Activity opens")
    run(page, 1_000)                                     # past any code: the read alone keeps it on
    assert page.get_attribute(BAR, "data-busy") == "on", "a move to Activity, its read held, shows no bar"
    for route in list(waiting):
        route.fallback()
    waiting.clear()
    page.unroute("**/api/activity")
    settled(page, "Activity's read landing")
