"""
The six named empty lines (issue 933, the parity audit's F3). Tests docs/architecture.md §6 (An empty table: one line in
its place, never a lone header): Screening filters "None on this posting.", Top fixes "No fixes listed.", the factor
table "No factors scored.", What changed "Nothing changed on the page.", a filled form's answers "No fields filled." and
a requirement table "No requirements listed.", each drawn in its page on the harness's fixtures (tests/ui/harness.py)
with its rows taken out, in Chromium. Marked slow: they need the build and a browser.
"""

import copy
import json

import pytest

from tests.ui import test_compare_tab_471 as compare
from tests.ui import test_postings_drawer_479 as drawer
from tests.ui.applications_page import PAGE, paged
from tests.ui.harness import SAMPLE, browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

ROUTE = "/api/applications/{application_id}"
REVIEW = "[data-workspace][data-settled] [data-tab-body=review]"


def sample(name: str):
    return json.loads((SAMPLE / f"{name}.json").read_text(encoding="utf-8"))


def test_the_review_tabs_screening_fixes_and_factors_each_say_their_line(harness):
    body = sample("applications.{application_id}@review-v2")
    card = body["review"]["scorecard"]
    card["screening"], card["fixes"], card["factors"] = [], [], []
    body["fixes"]["rows"] = []
    h = harness()
    h.page.route("**/api/applications/*/resume", lambda route: route.fulfill(status=404, body="{}",
                                                                              content_type="application/json"))
    h.answer("GET", ROUTE, body)
    page = h.open("#/page/302/review", wait=REVIEW)
    tab = page.locator(REVIEW)
    for row, line, rows in (("screening", "None on this posting.", "ul.rv-reqs"),
                            ("factors", "No factors scored.", "ul.rv-factors")):
        block = tab.locator(f"[data-row={row}]")
        assert block.locator(f"p.soft:text-is('{line}')").count() == 1, row
        assert block.locator(rows).count() == 0, row
    assert tab.locator("[data-row=fixes] [data-no-fixes]").inner_text() == "No fixes listed."
    h.close()


def test_what_changed_says_nothing_changed_on_the_page(harness):
    h = compare.make(harness)
    h.answer("GET", compare.COMPARE, fixture="compare-none")
    page = h.open("#/page/302/compare", wait=compare.BODY)
    line = page.locator(f"{compare.BODY} [data-nothing-changed]")
    assert line.inner_text() == "Nothing changed on the page."
    h.close()


def test_a_filled_forms_answers_with_no_row_say_no_fields_filled(harness):
    rows = sample("applications")
    sent = next(r for r in rows if r["submitted_at"] and isinstance(r["fill"], dict) and r["fill"].get("rows"))
    emptied = copy.deepcopy(rows)
    for r in emptied:
        if r["id"] == sent["id"]:
            r["fill"]["rows"] = []
    h = harness()
    h.answer("GET", PAGE, paged(emptied))
    page = h.open("#/applications", wait="#view [data-page] [data-section=sent]")
    page.click(f"[data-section=sent] tbody tr[data-key='{sent['id']}'] td.first")
    page.wait_for_selector(f".drawer [data-detail='{sent['id']}']")
    page.click(".drawer [data-fold=trace] summary")
    fold = page.locator(".drawer [data-fold=trace] .fold-body")
    assert "No fields filled." in fold.inner_text()
    assert fold.locator("thead").count() == 0                             # one line, never a lone header
    h.close()


def test_a_requirement_table_with_no_row_says_no_requirements_listed(harness):
    body = sample("postings.{posting_id}")
    assert body["triage_fields"]["requirements"]
    body["triage_fields"]["requirements"] = []
    if body.get("triage_scoring"):
        body["triage_scoring"]["rows"] = []
    h, page = drawer.opened(harness)
    h.answer("GET", "/api/postings/{posting_id}", body)
    drawer.open_from_row(page)
    block = page.locator("[data-k=requirements], [data-part=requirements]").first
    block.wait_for()
    assert block.inner_text().strip().endswith("No requirements listed.")
    assert block.locator("table").count() == 0
    h.close()
