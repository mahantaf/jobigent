"""
Issue 1084: notifications only for what needs the user, a page at a time. Tests docs/architecture.md §6 (Proof, the new
interface: Notifications; docs/console/notifications.md) in a browser on the harness's fixtures (tests/ui/harness.py),
Chromium: the page opens on its first page, asked with `limit`, says how many show of how many, and Show more asks for
the next with the rows drawn kept in place. Marked slow: they need the build and a browser.
"""

import json

import pytest

from tests.ui.harness import SAMPLE, browsers, harness  # noqa: F401 (fixtures)
from tests.ui.test_notifications_477 import ROUTE, make, opened

pytestmark = pytest.mark.slow

PAGE_SIZE = 20


def sample(name: str) -> dict:
    return json.loads((SAMPLE / f"{name}.json").read_text(encoding="utf-8"))


def many(n: int, total: int) -> dict:
    """`n` of `total` parked jobs, newest first, the first five unread."""
    listed = [{"id": f"job:{9000 - i}:0", "kind": "needs_you", "title_said": f"Company {i}: the tailor stopped",
               "body_said": "It reached its spending cap for one page.", "at": f"2026-11-{24 - i // 24:02d}T{23 - i % 24:02d}:00:00Z",
               "read": i >= 5, "link": "#/tonight"} for i in range(n)]
    return {"notifications": listed, "total": total, "unread": 5}


def test_the_page_opens_on_its_first_page_and_show_more_asks_for_the_next(harness):
    h = make(harness)
    h.answer("GET", ROUTE, many(PAGE_SIZE, 26))
    page = opened(h, "#/notifications")
    page.wait_for_selector("[data-list] .notes > li")
    assert page.locator(".notes > li").count() == PAGE_SIZE
    assert page.inner_text("[data-more] p") == f"Showing {PAGE_SIZE} of 26."
    assert any(path == f"{ROUTE}?limit={PAGE_SIZE}" for method, path in h.requests if method == "GET")
    first = page.locator(".notes > li").first
    first_id = first.get_attribute("data-note")
    h.answer("GET", ROUTE, many(26, 26))
    page.click("[data-show-more]")
    page.wait_for_function("document.querySelectorAll('.notes > li').length === 26")
    assert any(path == f"{ROUTE}?limit={2 * PAGE_SIZE}" for method, path in h.requests if method == "GET")
    assert page.inner_text("[data-more] p") == "Showing 26 of 26."
    assert page.locator("[data-show-more]").count() == 0
    assert page.locator(".notes > li").first.get_attribute("data-note") == first_id

