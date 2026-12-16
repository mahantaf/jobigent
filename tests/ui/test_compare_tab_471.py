"""
Issue 471: the workspace's Compare tab in a browser (docs/architecture.md §6, Proof, the new interface: The workspace,
Compare; docs/console/workspace.md), on the harness's fixtures (tests/ui/harness.py) in Chromium, one browser a module.
The two pages are invented PDFs built here from the reply's own page views, so the text layer holds each bullet: every
change has its row and, found in the PDF, its mark on each page it prints on (green new, red struck through, blue
moved, the changed words inside a rewording); pointing at a row outlines its bullet on both pages; a refresh moves no
fold, view, switch, scroll or focus; Use revised, and what follows it (the page column's new page, the score projected,
Review the new page, the fixes gone from Revise), and Keep current; motion check 13, One page, switch cross-fading in
160 ms, in the frame's three configurations, the phone's switch as text with the list first; the page's scans in tests/ui/test_scans.py (issue 1227); and
nothing sideways at 1440, 1024 or 390 px. Marked slow: they need the build and a browser.
"""

import json

import pytest

from tests.ui import motion
from tests.ui.harness import SAMPLE, browsers, harness  # noqa: F401 (fixtures)
from tests.ui.test_workspace import pdf

pytestmark = pytest.mark.slow

ROUTE = "/api/applications/{application_id}"
COMPARE = "/api/applications/{application_id}/compare"
BODY = "[data-workspace][data-settled] [data-tab-body=compare]"
CONFIGS = [(1440, "light", False), (390, "dark", False), (1024, "light", True)]
IDS = ["1440-light", "390-dark", "1024-light-reduced"]


def reply(variant: str = "") -> dict:
    name = "applications.{application_id}.compare" + (f"@{variant}" if variant else "")
    return json.loads((SAMPLE / f"{name}.json").read_text(encoding="utf-8"))


def lines_of(view: dict) -> list[list[str]]:
    """A page view as PDF lines: a section, its roles, each bullet; a long bullet broken over two lines, the first
    break at a hyphen inside a word, as TeX breaks one."""
    out: list[str] = []
    for s in view["sections"]:
        out.append(s["section"])
        for r in s["roles"]:
            out.append(r["role"])
            for b in r["bullets"]:
                text = b["text"] or ""
                if "configuration" in text:
                    head, tail = text.split("configuration", 1)
                    out += [f"{head}con-", f"figuration{tail}"]
                elif len(text) > 80:
                    cut = text.rfind(" ", 0, 70)
                    out += [text[:cut], text[cut + 1:]]
                else:
                    out.append(text)
    return [out]


def make(harness, width: int = 1440, theme: str = "light", *, reduced: bool = False, variant: str = "compare-reviewed"):
    """A harness at `width` whose application's page and revised page are PDFs of the reply's two page views."""
    h = harness(width=390 if width == 390 else 1440, theme=theme)
    if width not in (390, 1440):
        h.page.set_viewport_size({"width": width, "height": 768})
    if reduced:
        h.page.emulate_media(reduced_motion="reduce")
    data = reply(variant)
    current, revised = pdf(lines_of(data["current"])), pdf(lines_of(data["revised"]))
    h.pdfs = []

    def answer(body):
        def fulfil(route):
            h.pdfs.append(route.request.url.split("proof.test")[1])
            route.fulfill(status=200, body=body, headers={"Content-Type": "application/pdf"})
        return fulfil

    h.page.route("**/api/applications/*/resume", answer(current))
    h.page.route("**/api/jobs/*/revised/resume", answer(revised))
    h.answer("GET", ROUTE, fixture="compare")
    h.answer("GET", COMPARE, fixture=variant)
    return h


def opened(h, *, pdfs: bool = True):
    page = h.open("#/page/302/compare", wait=BODY)
    if pdfs:
        page.wait_for_selector(f"{BODY} [data-pdf-page=current][data-found]")
        page.wait_for_selector(f"{BODY} [data-pdf-page=revised][data-found]")
    page.wait_for_timeout(250)
    return page


def outlined(page, at: int) -> set[str]:
    """The pages on which change `at`'s bullet is outlined."""
    return set(page.evaluate("""at => [...document.querySelectorAll(`[data-pdf-page] .cmp-box.cmp-on[data-change='${at}']`)]
        .map(b => b.closest('[data-pdf-page]').dataset.pdfPage)""", at))


def sideways(page) -> int:
    return page.evaluate("document.documentElement.scrollWidth - window.innerWidth")


