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

import json
import re

import pytest

from tests.ui import load_retry, motion
from tests.ui.harness import SAMPLE, browsers, drawn, harness  # noqa: F401 (fixtures)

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


# ------------------------------------------------------------- the reviews' findings (issue 1462)


BUSY = """kind => { const cs = getComputedStyle(document.querySelector(`[data-hover="${kind}"]`));
                    return [cs.backgroundColor, cs.borderTopColor, cs.color]; }"""


@pytest.mark.parametrize("state", ["aria-busy", "disabled"])
def test_a_waiting_or_disabled_button_is_drawn_the_same_under_the_pointer(harness, state):
    """Every kind, and paid at each rank: hovering a button that waits, or can't be used, changes none of its colors."""
    page = kit(make(harness))
    kinds = ["filled", "tonal", "outlined", "quiet", "ink", "danger",
             "outlined paid", "tonal paid", "quiet paid", "filled paid"]
    page.evaluate("""([kinds, state]) => { const row = document.createElement('div');
        row.style.cssText = 'position:fixed;top:80px;left:300px;z-index:999;display:flex;gap:8px';
        for (const kind of kinds) { const b = document.createElement('button');
            b.className = `btn ${kind}`; b.dataset.hover = kind; b.setAttribute(state, 'true');
            b.style.transition = 'none'; b.textContent = kind; row.append(b); }
        document.body.append(row); }""", [kinds, state])
    page.mouse.move(1, 1)
    rest = {kind: page.evaluate(BUSY, kind) for kind in kinds}
    assert len({tuple(colors) for colors in rest.values()}) == 1, f"{state} buttons differ at rest: {rest}"
    for kind in kinds:
        page.hover(f"[data-hover='{kind}']")
        assert page.evaluate("k => document.querySelector(`[data-hover='${k}']`).matches(':hover')", kind)
        assert page.evaluate(BUSY, kind) == rest[kind], f"a {kind} button changes under the pointer while {state}"
    # the button in use again: a paid one keeps the paid fill under the pointer, never the accent's
    paid = "[data-hover='filled paid']"
    page.eval_on_selector(paid, "(b, state) => b.removeAttribute(state)", state)
    page.mouse.move(1, 1)
    fill = page.evaluate(BUSY, "filled paid")[0]
    page.hover(paid)
    assert page.evaluate(BUSY, "filled paid")[0] == fill != rest["filled paid"][0]


def test_one_toast_region_at_a_time_as_a_page_with_its_own_comes(harness):
    """From Notifications, which draws no Toaster, to Settings, which draws one: the frame's region is gone in the same
    turn the page's comes, so no toast is ever read out twice."""
    h = make(harness)
    page = h.open("#/notifications", query="?sample")
    page.wait_for_selector("[data-toasts]", state="attached")
    page.evaluate("""() => { const count = () => document.querySelectorAll('[data-toasts]').length;
        window.__regions = [count()];
        new MutationObserver(() => window.__regions.push(count())).observe(document.body, {childList: true, subtree: true});
        location.hash = '#/settings'; }""")
    page.wait_for_function("document.querySelector('#view h1')?.textContent === 'Settings' && "
                           "document.getElementById('view').dataset.phase === 'showing' && "
                           "document.querySelector('#view [data-toasts]') !== null")
    drawn(page)
    seen = page.evaluate("window.__regions")
    assert seen[0] == 1 and seen[-1] == 1 and max(seen) == 1, f"toast regions in the page, change by change: {seen}"


DRAWER = "[data-k=posting-drawer]"
FETCHES = """(() => { const real = window.fetch; window.fetch = (url, init) => {
    if (init?.method === 'DELETE') sessionStorage.setItem('deletes', JSON.stringify(
        [...JSON.parse(sessionStorage.getItem('deletes') ?? '[]'), [String(url), init.keepalive === true]]));
    return real(url, init); }; })()"""


def test_a_note_deleted_just_before_a_reload_is_deleted(harness):
    """The page going with an Undo still open sends the DELETE at once, kept alive past the page, and only once."""
    h = make(harness)
    h.page.add_init_script(FETCHES)
    h.answer("DELETE", "/api/postings/{posting_id}/notes/{note_id}", {"posting_id": 1401, "notes": [], "note_count": 0})
    page = h.open("#/postings/1401", wait=f"{DRAWER} [data-pnote='9']")
    page.click(f"{DRAWER} [data-pnote='9'] [data-pnote-delete]")
    page.wait_for_selector(f"{DRAWER} [data-pnote='9']", state="detached")
    assert page.evaluate("sessionStorage.getItem('deletes')") is None, "its Undo is still open"
    page.reload()
    page.wait_for_selector(f"{DRAWER} [data-posting-notes]")
    assert page.evaluate("JSON.parse(sessionStorage.getItem('deletes'))") == [["/api/postings/1401/notes/9", True]]


def test_a_posting_whose_reply_has_no_notes_keeps_the_note_he_adds(harness):
    """A reply with no `notes` opens with an empty box, and a note added there stays while the drawer is drawn again."""
    h = make(harness)
    reply = json.loads((SAMPLE / "postings.{posting_id}.json").read_text(encoding="utf-8"))
    del reply["notes"]
    h.answer("GET", "/api/postings/{posting_id}", reply)
    page = h.open("#/postings/1401", wait=f"{DRAWER} [data-pnote-none]")
    new = {"id": 30, "text": "Call booked.", "created_at": "2026-12-01T18:00:00Z", "edited_at": None}
    h.answer("POST", "/api/postings/1401/notes", {"posting_id": 1401, "notes": [new], "note_count": 1})
    asked = h.asked("GET", "/api/postings/1401")
    page.fill(f"{DRAWER} [data-pnote-new]", new["text"])
    with page.expect_response(lambda r: r.request.method == "GET" and r.url.endswith("/api/postings/1401")):
        page.click(f"{DRAWER} [data-pnote-add]")
    assert h.asked("GET", "/api/postings/1401") > asked      # the drawer's read asked again after the write
    drawn(page, 5)
    assert page.locator(f"{DRAWER} [data-pnote='30']").count() == 1, "the note he just added is gone from the box"


def test_in_landscape_the_drawer_keeps_its_body_and_buttons_clear_of_the_notch(harness):
    h = make(harness)
    h.page.set_viewport_size({"width": 844, "height": 390})
    page = kit(h)
    sides = """() => { const pad = s => parseFloat(getComputedStyle(document.querySelector(s)).paddingRight);
        return ['.dlg-head', '.drawer-body', '.dlg-foot'].map(s => pad(`[data-k=drawer] ${s}`)); }"""
    page.click("[data-k=open-ramp]")
    page.wait_for_selector("[data-k=drawer] .dlg-foot")
    assert page.evaluate(sides) == [22, 22, 22]
    page.add_style_tag(content=":root { --inset-right: 47px !important; }")
    assert page.evaluate(sides) == [69, 69, 69]
