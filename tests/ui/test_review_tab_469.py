"""
Issue 469: the workspace's Review tab in a browser (docs/architecture.md §6, Proof, the new interface: The workspace,
Review; docs/console/workspace.md), on the harness's fixtures (tests/ui/harness.py) in Chromium, one browser a module.
Each engine's review, typed, v2 and v1, with every row it has and no ID; a fix already true of the page never listed
and one that lowers the score left to Revise; "projected" beside a projected score; the three states, not reviewed,
running and stopped, Review again running the parked job again; a refresh that moves no open fold and no scroll; the page's scans in tests/ui/test_scans.py (issue 1227);
and nothing sideways at 1440, 1024 or 390 px. Marked slow: they need the build and a browser.
"""

import json
import re

import pytest

from tests.ui.harness import SAMPLE, browsers, harness, still  # noqa: F401 (fixtures)
from tests.ui.test_workspace import read_again

pytestmark = pytest.mark.slow

ROUTE = "/api/applications/{application_id}"
REVIEW = "[data-workspace][data-settled] [data-tab-body=review]"
ID = re.compile(r"\b(?:[BSXRFTQJLGU]\d+[a-z]?)\b")
ROWS = {
    "review-typed": ["score", "borderline", "required", "preferred", "screening", "fixes", "gaps", "projected", "summary_copy",
                     "ruled_two", "title", "level", "checks"],
    "review-v2": ["score", "most", "gates", "uncertain", "flags", "earlier_rules", "factors", "penalties", "required",
                  "preferred", "screening", "fixes", "gaps", "level", "checks", "reported"],
    "review-v1": ["score", "must_haves", "factors", "penalties", "required", "preferred", "screening", "fixes", "gaps",
                  "rescored", "title", "level", "gut"],
}
ABSENT = {"review-typed": ["factors", "penalties", "gut", "gates", "reported"],
          "review-v2": ["gut", "summary_copy"], "review-v1": ["gates", "reported", "summary_copy", "most"]}


def fixture(name: str) -> dict:
    return json.loads((SAMPLE / f"applications.{{application_id}}@{name}.json").read_text(encoding="utf-8"))


def opened(harness, name: str, width: int = 1440, theme: str = "light"):
    h = harness(width=390 if width == 390 else 1440, theme=theme)
    if width not in (390, 1440):
        h.page.set_viewport_size({"width": width, "height": 768})
    h.page.route("**/api/applications/*/resume", lambda route: route.fulfill(status=404, body="{}",
                                                                              content_type="application/json"))
    h.answer("GET", ROUTE, fixture=name)
    page = h.open("#/page/302/review", wait=REVIEW)
    still(page)   # the tab has faded in
    return h, page


def show(h, page, name: str, at: int) -> None:
    h.answer("GET", ROUTE, fixture=name)
    page.evaluate(f"location.hash = '#/page/{at}/review'")
    page.wait_for_selector(f"[data-workspace='{at}'][data-settled] [data-tab-body=review]")
    still(page)


def test_each_engine_draws_its_rows_and_no_id(harness):
    h, page = opened(harness, "review-typed")
    for at, name in enumerate(ROWS, 302):
        if at != 302:
            show(h, page, name, at)
        body = page.locator(REVIEW)
        assert body.get_attribute("data-engine") == fixture(name)["review"]["engine"]
        for row in ROWS[name]:
            assert body.locator(f"[data-row~={row}]").count() >= 1, (name, row)
        for row in ABSENT[name]:
            assert body.locator(f"[data-row~={row}]").count() == 0, (name, row)
        words = body.inner_text()
        assert not ID.search(words), (name, ID.search(words))
        assert "—" not in words
        assert re.fullmatch(r"page \d+\.\d", body.locator("[data-row=score]").inner_text())
    h.close()


def test_fixes_already_true_and_lower_projected_and_a_refresh_that_moves_nothing(harness):
    h, page = opened(harness, "review-typed")
    body = page.locator(REVIEW)
    assert body.locator("[data-row=score]").inner_text() == "page 81.2"
    assert body.locator("[data-row=verdict] .pill").first.inner_text() == "Send it"
    assert body.locator("[data-flag]").inner_text() == "Says it does not sponsor visas"
    fixes = body.locator("[data-fix]")
    assert fixes.count() == 2 and fixes.nth(0).locator("b").first.inner_text() == "Swap"
    assert "+2.4 points" in fixes.nth(0).locator("[data-effect]").inner_text()
    assert "lowers the score" in body.locator("[data-lower]").inner_text()
    assert "Moved the test suite to run in parallel" not in body.locator("[data-row=fixes]").inner_text()
    assert "Projected before the revise" in body.locator("[data-row=projected]").inner_text()

    fold = body.locator("[data-row=checks] details")
    fold.locator("summary").click()
    pane = page.locator("[data-pane]")
    pane.evaluate("p => { p.scrollTop = 200; }")
    top = pane.evaluate("p => p.scrollTop")
    read_again(h, page)                                                     # a refresh: the tab shown again
    assert fold.evaluate("d => d.open") and pane.evaluate("p => p.scrollTop") == top

    body.locator("[data-revise-with]").click()
    page.wait_for_url("**#/page/302/revise")

    show(h, page, "compare", 303)                                            # a revised page waiting, its score projected
    assert "page 84.0 projected" in page.locator(f"{REVIEW} [data-waiting]").inner_text()
    show(h, page, "review-new", 304)
    assert "projected until a review reads it" in page.locator(f"{REVIEW} [data-projected-new]").inner_text()
    h.close()


def test_the_three_states(harness):
    h, page = opened(harness, "review")
    body = page.locator(REVIEW)
    assert body.locator("[data-review=none] h3").inner_text() == "Not reviewed"
    assert body.locator("[data-review=none] [data-review-ask]").inner_text() == "Review"      # not the header's (issue 2019)
    assert page.inner_text("[data-head] .btn.filled") == "Fill and watch here"     # no extension in this browser

    show(h, page, "review-running", 303)
    body = page.locator(REVIEW)
    bar = body.locator("[role=progressbar]")
    assert bar.count() == 1 and bar.get_attribute("aria-valuenow") is None
    assert body.locator(".job-words").inner_text().startswith("Reviewing the page")
    assert body.locator("[data-row=score]").inner_text() == "page 81.2"     # the last review stays below it
    assert page.inner_text("[data-head] .btn.filled") == "Reviewing"

    show(h, page, "review-stopped", 304)
    body = page.locator(REVIEW)
    assert body.locator("[data-review-job=stopped] .ws-said").inner_text() == \
        "The review stopped before it finished, so nothing on this page changed."
    sent = []
    page.on("request", lambda r: sent.append((r.url.split("proof.test")[1], r.post_data_json)) if r.method == "POST" else None)
    body.locator("[data-review-again]").click()
    page.wait_for_selector("dialog[data-k=ask][open]")
    assert "Run the review again for Larkspur Health?" in page.inner_text("dialog[data-k=ask]")
    page.wait_for_selector("dialog[data-k=ask] [data-figure]")
    h.answer("POST", "/api/jobs/{job_id}/answer", {"job_id": 78})        # the parked job run again: POST /api/review refuses it
    page.click("dialog[data-k=ask] [data-go]")
    page.wait_for_function("() => document.querySelector('.toast:not(.out)')?.textContent.includes('Queued again.')")
    assert sent[-1][0] == "/api/jobs/78/answer" and "quoted" in sent[-1][1]
    assert not any(url == "/api/review" for url, _ in sent)
    h.close()

