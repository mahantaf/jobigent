"""
Issue 462: kit one on the kit page, #/kit, in a browser (docs/architecture.md §6, Proof, the new interface: The kit;
docs/console/kit.md), on the harness's fixtures (tests/ui/harness.py) in Chromium, one browser a module: the page only
in sample mode; at 390 px every target 40 px tall at least, inputs 16 px, a quiet button with a border, a table's rows
as cards titled by their first cell and nothing sideways; an empty table's one line; the waiting button; the
Segmented's keys and its scrolled edge; motion checks 7 (the track advances) and 8 (tabs) at 1440 px light, 390 px dark
and 1024 px light with reduced motion; and the page's scans in tests/ui/test_scans.py (issue 1227) at both widths. Marked slow: they need the build and a
browser.

The motion checks keep their windows. A timed reading (a window, a no-jump move, a count of frames) taken while the
load average is above the core count is no reading when it misses: the test skips at its end, giving it, once every
other assertion has passed. On a machine no busier than its cores it fails, and a near miss (under 20% of its bound,
one frame short, or a step drawn after a stall) runs the checks once more from a fresh page, that run deciding
(tests/ui/load_retry.py, issue 660).
"""

import pytest

from tests.ui import load_retry, motion
from tests.ui.harness import browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

CONFIGS = [(1440, "light", False), (390, "dark", False), (1024, "light", True)]
TARGETS = (".kit-page button:visible, .kit-page summary:visible, .kit-page .tick:visible, "
           ".kit-page .input:visible")


def make(harness, width: int = 1440, theme: str = "light", *, reduced: bool = False):
    h = harness("chromium", width=390 if width == 390 else 1440, theme=theme)
    if width == 1024:
        h.page.set_viewport_size({"width": 1024, "height": 768})
    if reduced:
        h.page.emulate_media(reduced_motion="reduce")
    return h


def kit(h):
    page = h.open("#/kit", query="?sample")
    page.wait_for_function("document.querySelector('#view h1')?.textContent === 'Kit' && "
                           "document.getElementById('view').dataset.phase === 'showing'")
    page.evaluate("document.fonts.ready")
    return page


def css(page, selector: str, prop: str) -> str:
    return page.eval_on_selector(selector, f"e => getComputedStyle(e).{prop}")


# ------------------------------------------------------------- the page, its widths and its states


def test_the_kit_page_shows_only_in_sample_mode(harness):
    h = make(harness)
    page = h.open("#/kit")
    page.wait_for_function("document.querySelector('#view h1')?.textContent === 'No such page.'")
    assert page.locator(".kit-page").count() == 0


def test_at_1440_a_quiet_button_has_no_border_and_the_table_has_its_header(harness):
    page = kit(make(harness))
    quiet = "[data-k=buttons-md] .btn.quiet"
    assert css(page, quiet, "borderTopColor") == "rgba(0, 0, 0, 0)"
    assert page.locator("[data-k=table-rows] thead").is_visible()
    assert css(page, "[data-k=table-rows] tbody tr", "display") == "table-row"
    assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0


def test_at_390_targets_are_40_px_inputs_16_px_quiet_has_a_border_and_rows_are_cards(harness):
    page = kit(make(harness, 390, "dark"))
    assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0
    small = page.eval_on_selector_all(TARGETS, """els => els.map(e => [e.className || e.tagName,
        (e.getAttribute('aria-label') || e.textContent).trim().slice(0, 30), e.getBoundingClientRect().height])
        .filter(([, , h]) => h < 40)""")
    assert not small, f"targets under 40 px at 390: {small}"
    assert page.eval_on_selector_all(".kit-page [role=tab]", "els => els.length") >= 10
    # five inputs: the fifth is the Pager's rows a page (issue 999)
    assert page.eval_on_selector_all(".kit-page .input", "els => els.map(e => getComputedStyle(e).fontSize)") == ["16px"] * 5
    line_strong = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--line-strong').trim()")
    border = css(page, "[data-k=buttons-md] .btn.quiet", "borderTopColor")
    assert border != "rgba(0, 0, 0, 0)"
    assert border == page.evaluate("c => { const d = document.createElement('i'); d.style.color = c; document.body.append(d);"
                                   " const v = getComputedStyle(d).color; d.remove(); return v; }", line_strong)
    # a table's rows are cards, each titled by its first cell, the others named by their column
    assert not page.locator("[data-k=table-rows] thead").is_visible()
    assert css(page, "[data-k=table-rows] tbody tr", "display") == "block"
    first = page.locator("[data-k=table-rows] tbody tr").first
    assert first.locator("td.first").inner_text() == "Northwind Labs"
    assert first.locator("td.first").evaluate("e => getComputedStyle(e, '::before').content") in ("none", "normal")
    role = first.locator("td[data-l=Role]")
    assert role.inner_text() == "Software Engineer"
    before = role.evaluate("e => getComputedStyle(e, '::before').content")
    assert before.replace('" "', "") == '"Role: "', f"the cell's column name shows as {before}"