def toast(page, text: str) -> None:
    page.wait_for_function("t => document.querySelector('.toast:not(.out)')?.textContent.includes(t)", arg=text)


def test_every_change_has_its_row_and_its_mark_on_the_pdfs_and_a_refresh_moves_nothing(harness):
    h = make(harness)
    page = opened(h)
    body = page.locator(BODY)
    data = reply("compare-reviewed")
    assert body.locator("[data-count-said]").inner_text() == data["count_said"]
    assert body.locator("[data-scores-said]").inner_text() == data["scores_said"]
    rows = body.locator("[data-change-row]")
    assert rows.count() == len(data["changes"])
    marks = page.evaluate("""() => [...document.querySelectorAll('[data-pdf-page] .cmp-box')]
        .map(b => [b.closest('[data-pdf-page]').dataset.pdfPage, +b.dataset.change, b.dataset.mark])""")
    for at, change in enumerate(data["changes"]):
        assert change["said"] in rows.nth(at).inner_text()
        sides = {side for side, i, mark in marks if i == at and mark == change["mark"]}
        expect = {"added": {"revised"}, "removed": {"current"}}.get(change["mark"], {"current", "revised"})
        assert sides == expect, (change["said"], sides)                      # a change with no mark fails here
    assert body.locator("[data-not-found]").count() == 0                      # every bullet found whole and once
    for side, kind in (("current", "removed"), ("revised", "added")):         # the changed words, on each page
        assert body.locator(f"[data-pdf-page={side}] .cmp-wbox.cmp-w-{side}").count() >= 2, kind
    two_lines = page.evaluate("""() => document.querySelectorAll(
        "[data-pdf-page=current] .cmp-box[data-change='3']").length""")       # Quillmark's, broken at its hyphen
    assert two_lines == 2

    row = rows.nth(0)                                                          # the moved bullet: both pages outlined
    row.hover()
    assert outlined(page, 0) == {"current", "revised"}
    assert all(page.evaluate("""() => [...document.querySelectorAll("[data-pdf-page] .cmp-box.cmp-on")]
        .map(b => getComputedStyle(b).outlineStyle === 'solid')"""))
    page.mouse.move(2, 2)
    assert page.locator("[data-pdf-page] .cmp-box.cmp-on").count() == 0

    links = page.eval_on_selector_all("[data-open-tab]", "as => as.map(a => [a.dataset.openTab, a.getAttribute('href'), a.target])")
    assert links == [["current", "/api/applications/302/resume", "_blank"], ["revised", "/api/jobs/13/revised/resume", "_blank"]]

    fold = rows.nth(1).locator("details")                                     # the rewording, before and after
    fold.locator("summary").click()
    words = fold.inner_text()
    assert "Before:" in words and "After:" in words
    rows.nth(1).focus()
    pane = page.locator("[data-pane]")
    pane.evaluate("p => { p.scrollTop = 140; }")
    top = pane.evaluate("p => p.scrollTop")
    asked = h.asked("GET", COMPARE), h.asked("GET", ROUTE)
    page.evaluate("window.dispatchEvent(new Event('visibilitychange')); window.dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(500)
    assert h.asked("GET", ROUTE) > asked[1]
    assert fold.evaluate("d => d.open") and pane.evaluate("p => p.scrollTop") == top
    assert page.evaluate("document.activeElement.dataset.changeRow") == "1"
    assert outlined(page, 1) == {"current", "revised"}                       # still pointed at
    assert len([p for p in h.pdfs if p.endswith("/revised/resume")]) == 1   # the revised PDF asked once
    h.close()


def test_use_revised_and_what_follows_then_keep_current_and_a_refusal(harness):
    h = make(harness, variant="")
    page = opened(h)
    sent = []
    page.on("request", lambda r: sent.append(r.url.split("proof.test")[1]) if r.method == "POST" else None)
    asked_pdf = len([p for p in h.pdfs if p.endswith("/applications/302/resume")])
    h.answer("POST", "/api/jobs/13/use-revised", {"id": 13})
    h.answer("GET", ROUTE, fixture="compare-used")
    page.click(f"{BODY} [data-use]")
    toast(page, "The revised page is your page now.")
    page.wait_for_selector(f"{BODY} [data-chose=use]")
    assert sent == ["/api/jobs/13/use-revised"]
    assert page.evaluate("document.activeElement.dataset.chose") == "use"
    page.wait_for_function("() => document.querySelector('[data-head] .btn.filled')?.textContent === 'Review the new page'")
    page.wait_for_function(f"() => document.querySelectorAll('.ws-sheet.drawn').length > 0")
    page.wait_for_timeout(300)
    assert len([p for p in h.pdfs if p.endswith("/applications/302/resume")]) == asked_pdf + 1   # the new page
    page.get_by_role("tab", name="Review", exact=True).click()
    page.wait_for_selector("[data-tab-body=review] [data-projected-new]")    # the score reads projected
    page.get_by_role("tab", name="Revise", exact=True).click()
    page.wait_for_selector("[data-tab-body=revise]")
    assert page.locator("[data-tab-body=revise] [data-fix-row]").count() == 0   # the fixes it applied left the list

    h.answer("GET", ROUTE, fixture="compare")                                 # another one waiting: Keep current
    h.answer("POST", "/api/jobs/13/keep-current", {"id": 13})
    page.evaluate("location.hash = '#/page/303/compare'")
    page.wait_for_selector("[data-workspace='303'][data-settled] [data-tab-body=compare] [data-keep]")
    page.click(f"{BODY} [data-keep]")
    toast(page, "Kept the current page. The revised one is discarded.")
    assert sent[-1] == "/api/jobs/13/keep-current"

    page.evaluate("location.hash = '#/page/304/compare'")                     # refused: its sentence, the buttons stay
    page.wait_for_selector("[data-workspace='304'][data-settled] [data-tab-body=compare] [data-use]")
    h.answer("POST", "/api/jobs/13/use-revised", {"detail": "The revised page was already used."}, status=409)
    page.click(f"{BODY} [data-use]")
    toast(page, "The revised page was already used.")
    assert page.locator(f"{BODY} [data-use]").count() == 1 and page.locator(f"{BODY} [data-chose]").count() == 0
    h.close()


@pytest.mark.parametrize(("width", "theme", "reduced"), CONFIGS, ids=IDS)
def test_motion_check_13_one_page_switch(harness, width, theme, reduced):
    h = make(harness, width, theme, reduced=reduced)
    phone = width == 390
    page = opened(h, pdfs=not phone)
    motion.install(page)
    if phone:                                                                  # the list first, at reading size
        changed, pages = page.locator(f"{BODY} [data-changed]").bounding_box(), page.locator(f"{BODY} [data-pages]").bounding_box()
        assert changed["y"] < pages["y"]
        size = page.eval_on_selector(f"{BODY} [data-change-row] [data-said]", "p => parseFloat(getComputedStyle(p).fontSize)")
        assert size >= 15
        assert page.locator(f"{BODY} [data-stage] [data-text-page]").count() == 2
        assert page.locator(f"{BODY} [data-show-label]").count() == 0
        assert page.locator(f"{BODY} [role=tablist][aria-label='How to show the pages']").count() == 0
    else:
        page.get_by_role("tab", name="One page, switch").click()
        page.wait_for_selector(f"{BODY} [data-stage] [data-pdf-page=revised][data-found]")
        page.wait_for_selector(f"{BODY} [data-stage] [data-pdf-page=current][data-found]")
        page.wait_for_timeout(250)
    stage = f"{BODY} [data-stage]"
    tab = page.get_by_role("tab", name="Current 81.2")
    tab.scroll_into_view_if_needed()                                           # the switch on screen, as he'd click it
    page.wait_for_timeout(100)
    before = page.evaluate("scrollY")
    track = {"cur": f"{stage} [data-side=current]", "rev": f"{stage} [data-side=revised]", "stage": stage}
    frames = motion.record(page, lambda: tab.click(), 420, track)
    mid = [f for f in frames if f["tr"]["cur"] and 0.05 < f["tr"]["cur"]["op"] < 0.95]
    assert mid, "no frame was seen mid-fade"                                   # the two cross-fade, in place
    assert all(0.04 < f["tr"]["rev"]["op"] + f["tr"]["cur"]["op"] < 1.96 for f in mid)
    assert frames[-1]["tr"]["cur"]["op"] > 0.99 and frames[-1]["tr"]["rev"]["op"] < 0.01
    spans = [f["t"] for f in frames if f["tr"]["cur"] and 0.01 < f["tr"]["cur"]["op"] < 0.99]
    assert 100 <= spans[-1] - spans[0] + 34 <= 260, spans[-1] - spans[0]     # about 160 ms
    assert {f["sy"] for f in frames} == {before}                              # scroll unchanged
    motion.still(frames, "stage")
    assert frames[-1]["tr"]["cur"]["top"] == frames[0]["tr"]["rev"]["top"]   # the same place
    motion.no_lost_focus(page, "BUTTON")
    assert sideways(page) <= 0
    h.close()

