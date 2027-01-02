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
from tests.ui.test_workspace import BASE, ROUTE, STILL_ANIMATIONS, make, opened, toast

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


def last_toast(page) -> int:
    """The id of the toast showing now, 0 when none: each toast's id is one more than the last one's."""
    return page.evaluate("() => Number(document.querySelector('.toast:not(.out)')?.dataset.toast ?? 0)")


def toast_after(page, text: str, last: int) -> None:
    """A toast saying `text` made after toast `last`: Restore's toast says what Undo's said, and Undo's still shows
    when Restore is clicked, so only a newer one is Restore's (issue 1431)."""
    page.wait_for_function("([t, last]) => { const shown = document.querySelector('.toast:not(.out)');"
                           " return Number(shown?.dataset.toast) > last && shown.textContent.includes(t); }",
                           arg=[text, last])


def keep_toasts(page) -> None:
    """Keeps each toast's words from here on, in order, as it shows. A plain toast lives 3.6 s, so a check that looks
    for the one on screen misses it when the machine holds the test up longer than that (issue 1497)."""
    page.evaluate("""() => { window.__toasts = []; let last = Number(document.querySelector('.toast')?.dataset.toast ?? 0);
        new MutationObserver(() => { const shown = document.querySelector('.toast:not(.out)');
            if (shown === null || Number(shown.dataset.toast) <= last) return;
            last = Number(shown.dataset.toast); window.__toasts.push(shown.textContent); })
          .observe(document.body, { subtree: true, childList: true }); }""")


def toasted(page, text: str) -> None:
    """A toast saying `text` has shown since keep_toasts or the last toasted: it and those before it are then dropped,
    so the same words later are a new toast's."""
    page.wait_for_function("""t => { const at = window.__toasts.findIndex((said) => said.includes(t));
        if (at < 0) return false; window.__toasts.splice(0, at + 1); return true; }""", arg=text)


def sends(h, route: str, then: dict) -> list[int]:
    """The API takes the POST to `route`, and only from then on its read says `then`, as the real one's does. While the
    form is open the page asks its read every 3 s: a read already saying sent before the click takes away the button
    or the toast the test waits for (issue 1497). Returns a list that holds, once the POST came, how many times the
    read had been asked."""
    asked: list[int] = []

    def took(request) -> None:
        asked.append(h.asked("GET", ROUTE))
        h.answer("GET", ROUTE, then)
        request.fallback()                                                   # answered, and counted, by the harness

    h.answer("POST", route, {})
    h.page.route(f"**{route.replace('{application_id}', '*')}", took, times=1)
    return asked


def test_record_as_sent_and_the_went_through_answer_redraw_the_header(harness):
    h = make(harness)
    h.answer("GET", ROUTE, read(next_step="record", next_step_said="Record as sent", step="filled", step_said="Filled",
                                submit={**BASE["submit"], "browser": "filled"}))
    page = opened(h)
    keep_toasts(page)
    asked = sends(h, "/api/applications/{application_id}/sent", read(**SENT, posting=posting("applied")))
    page.click("[data-head] .btn.filled")
    page.wait_for_selector("dialog[data-k=record-ask]")
    page.wait_for_function(STILL_ANIMATIONS)                                 # it has come in
    page.click("dialog[data-k=record-ask] [data-go]")                       # the form open in the user's browser: asked first (#1011)
    toasted(page, "Recorded as sent.")
    asked_again(h, page, asked[0])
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
    asked = sends(h, "/api/applications/{application_id}/submitted", read(**SENT, posting=posting("applied")))
    page.click("[data-head] .btn.filled")
    page.wait_for_selector("dialog[data-k=went]")
    page.click("dialog[data-k=went] .btn:has-text('It was sent')")
    toasted(page, "Recorded as sent.")
    asked_again(h, page, asked[0])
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
    last = last_toast(page)                                                  # Undo's toast, saying the same words
    page.click("[data-dropped] .btn:has-text('Restore')")
    toast_after(page, "Restored Larkspur Health. It is back where it was.", last)
    asked_again(h, page, before)
    page.wait_for_selector("[data-drop]")
    assert page.locator("[data-dropped]").count() == 0
