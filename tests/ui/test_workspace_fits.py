"""
The workspace no wider than a phone (docs/architecture.md §6, Proof, the new interface: The workspace, Widths;
docs/console/workspace.md), on the harness's fixtures (tests/ui/harness.py) in Chromium: at 390 and 320 px, with the
review's and the posting's long flags, a mark's long words and a next company of about 70 letters, every tab's page is
as wide as the screen, and no tag, pill or header button reaches past it; a long flag wraps, its words whole; "Next:"
is cut with an ellipsis and keeps the full name as its accessible name, on a laptop too; a flag that fits looks as
every other tag does. Marked slow: they need the build and a browser.
"""

import copy
import json

import pytest

from tests.ui.harness import SAMPLE, browsers, harness, still  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

ROUTE = "/api/applications/{application_id}"
DRAWN = "[data-workspace][data-settled]"
HEAD = "[data-head-button]"
FLAG = ("Remote hiring limited to the US and Canada, with a long note on the states it hires in, the hours it asks for "
        "and the office it wants a visit to twice a year")
UNBROKEN = "Requires" + "ElectroencephalographyInstrumentation" * 3      # one word wider than the phone
COMPANY = "The Larkspur and Meridian Consolidated Interregional Railway Works Company"
# what is drawn past the screen's edge: the page may clip it, so each box is measured, not only the page's scroll
PAST = """() => [...document.querySelectorAll('[data-workspace] :is(.tag, .pill, .btn)')]
    .filter(e => e.getClientRects().length && (e.getBoundingClientRect().right > document.documentElement.clientWidth + 0.5
                                               || e.getBoundingClientRect().left < -0.5))
    .map(e => e.textContent)"""
WIDTHS = "() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]"


def sample(variant: str) -> dict:
    return json.loads((SAMPLE / f"applications.{{application_id}}@{variant}.json").read_text(encoding="utf-8"))


def long_read(variant: str) -> dict:
    """The variant's read, with the long flags on its review and its posting and the long company next."""
    read = copy.deepcopy(sample(variant))
    if read["next_step"] == "next":
        read["next_step_said"] = f"Next: {COMPANY}"
    read["next"] = {"application_id": 309, "company": COMPANY, "title": "Software Engineer, Scheduling"}
    read["posting"]["flags_said"] = [FLAG, UNBROKEN]
    if read["review"]:
        read["review"]["flags_said"] = [*read["review"]["flags_said"], FLAG, UNBROKEN]
    return read


def opened(harness, read: dict, width: int, tab: str):
    h = harness(width=390 if width < 760 else 1440)
    h.page.set_viewport_size({"width": width, "height": 844})
    h.page.route("**/api/applications/*/resume", lambda route: route.fulfill(status=404, body="{}"))
    h.answer("GET", ROUTE, read)
    page = h.open(f"#/page/302/{tab}", wait=f"{DRAWN} [data-tab={tab}][aria-selected=true]")
    still(page)
    return page


def fits(page, where: str) -> None:
    scroll, client = page.evaluate(WIDTHS)
    assert scroll == client, f"{where}: the page is {scroll} px wide on a screen of {client}"
    assert page.evaluate(PAST) == [], where


@pytest.mark.parametrize("width", (390, 320))
@pytest.mark.parametrize("variant", ("escaped", "form-marks", "compare", "revise-fixes", "sent"))
def test_every_tab_is_as_wide_as_the_phone(harness, variant, width):
    page = opened(harness, long_read(variant), width, "review")
    tabs = page.locator("[data-tab]").evaluate_all("tabs => tabs.map(t => t.dataset.tab)")
    assert {"page", "review", "revise", "form", "posting", "history"} <= set(tabs)
    assert ("compare" in tabs) == (variant == "compare")
    for tab in tabs:
        page.goto(f"{page.url.split('#')[0]}#/page/302/{tab}")
        page.wait_for_selector(f"{DRAWN} [data-tab={tab}][aria-selected=true]")
        still(page)
        fits(page, f"{variant}, {tab} at {width}")
        if tab in ("review", "posting"):                                    # the flag wraps, none of its words cut
            mark = page.locator("[data-tab-body] :is(.tag, .pill)", has_text=FLAG).first
            assert mark.evaluate("e => e.getBoundingClientRect().height > 30 && e.scrollWidth <= e.clientWidth "
                                 "&& e.scrollHeight <= e.clientHeight"), (tab, width)


@pytest.mark.parametrize("width", (834, 390, 320))
def test_the_sample_s_own_flags_fit(harness, width):
    page = opened(harness, sample("escaped"), width, "review")
    fits(page, f"@escaped at {width}")


@pytest.mark.parametrize("width", (1440, 390, 320))
def test_a_long_company_in_next_is_cut_and_named_whole(harness, width):
    page = opened(harness, long_read("sent"), width, "review")
    fits(page, f"@sent at {width}")
    button = page.get_by_role("button", name=f"Next: {COMPANY}", exact=True)
    assert button.count() == 1
    cut = button.locator(".ws-next")
    assert cut.evaluate("e => e.scrollWidth > e.clientWidth && getComputedStyle(e).textOverflow") == "ellipsis"
    assert button.bounding_box()["height"] <= 40.5                           # one line, as every header button
    assert page.evaluate("""() => { const right = s => document.querySelector(s).getBoundingClientRect().right;
        return Math.abs(right('[data-head] .ws-acts > :last-child') - right('[data-head]')); }""") <= 1   # no gap left by the cut words


def test_a_short_one_is_as_it_was(harness):
    page = opened(harness, sample("sent"), 1440, "review")
    button = page.locator(HEAD)
    assert button.inner_text() == "Next: Meridian Rail"
    assert button.locator(".ws-next").evaluate("e => e.scrollWidth <= e.clientWidth")
    page = opened(harness, sample("escaped"), 1440, "posting")
    pill = page.locator("[data-flags] .pill").first
    assert pill.bounding_box()["height"] == pytest.approx(22, abs=0.5)       # the kit's own height
    page = opened(harness, sample("escaped"), 1440, "review")
    tag = page.locator("[data-tab-body] .tag", has_text="Stack listed as").first
    assert tag.bounding_box()["height"] == pytest.approx(18, abs=0.5)        # a tag's
