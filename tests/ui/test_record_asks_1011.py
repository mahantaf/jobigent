"""Issue 1011: while the form is open in his browser, the workspace header's Record as sent, in Fill the form's place,
asks "Did you submit the form?" first; Not yet sends nothing, and only the question's Record as sent posts
POST …/sent (docs/architecture.md §6, The workspace, The fill bar; docs/console/workspace.md). In a browser on the
built interface with /api/ answered from ui/sample/, as tests/ui/test_fill_bar_472.py's."""
from __future__ import annotations

import pytest

from tests.ui.harness import browsers, harness  # noqa: F401 (fixtures)
from tests.ui.test_fill_bar_472 import BAR, HEAD, extension, opened, wait_bar
from tests.ui.test_workspace import ROUTE, make, writes

pytestmark = pytest.mark.slow

ASK = "dialog[data-k=record-ask]"


def test_record_as_sent_in_fill_the_forms_place_asks_first(harness):
    h = make(harness)
    extension(h)
    page = opened(h, "fill-filled")
    sent = writes(page)
    wait_bar(page, "filled")
    assert page.locator(HEAD).inner_text() == "Record as sent"
    page.click(HEAD)                                                         # a second click where Fill the form was
    page.wait_for_selector(ASK)
    assert "Did you submit the form?" in page.inner_text(ASK)
    assert "Use this once you clicked Submit on the form and saw it go through." in page.inner_text(ASK)
    page.click(f"{ASK} [data-not-yet]")
    page.wait_for_timeout(300)
    assert sent == [] and page.locator(HEAD).inner_text() == "Record as sent"   # nothing sent, still filled
    h.answer("POST", "/api/applications/{application_id}/sent", {})
    h.answer("GET", ROUTE, fixture="fill-sent")
    page.click(HEAD)
    page.wait_for_selector(ASK)
    page.wait_for_timeout(300)                                                # its 200 ms entrance clears toasts as it ends
    page.click(f"{ASK} [data-go]")
    wait_bar(page, "recorded")
    assert [p for m, p, _ in sent] == ["/api/applications/302/sent"]
    assert page.locator(BAR).count() == 1
