"""
The kit page, #/kit, in a browser (docs/architecture.md §6, Proof, the new interface: The kit; docs/console/kit.md;
issue 463, gathered here by issue 1109), on the harness's fixtures (tests/ui/harness.py) in Chromium, one browser a
module: only what a browser shows. Motion checks 9 (a menu closes), 11 (a paid action is confirmed) and 15 (toasts) with
full motion at 1440 px light and reduced at 1024 px light; a dialog that never moves when its content does, its error
above its buttons cleared by the next key, and Escape closing one layer at a time; the drawer's scrim
and each overlay's scan are in tests/ui/test_scans.py (issue 1227). Moment 10 (Add changes tab) is checked on the frame's own Add, tests/ui/test_add.py. The Ask's
words, the layers' focus and the drawer's trap are checked in jsdom, ui/test/kit-463.test.ts. Marked slow: they need the
build and a browser.

The motion checks keep their windows. A timed reading (a window, a no-jump move, a count of frames) taken while the
load average is above the core count is no reading when it misses: the test skips at its end, giving it, once every
other assertion has passed. On a machine no busier than its cores it fails, and a near miss (under 20% of its bound,
one frame short, or a step drawn after a stall) runs the checks once more from a fresh page, that run deciding
(tests/ui/load_retry.py, issue 660).

The kit page's chunk is built only when ui/src/main.tsx routes `#/kit`, which neither issue 462's nor issue 463's
Touches line names (docs/decisions/issue-462.md): until it does, these tests skip, saying so.
"""

import re

import pytest

from tests.ui import load_retry, motion
from tests.ui.harness import browsers, drawn, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

CONFIGS = [(1440, "light", False), (1024, "light", True)]      # full motion, and reduced (issue 1109)
IDS = ["1440-light", "1024-light-reduced"]

UNROUTED = "#/kit isn't routed: ui/src/main.tsx needs `{ path: \"kit\", ... }`, outside issue 463's Touches line"


@pytest.fixture(autouse=True)
def routed(ui_dist):
    if not any((ui_dist / "assets").glob("page-kit-*.js")):
        pytest.skip(UNROUTED)


def make(harness, width: int = 1440, theme: str = "light", *, reduced: bool = False):
    h = harness("chromium", width=390 if width == 390 else 1440, theme=theme)
    if width == 1024:
        h.page.set_viewport_size({"width": 1024, "height": 768})
    if reduced:
        h.page.emulate_media(reduced_motion="reduce")
    return h


def kit(h, variant: str = ""):
    page = h.open("#/kit", query=f"?sample{'=' + variant if variant else ''}")
    page.wait_for_function("document.querySelector('#view h1')?.textContent === 'Kit' && "
                           "document.getElementById('view').dataset.phase === 'showing'")
    page.evaluate("document.fonts.ready")
    motion.install(page)
    return page


def spread(frames: list[dict], key: str, prop: str = "top") -> float:
    values = [f["tr"][key][prop] for f in frames if f["tr"].get(key)]
    assert values, f"{key} was never on screen"
    return max(values) - min(values)


def gone(page, selector: str, ms: int = 1000) -> None:
    page.wait_for_function("s => !document.querySelector(s)", arg=selector, timeout=ms)


# ------------------------------------------------------------- the motion checks: moments 9, 11 and 15


@pytest.mark.parametrize(("width", "theme", "reduced"), CONFIGS, ids=IDS)
def test_motion_checks_9_11_and_15(harness, width, theme, reduced):
    """Moments 9, 11 and 15; the menu gone by 200 ms, the toast's 8 to 10.5 px rise, the Ask gone by 260 ms and the
    Add body's no-jump on an overloaded machine are no reading (the test skips at its end), and on a quiet one fail, a
    near miss retried once (load_retry)."""
    with load_retry.readings():
        load_retry.once_more(lambda: checks_9_11_and_15(harness, width, theme, reduced))


