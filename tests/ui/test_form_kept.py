"""
Issue 2368: what the user types on the Form tab and doesn't save, in a browser on a phone (docs/architecture.md §6, Proof, the
new interface: The workspace, Form; docs/console/workspace.md), on the harness's fixtures (tests/ui/harness.py) in
Chromium at 390 px: an edit, the user's own answer, Redraft's note, the user's own questions, the pasted form and a parked question's
answer are there after another tab, another page and a reload, each saying "Not saved yet."; nothing was sent; Cancel
and Save drop them for good; and nothing goes sideways. Each box's own rules are in ui/test/form-kept.test.ts. Marked
slow: it needs the build and a browser.
"""

import pytest

from tests.ui.harness import browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

ROUTE = "/api/applications/{application_id}"
FORM = "[data-workspace][data-settled] [data-tab-body=form]"
WORDS = "Half an answer, written on the train."


def on_the_phone(harness, fixture: str):
    h = harness("chromium", width=390)
    h.page.route("**/api/applications/*/resume", lambda route: route.fulfill(status=404, body="{}",
                                                                              content_type="application/json"))
    h.answer("GET", ROUTE, fixture=fixture)
    h.answer("GET", "/api/jobs/{job_id}", fixture="form-parked")
    return h, h.open("#/page/302/form", wait=FORM)


def holds(page, boxes) -> None:
    page.wait_for_selector(FORM)
    for box in boxes:
        page.wait_for_selector(f"{FORM} {box}")
        assert page.locator(f"{FORM} {box}").input_value() == WORDS, box
    assert page.locator(f"{FORM} [data-unsaved]").count() == len(boxes)
    assert page.locator(f"{FORM} [data-unsaved]").first.inner_text().startswith("Not saved yet.")
    assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 0


@pytest.mark.parametrize("fixture, boxes", [
    ("form-full", ["[data-q=hard_problem] [data-box] textarea", "[data-q=team] [data-box] textarea",
                   "[data-q=hard_problem] [data-redraft-box] textarea", "[data-add] textarea"]),
    ("form-paste", ["[data-paste] textarea"]),
    ("form-parked", ["[data-field=years_rust] input"]),
])
def test_what_he_typed_is_there_after_a_tab_a_page_and_a_reload(harness, fixture, boxes):
    h, page = on_the_phone(harness, fixture)
    if fixture == "form-full":
        page.locator(f"{FORM} [data-q=hard_problem] [data-redraft]").click()
    for box in boxes:
        page.locator(f"{FORM} {box}").fill(WORDS)
    for away in ("#/page/302/review", "#/tonight"):
        page.evaluate("to => { location.hash = to; }", away)
        page.wait_for_selector(FORM, state="detached")
        page.evaluate("() => { location.hash = '#/page/302/form'; }")
        holds(page, boxes)
    page.reload()
    holds(page, boxes)
    assert not [r for r in h.requests if r[0] != "GET"], "his unsaved words stay in the browser"
    h.close()


def test_cancel_and_save_drop_it_for_good(harness):
    h, page = on_the_phone(harness, "form-full")
    edit, own = (page.locator(f"{FORM} [data-q={q}] [data-box]") for q in ("hard_problem", "team"))
    drafted = edit.locator("textarea").input_value()
    edit.locator("textarea").fill(WORDS)
    own.locator("textarea").fill(WORDS)
    edit.locator("[data-cancel-text]").click()
    assert edit.locator("textarea").input_value() == drafted
    h.answer("POST", "/api/applications/{application_id}/form/answer",
             {"question": "team", "edit": {"text": WORDS, "at": "2026-12-30T01:00:00Z", "words": 7,
                                           "characters": len(WORDS)}, "edit_said": "Your edit is saved"})
    own.locator("[data-save]").click()
    own.locator("[data-unsaved]").wait_for(state="detached")
    assert page.evaluate("Object.keys(localStorage).filter(k => k.startsWith('proof-form.'))") == []
    page.reload()
    page.wait_for_selector(FORM)
    assert page.locator(f"{FORM} [data-unsaved]").count() == 0
    assert edit.locator("textarea").input_value() == drafted
    h.close()
