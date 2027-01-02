"""
The highlight and what the drawn page is known to hold, in a browser (docs/architecture.md §6, Proof, the new interface:
The workspace, The highlight; docs/console/workspace.md), on the harness's fixtures (tests/ui/harness.py) in Chromium.
Below 1100 px, once the page has been drawn, a requirement whose bullet the PDF doesn't hold opens its text with no Show
it on the page, the Page tab being shut again; at 1440 px pointing at a row while the PDF is still loading asks for no
scroll, so the page stays where it is once the boxes land. The rules themselves are checked in jsdom,
ui/test/highlight-found.test.ts. Every wait is on a state of the page. Marked slow: they need the build and a browser.
"""

import pytest

from tests.ui.harness import browsers, drawn, harness  # noqa: F401 (fixtures)
from tests.ui.test_workspace import (FOUND, LEFT_OUT, PANE, SETTLED, ROWS, away, lines_of, make_highlight, marked_bullets, pdf, proofs,
                                     rows, still)

pytestmark = pytest.mark.slow
SHEET = "dialog[data-k=proof]"


def test_a_bullet_the_pdf_does_not_hold_is_not_offered_on_the_page_below_1100_px(harness):
    h = make_highlight(harness, "e", width=390)
    page = h.open("#/page/302/page", wait=FOUND)                                 # the page drawn, so what it holds is known
    page.evaluate("location.hash = '#/page/302/review'")
    page.wait_for_selector(PANE)
    want = proofs(h.data)
    left = next(i for i, keys in want.items() if keys == [LEFT_OUT["e"]])
    rows(page)[left].click()
    assert "isn't marked on the page" in page.wait_for_selector(SHEET).inner_text()
    assert page.locator(f"{SHEET} [data-show-on-page]").count() == 0
    page.keyboard.press("Escape")
    page.wait_for_selector(SHEET, state="detached")
    held = next(i for i, keys in want.items() if keys and LEFT_OUT["e"] not in keys)
    rows(page)[held].click()
    page.wait_for_selector(f"{SHEET} [data-show-on-page]")


def test_pointing_while_the_pdf_loads_never_scrolls_the_page_later(harness):
    h = make_highlight(harness, "a", height=700)
    held = []
    h.page.unroute("**/api/applications/*/resume")
    h.page.route("**/api/applications/*/resume", lambda route: held.append(route))    # the PDF kept waiting
    page = h.open("#/page/302/review", wait=PANE)
    two = next(i for i, keys in proofs(h.data).items() if keys == ["A5"])        # on page 2, off screen
    rows(page)[two].focus()
    page.wait_for_selector(f"{PANE} [data-requirement='{two}'][data-hl-on]")
    for _ in range(300):
        if held:
            break
        drawn(page, 1)
    held[0].fulfill(status=200, body=pdf(lines_of(h.data["page"], None)), headers={"Content-Type": "application/pdf"})
    page.wait_for_selector(FOUND)
    page.wait_for_function(SETTLED, arg=[ROWS, ["A5"], [two]])                   # marked, as the user still points at it
    still(page)
    assert page.evaluate("window.scrollY") == 0
    page.evaluate("document.activeElement.blur()")
    away(page)
    assert marked_bullets(page) == set()
    rows(page)[two].focus()                                                      # drawn now: pointing scrolls to it
    page.wait_for_function("""() => { const b = document.querySelector("[data-paper] .hl-box[data-hl-bullet='A5']");
        const r = b.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; }""")
