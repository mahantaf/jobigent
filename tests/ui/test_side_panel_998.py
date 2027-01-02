"""
Issue 998: one side panel everywhere (docs/architecture.md §6, Proof, the new interface; docs/console/postings.md, The
posting drawer; tonight.md; workspace.md), on the harness's fixtures (tests/ui/harness.py) in Chromium. The posting
drawer over Postings and over Tonight is one panel: Open full page and Go to job posting beside its heading, and for a
posting with a page its buttons and its review's comments; Go to job posting is none for a pasted posting. Tonight's
row menu opens the review's comments in a dialog. Tonight's side column and the workspace's pane scroll on their own:
their last line is in sight with the page at its top, and a wheel over them moves them and not the page. A highlighted
bullet on the page keeps its words dark under the yellow in both themes, and its scan is in tests/ui/test_scans.py (issue 1227). No backslash escape reaches a
requirement's text, the posting's text or the review's comments. Marked slow: they need the build and a browser.
"""

import json

import pytest

from tests.ui.harness import SAMPLE, browsers, harness  # noqa: F401 (fixtures)
from tests.ui.test_workspace import FOUND, PANE, lines_of, pdf, rows, settle

pytestmark = pytest.mark.slow

DRAWER = "[data-k=posting-drawer]"
BODY = f"{DRAWER} [data-drawer-body]"
FULL = f"{DRAWER} [data-full-page]"
SITE = f"{DRAWER} [data-job-posting]"
DETAIL = "/api/postings/{posting_id}"
APPLICATION = "/api/applications/{application_id}"
ESCAPED = json.loads((SAMPLE / "postings.{posting_id}@escaped.json").read_text(encoding="utf-8"))
REVIEWED = json.loads((SAMPLE / "applications.{application_id}@escaped.json").read_text(encoding="utf-8"))


def drawn(harness, address: str, *, theme: str = "light", width: int = 1440, wait: str = BODY):
    h = harness("chromium", width=width, theme=theme)
    h.answer("GET", "/api/tonight", fixture="actions")
    h.answer("GET", DETAIL, fixture="escaped")
    h.answer("GET", APPLICATION, fixture="escaped")
    h.answer("GET", "/api/applications/{application_id}/resume", {"detail": "No page."}, status=404)
    return h, h.open(address, wait=wait)


def panel(page) -> dict:
    """What the drawer shows beside its heading and in its page block."""
    page.wait_for_selector(f"{DRAWER} [data-comments]")
    return {
        "full": page.locator(FULL).inner_text(),
        "site": page.locator(SITE).inner_text(),
        "href": page.get_attribute(SITE, "href"),
        "target": page.get_attribute(SITE, "target"),
        "acts": page.locator(f"{DRAWER} [data-page-actions] button").all_inner_texts(),
        "comments": page.locator(f"{DRAWER} [data-comments]").inner_text(),
    }


def no_escape(text: str) -> None:
    for escape in ("\\-", "\\&", "\\%"):
        assert escape not in text, f"{escape!r} reached the screen: {text[:200]!r}"


# ------------------------------------------------------------- one panel, Open full page and Go to job posting

def test_the_postings_panel_has_open_full_page_and_go_to_job_posting_as_tonights_does(harness):
    h, page = drawn(harness, "#/postings/1401")
    on_postings = panel(page)
    assert on_postings["full"] == "Open full page"
    assert on_postings["site"] == "Go to job posting"
    assert on_postings["href"] == ESCAPED["url"] and on_postings["target"] == "_blank"
    assert on_postings["acts"]                                         # the page's next step, as the workspace words it
    assert "Remote hiring limited to the US and Canada" in on_postings["comments"]   # the review's flags
    page.click(FULL)
    page.wait_for_function("location.hash === '#/page/302/review'")

    h2, over = drawn(harness, "#/tonight/posting/1401")
    assert panel(over) == on_postings                                  # the same panel over Tonight


def test_a_pasted_posting_has_no_go_to_job_posting_and_one_with_no_page_no_page_block(harness):
    h = harness("chromium")
    h.answer("GET", DETAIL, {**ESCAPED, "url": "pasted:lattice-1401", "page_application_id": None})
    page = h.open("#/postings/1401", wait=BODY)
    assert page.locator(SITE).count() == 0
    assert page.locator(FULL).count() == 0
    assert page.locator(f"{DRAWER} [data-part=page]").count() == 0
    assert h.asked("GET", APPLICATION) == 0


def test_tonights_row_menu_opens_the_reviews_comments_in_a_dialog(harness):
    h, page = drawn(harness, "#/tonight", wait="#view [data-page]")
    page.locator("#view [data-k=row-1209] [data-k=row-menu]").click()
    page.click("[role=menu]:not(.out) [data-item=comments]")
    dialog = "dialog[data-k=comments]"
    page.wait_for_selector(f"{dialog} [data-comments]")
    assert page.locator(f"{dialog} h2").inner_text() == "The review's comments on Meridian Rail's page"
    text = page.locator(f"{dialog} [data-comments]").inner_text()
    assert "Stack listed as Python, React, PostgreSQL" in text
    no_escape(text)
    assert page.evaluate("location.hash") == "#/tonight"              # Tonight stays behind it
    page.click(f"{dialog} [data-comments-full]")
    page.wait_for_function("location.hash === '#/page/309/review'")