def test_an_empty_table_shows_one_line_and_no_header(harness):
    page = kit(make(harness, 390))
    empty = page.locator("[data-k=table-empty]")
    assert empty.locator("table, th").count() == 0
    assert empty.inner_text().strip() == "Nothing was sent this week."


def test_the_waiting_button_keeps_its_width_starts_once_and_keeps_focus(harness):
    h = make(harness)
    h.page.clock.install()                                               # time flows; run_for jumps it
    page = kit(h)
    button = page.locator("[data-k=slow]")
    width = button.evaluate("e => e.getBoundingClientRect().width")
    button.click()
    page.wait_for_selector("[data-k=slow][aria-busy=true]")
    assert button.evaluate("e => e.getBoundingClientRect().width") == width
    assert css(page, "[data-k=slow]", "opacity") == "1"
    button.click(force=True)
    button.click(force=True)
    assert page.locator("[data-k=clicks]").inner_text() == "Started 1 time."
    assert motion.focused(page).startswith("BUTTON")
    assert "Tailor the page" in motion.focused(page)
    page.clock.run_for(1_500)                                            # what the button's action takes
    page.wait_for_selector("[data-k=slow]:not([aria-busy])", timeout=3000)
    button.click()
    assert page.locator("[data-k=clicks]").inner_text() == "Started 2 times."


def test_a_fields_error_clears_on_the_next_key(harness):
    page = kit(make(harness))
    field = page.locator("[data-k=field-error] input")
    assert field.get_attribute("aria-invalid") == "true"
    assert page.locator("[data-k=field-error] .error").inner_text() == "Write the company's name."
    field.focus()
    page.keyboard.press("Tab")
    assert page.locator("[data-k=field-error] .error").count() == 1      # moving on isn't a key that edits
    field.focus()
    page.keyboard.type("N")
    assert page.locator("[data-k=field-error] .error").count() == 0
    assert field.get_attribute("aria-invalid") is None


def arrived(page, name: str, key: str) -> None:
    """Focus reaches the tab named `name`: Radix's roving focus moves it on the next task, not in the key's event."""
    try:
        page.wait_for_function("n => document.activeElement?.textContent?.startsWith(n)", arg=name, timeout=2000)
    except Exception:
        raise AssertionError(f"{key}: focus on {motion.focused(page)}, not {name}") from None


def test_the_segmented_keys_and_its_scrolled_edge(harness):
    page = kit(make(harness, 390))
    tabs = "[data-k=tabs-play] [role=tab]"
    page.locator(tabs).first.focus()
    for key, name in (("ArrowRight", "Form"), ("ArrowRight", "Page"), ("ArrowRight", "Review"), ("End", "Page"),
                      ("Home", "Review"), ("ArrowLeft", "Page")):
        page.keyboard.press(key)
        arrived(page, name, key)
        assert page.locator(f"{tabs}[aria-selected=true]").inner_text().startswith(name)
    page.keyboard.press("Tab")
    assert motion.focused(page).startswith("DIV"), "Tab leaves the tablist for the panel"
    plain = "[data-k=tabs-plain] [role=tab]"
    page.locator(plain).first.focus()
    page.keyboard.press("ArrowRight")
    arrived(page, "Added", "ArrowRight")
    page.keyboard.press("ArrowRight")
    arrived(page, "All", "ArrowRight: the disabled tab is skipped and Right wraps")

    seg = "[data-k=tabs-scroll] [role=tablist]"
    assert page.eval_on_selector(seg, "e => e.scrollWidth > e.clientWidth")
    assert page.eval_on_selector(seg, "e => [e.classList.contains('fade-l'), e.classList.contains('fade-r')]") == [False, True]
    page.locator(f"{seg} [role=tab]").first.focus()
    page.keyboard.press("End")
    page.wait_for_function("""seg => { const s = document.querySelector(seg), t = s.querySelector('[aria-selected=true]');
        const a = s.getBoundingClientRect(), b = t.getBoundingClientRect();
        return b.left >= a.left - 1 && b.right <= a.right + 1 && s.classList.contains('fade-l'); }""", arg=seg, timeout=2000)
    assert "Failed" in motion.focused(page)


# ------------------------------------------------------------- the motion checks: moments 7 and 8


