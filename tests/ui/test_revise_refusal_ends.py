"""
The Revise tab's refusal while a revise runs, in the API's own words (docs/architecture.md §6, Proof, the new
interface: The workspace, Revise; docs/console/workspace.md; issue 2364), on the harness's fixtures
(tests/ui/harness.py) in Chromium: the tab knows that refusal by its sentence, so the reply here is
`plain.refusal`'s, and the sentence goes once the revise ends. Marked slow: it needs the build and a browser.
"""

import pytest

from jobagent.verify import plain
from tests.ui.harness import browsers, harness, still  # noqa: F401 (fixtures)
from tests.ui.test_revise_tab_470 import REVISE, ROUTE, opened

pytestmark = pytest.mark.slow

WORDS = "Lead with the deploy tool."
FOCUS = "document.dispatchEvent(new Event('visibilitychange', {bubbles: true}))"      # the page reads its data again


def test_the_api_s_refusal_goes_when_the_revise_it_names_ends(harness):
    h, page = opened(harness, "revise-fixes")
    body = page.locator(REVISE)
    area = body.locator("[data-change] textarea")
    area.fill(WORDS)
    body.locator("[data-send-revise]").click()
    page.wait_for_selector("dialog[data-k=ask][open] [data-figure]")
    line = plain.refusal("This page can't be revised", "revise_running")
    h.answer("POST", "/api/revise", {"detail": line}, status=409)
    h.answer("GET", ROUTE, fixture="revise-running")
    page.click("dialog[data-k=ask] [data-go]")
    page.wait_for_selector(f"{REVISE} [data-revising] [data-not-made]")
    assert body.locator("[data-reason]").inner_text() == line and area.input_value() == WORDS
    h.answer("GET", ROUTE, fixture="revise-fixes")
    page.evaluate(FOCUS)
    page.wait_for_selector(f"{REVISE} [data-send-revise]")
    still(page)
    assert body.locator("[data-not-made]").count() == 0 and area.input_value() == WORDS
    h.close()