def checks_9_11_and_15(harness, width, theme, reduced):
    page = kit(make(harness, width, theme, reduced=reduced))
    assert page.evaluate("matchMedia('(prefers-reduced-motion: reduce)').matches") == reduced

    # 9. a menu: arrow keys move inside it; it fades and shrinks to 98% in 90 ms; focus returns to its button
    page.locator("[data-k=menus]").scroll_into_view_if_needed()
    page.click("[data-k=menu]")
    page.wait_for_selector("[role=menu]:not(.out)")
    assert "The posting" in motion.focused(page)
    page.keyboard.press("ArrowDown")
    assert "Copy its link" in motion.focused(page)
    page.keyboard.press("End")
    assert "Archive" in motion.focused(page)
    page.keyboard.press("Home")
    assert "The posting" in motion.focused(page)
    page.wait_for_function("document.querySelector('[role=menu]').getAnimations().every(a => a.playState !== 'running')")
    pressed = []                                     # the page's clock once Escape is pressed: the 200 ms start there

    def escape():
        page.keyboard.press("Escape")
        pressed.append(page.evaluate("performance.now()"))

    frames = motion.record(page, escape, 240, {"menu": "[role=menu]"})   # 20% past 200 ms, to read a near miss
    seen = [f["tr"]["menu"] for f in frames if f["tr"].get("menu")]
    assert seen and any(0 < m["op"] < 1 for m in seen), "the menu didn't fade"
    widths = [m["w"] for m in seen]
    if reduced:
        assert max(widths) - min(widths) < 0.5, "under reduced motion the menu shrank"
    else:
        # Its frames show the shrink begun and never past 97.5%; the 98% it ends at is read from its keyframes: with
        # ease-in most of the shrink falls in the last frames of 90 ms, which a machine busy with the other test
        # workers starts late and never draws before the menu goes (issue 462, review of #636).
        assert min(widths) < max(widths) - 0.1 and min(widths) >= max(widths) * 0.975, \
            f"the menu went from {max(widths):.1f} to {min(widths):.1f} px wide: it didn't start to shrink to 98%"
        end = page.evaluate("""() => { for (const sheet of document.styleSheets) for (const rule of sheet.cssRules)
            if (rule instanceof CSSKeyframesRule && rule.name === 'menu-out') return rule.cssText; return ''; }""")
        assert re.search(r"scale\(calc\(1 - var\(--m\) \* 0?\.02\)\)", end), f"menu-out ends at {end!r}, not 98%"
    gone_at = next((f["t"] for f in frames if f["t"] >= pressed[0] and f["tr"].get("menu") is None), None)
    load_retry.within(None if gone_at is None else gone_at - pressed[0], high=200, said="the menu gone after Escape, in ms")
    assert "More actions" in motion.no_lost_focus(page, "BUTTON")
    assert page.locator("[data-k=chose]").inner_text() == "Nothing chosen."

    # 15. toasts: one at a time, a new one in the old one's place; Undo's draining line; the content's bottom center
    page.locator("[data-k=toasts]").scroll_into_view_if_needed()
    frames = motion.record(page, lambda: page.click("[data-k=toast-plain]"), 260, {"toast": "[data-toasts] .toast"})
    rise = spread(frames, "toast")
    if reduced:
        assert rise == 0, f"the first toast rose {rise:.1f} px"
    else:
        load_retry.within(rise, 8, 10.5, said="the first toast's rise, in px")
    page.click("[data-k=toast-three]")
    page.wait_for_function("document.querySelectorAll('[data-toasts] .toast').length === 1 && "
                           "document.querySelector('[data-toasts] .toast').textContent.startsWith('Third.')")
    assert page.locator("[data-toasts] .toast").count() == 1
    assert page.locator("[data-toasts] .toast").inner_text().startswith("Third.")
    assert page.locator("[data-toasts] .toast .drain").count() == 1
    box = page.eval_on_selector("[data-toasts] .toast", "e => { const r = e.getBoundingClientRect(); "
                                "return [r.left, r.right, r.bottom]; }")
    view = page.evaluate("[innerWidth, innerHeight]")
    rail = page.eval_on_selector(".column", "e => e.getBoundingClientRect().left")
    assert abs((box[0] + box[1]) / 2 - (rail + (view[0] - rail) / 2)) < 2, "the toast isn't centered on the content"
    if width <= 760:
        tabbar = page.eval_on_selector(".tabbar", "e => e.getBoundingClientRect().top")
        assert box[2] <= tabbar, "the toast covers the tab bar"
    else:
        assert view[1] - box[2] <= 40, "the toast isn't at the bottom"

    # 11. a paid action: the dialog leaves in 150 ms, focus returns to what asked, and a toast says nothing was sent
    page.locator("[data-k=asks]").scroll_into_view_if_needed()
    page.click("[data-k=ask-tailor]")
    page.wait_for_selector("[data-k=asked-tailor] [data-figure]")
    assert page.locator("[data-toasts] .toast:not(.out)").count() == 0, "a dialog opening clears the toast"
    gone(page, "[data-toasts] .toast", 400)
    page.wait_for_function("document.querySelector('[data-k=asked-tailor]').getAnimations({subtree: true})"
                           ".every(a => a.playState !== 'running')")              # its entrance over
    frames = motion.record(page, lambda: page.click("[data-k=asked-tailor] [data-go]"), 320,
                           {"ask": "[data-k=asked-tailor]"})
    there = [f for f in frames if f["tr"].get("ask")]
    assert there and any(f["tr"]["ask"]["op"] < 0.9 for f in there), "the Ask didn't fade as it left"
    # Timed from the last frame before the fade begins, not from before page.click, whose own checks for a target
    # that is visible and still take longer on a machine busy with the other test workers (issue 462, review of #636).
    fading = next(i for i, f in enumerate(frames) if f["tr"].get("ask") and f["tr"]["ask"]["op"] < 1)
    left = there[-1]["t"] - frames[max(0, fading - 1)]["t"]
    load_retry.within(left, high=260, said="the Ask's leaving, in ms")
    assert frames[-1]["tr"].get("ask") is None
    assert "Tailor" in motion.no_lost_focus(page, "BUTTON")
    assert page.locator("[data-toasts] .toast").inner_text().startswith("Sample data: nothing was sent.")


