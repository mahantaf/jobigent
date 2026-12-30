"""
A stylesheet two pages share, gone from the server (docs/architecture.md §6, Proof, the new interface: The frame, A page
that can't be shown; ui/src/frame/files.ts and vite.config.ts's list of each page's stylesheets): every page that needs
it says so, whichever asked for it first, and a page that doesn't opens. Marked slow: it needs the build and a browser.
"""

import json
import re

import pytest

from tests.ui.conftest import UI
from tests.ui.harness import browsers, harness  # noqa: F401 (fixtures)
from tests.ui.test_broken import DRAWN, READY, SAID, Files, go, said

pytestmark = pytest.mark.slow


def test_every_page_that_shares_a_gone_stylesheet_says_so_and_no_other(harness):  # noqa: F811
    h = harness()
    page = h.open("#/settings")
    page.wait_for_selector(DRAWN)
    files = Files(page, r"/charts-[^/]*\.css")
    files.how = 404
    go(page, "#/insights/funnel")
    assert said(page).startswith(READY) and files.failed
    go(page, "#/postings")                                          # it doesn't need the stylesheet
    page.wait_for_function("document.querySelector('main h1')?.textContent === 'Postings'")
    assert page.locator(SAID).count() == 0
    go(page, "#/tonight")                                           # it does, and never asked for it itself
    page.wait_for_function("document.querySelector('main h1')?.textContent === 'Tonight'")
    assert said(page).startswith(READY)


def test_the_build_lists_the_stylesheets_of_every_page_asked_for_by_name(ui_dist):
    sources = "".join(p.read_text(encoding="utf-8") for p in (UI / "src").rglob("*.tsx"))
    asked = set(re.findall(r'\b(?:files|lazyPart)\("([^"]+)"', sources))
    assert "pages/postings/PostingDrawer.tsx" in asked and "pages/tonight/index.tsx" in asked
    listed = {}
    for script in (ui_dist / "assets").glob("index-*.js"):
        for found in re.finditer(r'\{"pages/[^{}]*\}', script.read_text(encoding="utf-8")):
            listed |= json.loads(found[0])
    for name in asked:
        assert listed.get(name), name
        assert all((ui_dist / path).is_file() for path in listed[name])
