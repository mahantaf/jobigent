"""
Issue 468, review 6063129048: the workspace's own writes ask its read again (docs/architecture.md §6, Proof, the new
interface: The workspace; docs/console/workspace.md, Refresh: "on open, on focus and after an action"). Record as
sent, the went-through answer, Drop, its Undo and Restore each ask GET /api/applications/{application_id} again once
the API took them, and the header or History is drawn from that read. In Chromium on the harness's fixtures, one
browser a module. Marked slow: they need the build and a browser.
"""

import copy

import pytest

from tests.ui.harness import browsers, harness  # noqa: F401 (fixtures)
from tests.ui.test_workspace import BASE, ROUTE, make, opened, toast

pytestmark = pytest.mark.slow

SENT = {"next_step": "next", "next_step_said": "Next: Meridian Rail", "step": "sent", "step_said": "Sent",
        "submitted_at": "2026-11-20T18:00:00Z"}


def read(**changes) -> dict:
    out = copy.deepcopy(BASE)
    out.update(changes)
    return out


def posting(state: str) -> dict:
    return {**copy.deepcopy(BASE["posting"]), "state": state}


def asked_again(h, page, before: int) -> None:
    page.wait_for_function("() => true")
    for _ in range(50):
        if h.asked("GET", ROUTE) > before:
            return
        page.wait_for_timeout(50)
    raise AssertionError("the workspace's read wasn't asked again after the write")


def test_record_as_sent_and_the_went_through_answer_redraw_the_header(harness):
    h = make(harness)
    h.answer("GET", ROUTE, read(next_step="record", next_step_said="Record as sent", step="filled", step_said="Filled",
                                submit={**BASE["submit"], "browser": "filled"}))
    page = opened(h)
    h.answer("POST", "/api/applications/{application_id}/sent", {})
    h.answer("GET", ROUTE, read(**SENT, posting=posting("applied")))           # what the API reads once it is sent
    before = h.asked("GET", ROUTE)
    page.click("[data-head] .btn.filled")
    page.wait_for_selector("dialog[data-k=record-ask]")
    page.wait_for_timeout(300)                                                # its 200 ms entrance clears toasts as it ends
    page.click("dialog[data-k=record-ask] [data-go]")                       # the form open in his browser: asked first (#1011)
    toast(page, "Recorded as sent.")
    asked_again(h, page, before)
    page.wait_for_selector("[data-head] .btn.filled:has-text('Next: Meridian Rail')")
    assert page.inner_text("[data-head] .pill.go") == "Sent Nov 20"
    page.click("[data-head] [aria-label='More actions']")
    page.wait_for_selector("[role=menu]")
    assert page.locator("[role=menu] [role=menuitem]:has-text('Record as sent')").count() == 0
    page.keyboard.press("Escape")

    h.answer("GET", ROUTE, read(next_step="went_through", next_step_said="Did it go through?", step="filled",
                                step_said="Filled", submit={**BASE["submit"], "ask": "The form's tab closed."}))
    page.evaluate("location.hash = '#/page/320/review'")
    page.wait_for_selector("[data-workspace='320'][data-settled] [data-head] .btn.filled:has-text('Did it go through?')")
    h.answer("POST", "/api/applications/{application_id}/submitted", {})
    h.answer("GET", ROUTE, read(**SENT, posting=posting("applied")))
    before = h.asked("GET", ROUTE)
    page.click("[data-head] .btn.filled")
    page.wait_for_selector("dialog[data-k=went]")
    page.click("dialog[data-k=went] .btn:has-text('It was sent')")
    toast(page, "Recorded as sent.")
    asked_again(h, page, before)
    page.wait_for_selector("[data-head] .btn.filled:has-text('Next: Meridian Rail')")


def test_drop_its_undo_and_restore_redraw_history(harness):
    h = make(harness)
    page = opened(h, "#/page/302/history")
    page.wait_for_selector("[data-drop]")
    h.answer("PUT", "/api/applications/{application_id}/call", {})
    h.answer("GET", ROUTE, read(posting=posting("rejected")))                 # dropped: its posting skipped
    before = h.asked("GET", ROUTE)
    page.click("[data-drop]")
    page.select_option("dialog[data-k=drop] select", "role")
    page.click("dialog[data-k=drop] [data-go]")
    toast(page, "Dropped Larkspur Health.")
    asked_again(h, page, before)
    page.wait_for_selector("[data-dropped]")
    assert page.locator("[data-drop]").count() == 0

    h.answer("PATCH", "/api/postings/{posting_id}", {})                     # Undo, from the toast
    h.answer("GET", ROUTE, read())
    before = h.asked("GET", ROUTE)
    page.click(".toast button:has-text('Undo')")
    toast(page, "Restored Larkspur Health. It is back where it was.")
    asked_again(h, page, before)
    page.wait_for_selector("[data-drop]")
    assert page.locator("[data-dropped]").count() == 0

    h.answer("GET", ROUTE, read(posting=posting("rejected")))                 # Restore, from the dropped line
    page.evaluate("window.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_selector("[data-dropped]")
    h.answer("GET", ROUTE, read())
    before = h.asked("GET", ROUTE)
    page.click("[data-dropped] .btn:has-text('Restore')")
    toast(page, "Restored Larkspur Health. It is back where it was.")
    asked_again(h, page, before)
    page.wait_for_selector("[data-drop]")
    assert page.locator("[data-dropped]").count() == 0
