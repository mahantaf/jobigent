"""
Issue 1085: the bell shows the latest few on hover; Needs you closed and not first. Tests docs/architecture.md §6
(Proof, the new interface: Notifications, Tonight; docs/console/notifications.md, frame.md, tonight.md) in a browser on
the harness's fixtures (tests/ui/harness.py), Chromium: a mouse resting on the bell shows the latest few,
moving no focus, and its See all opens the page; a click opens the menu in its place; Tonight's Needs you starts closed
with its count, under Ready to send and Almost ready, and Show opens it. Marked slow: they need the build and a browser.
"""

import json

import pytest

from tests.ui.harness import SAMPLE, browsers, harness  # noqa: F401 (fixtures)
from tests.ui.test_notifications_477 import make, opened

pytestmark = pytest.mark.slow

PEEK = "[data-peek]"
PEEK_SIZE = 3


def sample(name: str) -> dict:
    return json.loads((SAMPLE / f"{name}.json").read_text(encoding="utf-8"))


def test_hovering_the_bell_shows_the_latest_few_and_see_all_opens_the_page(harness):
    h = make(harness)
    page = opened(h)
    data = sample("notifications")
    assert len(data["notifications"]) > PEEK_SIZE
    page.hover("main h1")
    page.hover("[data-bell=rail]")
    page.wait_for_selector(PEEK)
    rows = page.locator(f"{PEEK} [data-note]").evaluate_all("els => els.map(e => e.dataset.note)")
    assert rows == [n["id"] for n in data["notifications"][:PEEK_SIZE]]
    assert data["notifications"][0]["title_said"] in page.inner_text(PEEK)
    assert page.locator(f"{PEEK} .bell-new").inner_text() == f"{data['unread']} new"
    assert page.inner_text(f"{PEEK} [data-all]") == "See all notifications"
    assert page.evaluate("document.activeElement === document.body"), "the hover moved focus"
    assert page.locator("[data-k=bell]").count() == 0, "the hover opened the menu"
    bell = page.eval_on_selector("[data-bell=rail]", "e => e.getBoundingClientRect().toJSON()")
    peek = page.eval_on_selector(PEEK, "e => e.getBoundingClientRect().toJSON()")
    assert abs(peek["left"] - bell["right"] - 8) < 1, "the preview isn't beside the rail's bell"

    page.hover(f"{PEEK} [data-all]")                             # the pointer moves onto it: it stays
    page.wait_for_timeout(400)
    assert page.locator(PEEK).count() == 1
    page.hover("main h1")                                        # and off both: it goes
    page.wait_for_selector(PEEK, state="detached")

    page.hover("[data-bell=rail]")
    page.wait_for_selector(PEEK)
    page.click(f"{PEEK} [data-all]")
    page.wait_for_function("location.hash === '#/notifications'")
    page.wait_for_function("document.querySelector('#view h1')?.textContent === 'Notifications'")
    page.wait_for_selector(PEEK, state="detached")
    assert h.asked("POST", "/api/notifications/read") == 0


def test_a_click_on_the_bell_opens_the_menu_in_the_previews_place(harness):
    h = make(harness)
    page = opened(h)
    page.hover("[data-bell=rail]")
    page.wait_for_selector(PEEK)
    page.click("[data-bell=rail]")
    page.wait_for_selector("[data-k=bell]:not(.out)")
    assert page.locator(PEEK).count() == 0, "the preview stayed under the menu"


def test_needs_you_starts_closed_with_its_count_under_the_ready_lanes(harness):
    h = make(harness)
    page = opened(h)
    page.wait_for_selector("[data-section=needs]")
    needs = sample("tonight")["needs"]
    order = page.locator("#view .tn-main [data-section]").evaluate_all("els => els.map(e => e.dataset.section)")
    assert order.index("needs") > order.index("ready") and order.index("needs") > order.index("almost"), order
    assert order[0] == "headline" and order[1] != "needs", order
    assert page.inner_text("#tn-h-needs") == f"Needs you {len(needs)}"
    assert page.locator("[data-section=needs] .tn-card").count() == 0
    toggle = "[data-section=needs] [data-needs-toggle]"
    assert (page.inner_text(toggle), page.get_attribute(toggle, "aria-expanded")) == ("Show", "false")
    filled = page.locator("#view [data-kind=filled]")
    assert filled.count() == 1 and filled.first.evaluate("e => !!e.closest('[data-section=ready]')")
    page.click(toggle)
    page.wait_for_selector("[data-section=needs] .tn-card")
    assert page.locator("[data-section=needs] .tn-card").count() == len(needs)
    assert (page.inner_text(toggle), page.get_attribute(toggle, "aria-expanded")) == ("Hide", "true")
    assert page.locator("#view [data-kind=filled]").count() == 1
    page.click(toggle)
    page.wait_for_selector("[data-section=needs] .tn-card", state="detached")
