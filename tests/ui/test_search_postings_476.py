"""
Issue 476, fix round 2: Search's "Search postings for "<words>"" opens Postings searching for those words
(docs/architecture.md §6, Search and jump; docs/console/add.md). The address #/postings?q=<words> puts the words in
Postings' search box and asks GET /api/postings with them at once, never an unfiltered list first; Search sends there
from another page and from Postings itself. In a browser on the harness's fixtures (tests/ui/harness.py), Chromium.
Marked slow: it needs the build and a browser.
"""

from urllib.parse import parse_qs, urlsplit

import pytest

from tests.ui.harness import browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

BOX = "#view .ps-search input[type=search]"


def asked_for(h) -> list[str | None]:
    """The `q` of every GET /api/postings the page sent, in order, None for an ask with none."""
    return [parse_qs(urlsplit(p).query).get("q", [None])[0] for m, p in h.requests
            if m == "GET" and p.split("?")[0] == "/api/postings"]


def search_for(page, words: str):
    page.keyboard.press("Control+k")
    page.wait_for_selector("[data-k=search] input")
    page.fill("[data-k=search] input", words)
    page.wait_for_selector(f"[data-k=search] [role=option][data-option='Search postings for \"{words}\"']")
    page.keyboard.press("End")
    for _ in range(20):                                          # the last result is the search's
        if page.locator("[data-k=search] [role=option][aria-selected=true]").get_attribute("data-option").startswith(
                "Search postings for"):
            break
        page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")


def test_search_postings_for_opens_postings_with_the_words_in_the_box_and_the_read(harness):
    h = harness("chromium")
    page = h.open("#/tonight")
    page.wait_for_function("document.getElementById('view')?.dataset.phase === 'showing'")

    search_for(page, "ramp")
    page.wait_for_function("location.hash === '#/postings?q=ramp'")
    page.wait_for_selector(BOX)
    page.wait_for_function(f"document.querySelector('{BOX}').value === 'ramp'")
    page.wait_for_function("document.getElementById('view')?.dataset.phase === 'showing'")
    assert asked_for(h), "Postings never asked GET /api/postings"
    assert all(q == "ramp" for q in asked_for(h)), f"Postings asked without the words first: {asked_for(h)}"

    before = len(asked_for(h))                                   # from Postings itself: the new words replace the old
    search_for(page, "kestrel")
    page.wait_for_function("location.hash === '#/postings?q=kestrel'")
    page.wait_for_function(f"document.querySelector('{BOX}').value === 'kestrel'")
    for _ in range(60):
        if "kestrel" in asked_for(h)[before:]:
            break
        page.wait_for_timeout(50)
    assert "kestrel" in asked_for(h)[before:], f"Postings didn't ask with the new words: {asked_for(h)}"
