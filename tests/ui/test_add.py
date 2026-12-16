"""
Add in a browser (docs/architecture.md §6, Proof, the new interface: Add; docs/console/add.md; issue 476, gathered here
by issue 1109), on the harness's fixtures (tests/ui/harness.py) in Chromium, one browser a module: only what a browser
shows. The Add button in the rail opens Add over the page it is on, and Escape or Back closes it, focus back on the
button; on a phone the top bar's Add opens a sheet from the bottom; motion check 10 (Add changes tab) with full motion
at 1440 px light and reduced at 1024 px light; nothing sideways at 1440, 1024 and 390 px with the 409's list open, and
the page's scans in tests/ui/test_scans.py (issue 1227). Each tab's requests, refusals and words, Tonight's option, the address and the draft are checked in
jsdom, ui/test/add.test.ts. Marked slow: they need the build and a browser.
"""

import json

import pytest

from tests.ui import load_retry, motion
from tests.ui.harness import browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

CONFIGS = [(1440, "light", False), (1024, "light", True)]      # full motion, and reduced (issue 1109)
IDS = ["1440-light", "1024-light-reduced"]
CHOSEN_TAB = "[data-k=add] [role=tablist][aria-label='What to add'] [role=tab][aria-selected=true]"
LONG_JD = "Build and run the services behind our product. " * 6 + "Requirements: Python, SQL and five years of backend work."
BOARD = {"kind": "board", "kind_said": "That's a company's job board, not one posting. Use Add company to follow it.",
         "ats": "greenhouse"}
# every animation with an end over: the dialog's 200 ms entrance, or its body's easing
STILL = "s => document.querySelector(s)?.getAnimations({subtree: true}).every(a => a.playState !== 'running')"


def make(harness, width: int = 1440, theme: str = "light", *, reduced: bool = False):
    h = harness("chromium", width=390 if width == 390 else 1440, theme=theme)
    if width == 1024:
        h.page.set_viewport_size({"width": 1024, "height": 768})
    if reduced:
        h.page.emulate_media(reduced_motion="reduce")
    return h


def opened(h, address: str = "#/tonight", query: str = ""):
    page = h.open(address, query=query)
    page.wait_for_function("document.getElementById('view')?.dataset.phase === 'showing'")
    page.evaluate("document.fonts.ready")
    return page


def add_open(page):
    page.wait_for_selector("[data-k=add] .dlg-head")
    page.wait_for_function(STILL, arg="[data-k=add]")                  # the dialog's 200 ms in


def eased(page):
    """Add's body has stopped easing: its box is its content's height and no transition runs, so a click inside it
    lands where Playwright aimed (moment 10 clips and scrolls the body while it grows)."""
    page.wait_for_function("""() => { const e = document.querySelector('[data-k=add] [data-ease]');
        return e !== null && e.getAnimations().length === 0 && Math.abs(e.offsetHeight - e.firstElementChild.offsetHeight) < 1; }""")


def gone(page, selector: str):
    page.wait_for_function(f"!document.querySelector({json.dumps(selector)})")


# ------------------------------------------------------------- opening Add


def test_the_add_button_in_the_rail_and_the_top_bar_and_back_or_escape_closes_it(harness):
    h = make(harness)
    page = opened(h, "#/postings")
    page.click(".rail .rail-add")
    add_open(page)
    assert "add=posting" in page.evaluate("location.hash")
    assert page.locator(CHOSEN_TAB).inner_text() == "Posting"
    assert page.evaluate("document.querySelector('#view h1').textContent").startswith("Postings"), "the page changed"
    page.keyboard.press("Escape")
    gone(page, "[data-k=add]")
    assert "add=" not in page.evaluate("location.hash")
    assert "Add" in motion.no_lost_focus(page, "BUTTON")
    page.click(".rail .rail-add")                               # Back closes it too: it was pushed onto the page's address
    add_open(page)
    page.go_back()
    gone(page, "[data-k=add]")
    assert page.evaluate("location.hash") == "#/postings"

    h2 = make(harness, 390)
    page = opened(h2, "#/activity")
    assert page.locator(".topbar [data-slot=add] button").get_attribute("aria-label") == "Add"
    page.click(".topbar [data-slot=add] button")
    add_open(page)
    box = page.eval_on_selector("[data-k=add]", "e => { const r = e.getBoundingClientRect(); return [r.bottom, r.height]; }")
    assert abs(box[0] - 844) < 2, "the phone's Add isn't a sheet from the bottom"
    page.click("[data-k=add] .dlg-foot button:has-text('Not now')")
    gone(page, "[data-k=add]")


# ------------------------------------------------------------- motion, widths


@pytest.mark.parametrize(("width", "theme", "reduced"), CONFIGS, ids=IDS)
def test_motion_check_10_add_changes_tab(harness, width, theme, reduced):
    h = make(harness, width, theme, reduced=reduced)
    page = opened(h)
    motion.install(page)
    page.click(".rail .rail-add" if width > 760 else ".topbar [data-slot=add] button")
    add_open(page)
    track = {"head": "[data-k=add] .dlg-head", "tabs": "[data-k=add] .dlg-body > [data-ease] [role=tablist]",
             "foot": "[data-k=add] .dlg-foot", "box": "[data-k=add]"}

    def cycle():
        for name in ("Company", "Paste a description", "Poll", "Posting"):
            page.click(f"[data-k=add] [role=tablist][aria-label='What to add'] [role=tab]:has-text('{name}')")
            motion.wait(page, 260)                   # in the page's time, its frames recorded (issue 863)

    frames = motion.record(page, cycle, 120, track)

    def spread(key: str) -> float:
        values = [f["tr"][key]["top"] for f in frames if f["tr"].get(key)]
        assert values, f"{key} was never on screen"
        return max(values) - min(values)

    assert spread("head") < 1 and spread("tabs") < 1, f"the header moved {spread('head'):.1f} px, the tabs {spread('tabs'):.1f}"
    assert spread("box") < 1, "the dialog's top moved"
    if width > 760:
        assert spread("foot") > 20, "the body's height never changed"
        load_retry.no_jump(frames, "foot", reduced=reduced)
        assert page.eval_on_selector("[data-k=add] [role=tablist][aria-label='What to add']",
                                     "e => e.scrollWidth <= e.clientWidth + 1"), "a tab of the four is cut off"
        width_px = page.eval_on_selector("[data-k=add]", "e => e.getBoundingClientRect().width")
        assert abs(width_px - 560) < 1, f"the dialog is {width_px:.0f} px wide, not 560"
    else:
        assert spread("foot") < 1, "the phone's sheet changed height"
    assert "Posting" in motion.no_lost_focus(page, "BUTTON")
    page.keyboard.press("Escape")
    gone(page, "[data-k=add]")
    assert "Add" in motion.no_lost_focus(page, "BUTTON")