# ------------------------------------------------------------- the dialog and its layers


def test_a_dialog_never_moves_its_error_clears_and_escape_closes_one_layer(harness):
    page = kit(make(harness))
    opener = "[data-k=open-dialog]"
    page.click(opener)
    page.wait_for_selector("[data-k=dialog]")
    page.wait_for_function("document.querySelector('[data-k=dialog]').getAnimations({subtree: true})"
                           ".every(a => a.playState !== 'running')")              # its entrance over
    dialog = "[data-k=dialog]"

    def grow():
        page.click("[data-k=dialog-menu]")
        page.click("[role=menuitem]:has-text('Show more lines')")
        motion.wait(page, 120)

    frames = motion.record(page, grow, 100, {"box": dialog, "head": f"{dialog} .dlg-head"})
    assert page.locator("[data-k=more-lines]").is_visible()
    assert spread(frames, "box") < 1 and spread(frames, "head") < 1, "the dialog moved when its content grew"
    assert spread(frames, "box", "h") > 40, "its content didn't grow"

    page.click("[data-k=dialog-go]")
    error = page.locator(f"{dialog} [data-error]")
    assert error.inner_text() == "Type the company's name."
    assert error.evaluate("e => e.nextElementSibling.className") == "dlg-foot"
    page.locator(f"{dialog} input").focus()
    page.keyboard.press("Tab")
    assert error.count() == 1, "moving on isn't an edit"
    page.locator(f"{dialog} input").focus()
    page.keyboard.type("R")
    assert error.count() == 0

    page.click("[data-k=dialog-menu]")
    page.wait_for_selector("[role=menu]:not(.out)")
    page.keyboard.press("Escape")
    gone(page, "[role=menu]")
    assert page.locator(dialog).is_visible(), "Escape closed the dialog under the menu"
    assert "More choices" in motion.focused(page)
    for _ in range(12):
        page.keyboard.press("Tab")
        assert page.eval_on_selector(dialog, "e => e.contains(document.activeElement)"), "Tab left the dialog"
    page.keyboard.press("Escape")
    gone(page, dialog)
    assert "Add a company" in motion.no_lost_focus(page, "BUTTON")


# ------------------------------------------------------------- the overlays tests/ui/test_scans.py axes, each once


OVERLAYS = {"light": (("[data-k=open-dialog]", "[data-k=dialog]"), ("[data-k=open-add]", "[data-k=add]"),
                      ("[data-k=open-ramp]", "[data-k=drawer]")),
            "dark": (("[data-k=ask-tailor]", "[data-k=asked-tailor]"), ("[data-k=menu]", "[role=menu]"))}