# ------------------------------------------------------------- the side column scrolls on its own

WHEEL_OVER = """(sel) => {
    const el = document.querySelector(sel);
    const box = el.getBoundingClientRect();
    return { top: box.top, bottom: box.bottom, inner: innerHeight, own: el.scrollHeight > el.clientHeight,
             fitted: el.hasAttribute('data-own-scroll') };
}"""


def scrolls_alone(page, sel: str) -> None:
    box = page.evaluate(WHEEL_OVER, sel)
    assert box["fitted"], f"{sel} isn't fitted to the window"
    assert box["bottom"] <= box["inner"] + 1, f"{sel}'s last line is below the window: {box}"
    assert box["own"], f"{sel} isn't taller than its box at this height"
    assert page.evaluate("window.scrollY") == 0
    page.mouse.move(box_x(page, sel), (box["top"] + box["bottom"]) / 2)
    page.mouse.wheel(0, 300)
    page.wait_for_function(f"document.querySelector({json.dumps(sel)}).scrollTop > 0")
    page.wait_for_timeout(200)
    assert page.evaluate("window.scrollY") == 0, "the page scrolled before the column did"


def box_x(page, sel: str) -> float:
    b = page.locator(sel).bounding_box()
    return b["x"] + b["width"] / 2


def test_tonights_side_column_scrolls_on_its_own(harness):
    h, page = drawn(harness, "#/tonight", wait="#view [data-page]")
    page.set_viewport_size({"width": 1440, "height": 560})
    page.wait_for_function("(() => { const s = document.querySelector('.tn-side');"
                           " return s.getBoundingClientRect().bottom <= innerHeight + 1; })()")
    scrolls_alone(page, ".tn-side")


def test_the_workspace_pane_scrolls_on_its_own(harness):
    h, page = drawn(harness, "#/page/302/review", wait=PANE)
    page.set_viewport_size({"width": 1440, "height": 600})
    page.wait_for_function("(() => { const s = document.querySelector('[data-pane]');"
                           " return s.getBoundingClientRect().bottom <= innerHeight + 1; })()")
    scrolls_alone(page, "[data-pane]")


# ------------------------------------------------------------- a highlighted bullet stays readable

DARK = """async (b64) => {
    const img = new Image();
    img.src = 'data:image/png;base64,' + b64;
    await img.decode();
    const c = document.createElement('canvas');
    c.width = img.width; c.height = img.height;
    const g = c.getContext('2d');
    g.drawImage(img, 0, 0);
    const d = g.getImageData(0, 0, c.width, c.height).data;
    let dark = 0;
    for (let i = 0; i < d.length; i += 4) if (0.2126 * d[i] + 0.7152 * d[i + 1] + 0.0722 * d[i + 2] < 90) dark += 1;
    return dark;
}"""


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_a_highlighted_bullet_keeps_its_words_readable(harness, theme):
    import base64

    h = harness("chromium", theme=theme)
    body = pdf(lines_of(REVIEWED["page"], None))
    h.page.route("**/api/applications/*/resume",
                 lambda route: route.fulfill(status=200, body=body, headers={"Content-Type": "application/pdf"}))
    h.answer("GET", APPLICATION, fixture="escaped")
    page = h.open("#/page/302/review", wait=PANE)
    page.wait_for_selector(FOUND)
    rows(page)[0].click()                                              # pinned: its bullets marked
    page.mouse.move(2, 2)
    settle(page)
    box = page.locator("[data-paper] .hl-box.hl-on").first
    box.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    shot = box.screenshot()
    dark = page.evaluate(DARK, base64.b64encode(shot).decode())
    assert dark > 20, f"the marked bullet's words are hidden under the mark ({dark} dark pixels)"


# ------------------------------------------------------------- no backslash escape on screen

def test_no_escape_reaches_the_requirements_the_posting_or_the_comments(harness):
    h, page = drawn(harness, "#/page/302/review", wait=PANE)
    reqs = page.locator(f"{PANE} [data-requirement] .hl-words").all_inner_texts()
    assert reqs[0] == "Full stack work across React and Python."             # its "\\- " gone, marker and all
    assert reqs[1] == "Front end tooling for R&D teams."
    for text in reqs:
        no_escape(text)
    no_escape(page.locator(f"{PANE} [data-row=screening]").inner_text())
    page.click("[role=tab]:has-text('Posting')")
    page.wait_for_selector("[data-tab-body=posting] [data-jd], [data-jd]")
    no_escape(page.locator("[data-jd]").first.inner_text())

    h2, drawer = drawn(harness, "#/postings/1401")
    drawer.wait_for_selector(f"{DRAWER} [data-comments]")
    fold = drawer.locator(f"{DRAWER} [data-req-fold]")
    if fold.get_attribute("open") is None:
        fold.locator("summary").click()
    table = drawer.locator(f"{DRAWER} [data-part=requirements]").inner_text()
    assert "3+ years building production backend services" in table
    no_escape(table)
    no_escape(drawer.locator(f"{DRAWER} [data-jd]").inner_text())
    first = drawer.locator(f"{DRAWER} [data-req='1'] td.first .quote").first.inner_text()
    assert first.startswith("3+ years building production backend services")         # no list marker before it