@pytest.mark.parametrize(("width", "theme", "reduced"), CONFIGS, ids=["1440-light", "390-dark", "1024-light-reduced"])
def test_motion_checks_7_and_8(harness, width, theme, reduced):
    """Moments 7 and 8; the line's 200 to 420 ms, its no-jump and the pill's 4 positions on an overloaded machine are no
    reading (the test skips at its end), and on a quiet one fail, a near miss retried once (load_retry)."""
    with load_retry.readings():
        load_retry.once_more(lambda: checks_7_and_8(harness, width, theme, reduced))


def checks_7_and_8(harness, width, theme, reduced):
    h = make(harness, width, theme, reduced=reduced)
    page = kit(h)
    motion.install(page)
    assert page.evaluate("matchMedia('(prefers-reduced-motion: reduce)').matches") == reduced

    # 7. the track advances: the line fills left to right in 280 ms, then the dot grows 60% to 115% to 100% in 180 ms
    page.locator("[data-k=track-play]").scroll_into_view_if_needed()
    row = "[data-k=track-play] .trackbox"
    track = {"line": f"{row} li:nth-child(3) > .line", "dot": f"{row} li:nth-child(4) > .dot"}
    duration = css(page, f"{row} li:nth-child(3) > .line", "transitionDuration")
    frames = motion.record(page, lambda: page.click("[data-k=advance]"), 700, track)
    lines = [(f["t"], f["tr"]["line"]["w"]) for f in frames]
    dots = [(f["t"], f["tr"]["dot"]["w"]) for f in frames]
    full = lines[-1][1]
    assert full > 10 and lines[0][1] < 1, f"the line went from {lines[0][1]:.1f} to {full:.1f} px"
    rest = dots[-1][1]
    assert abs(rest - 9) < 0.2, f"the dot ended {rest:.1f} px wide, not 9"
    if reduced:
        moving = sum(1 for (_, a), (_, b) in zip(lines, lines[1:]) if abs(b - a) > 0.1)
        assert moving <= 2, f"under reduced motion the line filled over {moving} frames"
        assert max(w for _, w in dots) - min(w for _, w in dots[1:]) < 0.2, "under reduced motion the dot changed size"
    else:
        assert duration == "0.28s", f"the line's transition is {duration}"
        load_retry.no_jump(frames, "line", reduced=False, prop="w")
        filled = next(t for t, w in lines if w >= full - 0.2)
        # Timed from the last frame before the line starts to fill to the first at its final width, not from before
        # page.click, whose own checks run slower on a machine busy with the other test workers.
        begun = next(i for i, (_, w) in enumerate(lines) if w > 0.01)
        ended = next(t for t, w in lines if abs(w - full) <= 0.01)
        took = ended - lines[max(0, begun - 1)][0]
        load_retry.within(took, 200, 420, said="the line's fill, in ms")
        biggest_t, biggest = max(dots, key=lambda tw: tw[1])
        assert biggest >= rest * 1.1, f"the dot grew to {biggest / rest:.0%} at most"
        assert min(w for _, w in dots) <= rest * 0.65, f"the dot started at {min(w for _, w in dots) / rest:.0%}"
        load_retry.within(biggest_t - filled, low=-40, said="the dot's peak after the line filled, in ms")
        early = [w for t, w in dots if t < filled - 40]
        assert all(w <= rest * 1.01 for w in early), "the dot grew before the line had filled"
    motion.no_lost_focus(page, "BUTTON")

    # 8. tabs: the pill slides in 180 ms, the content fades in over 120 ms and does not rise, focus stays on the tab
    play = "[data-k=tabs-play]"
    page.locator(play).scroll_into_view_if_needed()
    track = {"pill": f"{play} .seg-pill", "pane": f"{play} [role=tabpanel]:not([hidden])"}
    frames = motion.record(page, lambda: page.click(f"{play} [role=tab][data-tab=form]"), 420, track)
    lefts = {round(f["tr"]["pill"]["left"]) for f in frames}
    tops = [f["tr"]["pane"]["top"] for f in frames]
    fades = [f["tr"]["pane"]["op"] for f in frames]
    if reduced:
        assert len(lefts) <= 3, f"under reduced motion the pill passed through {len(lefts)} positions"
    else:
        load_retry.within(len(lefts), low=4, said="the pill's positions, in frames")
    assert max(tops) - min(tops) < 1, f"the pane moved {max(tops) - min(tops):.1f} px"
    assert min(fades) < 0.9 and fades[-1] == 1, f"the pane's opacity went {min(fades):.2f} to {fades[-1]:.2f}"
    assert "Form" in motion.no_lost_focus(page, "BUTTON")
    assert page.locator(f"{play} [role=tabpanel]:not([hidden])").inner_text().startswith("The form")
