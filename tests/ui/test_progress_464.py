"""
Issue 464: progress and loading in a browser (docs/architecture.md §6, Proof, the new interface: The kit, Progress and
loading; docs/console/progress.md), on the harness's fixtures (tests/ui/harness.py) in Chromium, one browser a module:
motion checks 16 (a table's first load), 21 (a page loading), 22 (a table loading again) and 23 (a tailor's pass) on
the kit page at 1440 px light, 390 px dark and 1024 px light with reduced motion; the top bar on a live route held by
Playwright for 149 ms and for 151 ms of the page's own clock, and slowed for real; the page's 8 second line on a fake
clock; every bar's role, its value only with an amount; and nothing moving under reduced motion. Marked slow: they need
the build and a browser.

The motion checks keep their windows. A timed reading (a window, a no-jump move, a count of frames) taken while the
load average is above the core count is no reading when it misses: the test skips at its end, giving it, once every
other assertion has passed. On a machine no busier than its cores it fails, and a near miss (under 20% of its bound,
one frame short, or a step drawn after a stall) runs the checks once more from a fresh page, that run deciding
(tests/ui/load_retry.py, issue 660).

The kit page's chunk is built only when ui/src/main.tsx routes `#/kit`, which issue 464's Touches line doesn't name
(docs/decisions/issue-462.md): until it does, the kit page's tests skip, saying so.
"""

import time

import pytest

from tests.ui import load_retry, motion
from tests.ui.harness import browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

CONFIGS = [(1440, "light", False), (390, "dark", False), (1024, "light", True)]
IDS = ["1440-light", "390-dark", "1024-light-reduced"]
UNROUTED = "#/kit isn't routed: ui/src/main.tsx needs `{ path: \"kit\", ... }`, outside issue 464's Touches line"
BAR = ".topprog"


def routed(ui_dist) -> None:
    if not any((ui_dist / "assets").glob("page-kit-*.js")):
        pytest.skip(UNROUTED)


def make(harness, width: int = 1440, theme: str = "light", *, reduced: bool = False, clock: bool = False):
    h = harness("chromium", width=390 if width == 390 else 1440, theme=theme, clock=clock)
    if width == 1024:
        h.page.set_viewport_size({"width": 1024, "height": 768})
    if reduced:
        h.page.emulate_media(reduced_motion="reduce")
    return h


def kit(h, address: str = "#/kit"):
    page = h.open(address, query="?sample")
    page.wait_for_function("document.getElementById('view')?.dataset.phase === 'showing'")
    page.evaluate("document.fonts.ready")
    motion.install(page)
    return page


def spread(frames: list[dict], key: str, prop: str = "top") -> float:
    values = [f["tr"][key][prop] + (f["sy"] if prop == "top" else 0) for f in frames if f["tr"].get(key)]
    assert values, f"{key} was never on screen"
    return max(values) - min(values)


def bars(page, selector: str = "[role=progressbar]") -> list[dict]:
    return page.eval_on_selector_all(selector, """els => els.map(e => ({
        label: e.getAttribute('aria-label'), now: e.getAttribute('aria-valuenow'), max: e.getAttribute('aria-valuemax'),
        hidden: e.closest('[aria-hidden=true]') !== null }))""")


def moving(page, selector: str) -> list[str]:
    """The animations running on the elements `selector` names, as their names."""
    return page.eval_on_selector_all(selector, """els => els.flatMap(e => [e, ...e.querySelectorAll('*')])
        .flatMap(e => e.getAnimations()).filter(a => a.playState === 'running')
        .map(a => a.animationName || a.transitionProperty || 'animation')""")


# ------------------------------------------------------------- the motion checks: moments 16, 21, 22 and 23


@pytest.mark.parametrize(("width", "theme", "reduced"), CONFIGS, ids=IDS)
def test_motion_checks_16_21_22_and_23(harness, ui_dist, width, theme, reduced):
    """Moments 16, 21, 22 and 23; the rows faded in by 900 ms and the top bar gone by 1500 ms on an overloaded machine
    are no reading (the test skips at its end), and on a quiet one fail, a near miss retried once (load_retry)."""
    routed(ui_dist)
    with load_retry.readings():
        load_retry.once_more(lambda: checks_16_21_22_and_23(harness, width, theme, reduced))


def checks_16_21_22_and_23(harness, width, theme, reduced):
    page = kit(make(harness, width, theme, reduced=reduced, clock=True))
    assert page.evaluate("matchMedia('(prefers-reduced-motion: reduce)').matches") == reduced

    # 16. a table's first load: grey rows inside its own box, then the rows fade in; nothing above moves
    page.locator("[data-k=rows-play]").scroll_into_view_if_needed()
    page.clock.run_for(1_000)                        # the first load, before anything is recorded, jumped past
    page.wait_for_selector("[data-k=table-loading] tr[data-key]")
    track = {"box": "[data-k=table-loading] .tblwrap", "search": "[data-k=search] input", "body": "[data-k=table-loading] tbody"}
    clicked = []                                     # the page's clock once the click is made: the 900 ms start there

    def reload():
        page.click("[data-k=reload]")
        clicked.append(page.evaluate("performance.now()"))

    frames = motion.record(page, reload, 1080, track)                   # 20% past 900 ms, to read a near miss
    assert any(f["tr"].get("box") for f in frames)
    assert spread(frames, "box") < 1 and spread(frames, "search") < 1, \
        f"the table's top moved {spread(frames, 'box'):.1f} px and the search {spread(frames, 'search'):.1f}"
    assert page.locator("[data-k=table-loading] tr.skel-row").count() == 0
    assert page.locator("[data-k=table-loading] tr[data-key]").count() == 3
    fades = [f["tr"]["body"]["op"] for f in frames if f["tr"].get("body")]
    assert any(op < 0.99 for op in fades), "the rows didn't fade in"
    dipped = next(i for i, f in enumerate(frames) if f["tr"].get("body") and f["tr"]["body"]["op"] < 0.99)
    shown = next((f["t"] for f in frames[dipped:] if f["tr"].get("body") and f["tr"]["body"]["op"] > 0.99), None)
    load_retry.within(None if shown is None else shown - clicked[0], high=900, said="the rows faded in, in ms")
    assert fades[-1] > 0.99, "the rows faded out again"
    assert "Load from the start" in motion.no_lost_focus(page, "BUTTON")

    # 22. a table loading again: a 2 px bar on its edge, the rows stay, the typing and the focus stay, the bar goes
    page.focus("[data-k=search] input")
    before = page.eval_on_selector_all("[data-k=table-loading] tr[data-key]", "rs => rs.map(r => r.dataset.key)")
    seen = {"edge": False}

    def type_eng():
        page.keyboard.type("eng", delay=30)
        seen["edge"] = page.locator("[data-k=table-loading] [data-edge]").count() == 1
        seen["height"] = page.eval_on_selector("[data-k=table-loading] [data-edge]", "e => e.getBoundingClientRect().height")
        seen["rows"] = page.eval_on_selector_all("[data-k=table-loading] tr[data-key]", "rs => rs.map(r => r.dataset.key)")

    frames = motion.record(page, type_eng, 900, {"tbl": "[data-k=table-loading] .tblwrap"})
    assert seen["edge"] and seen["height"] == 2, f"the edge bar: shown {seen['edge']}, {seen.get('height')} px"
    assert seen["rows"] == before, "the old rows went before the new ones came"
    assert spread(frames, "tbl") < 1, f"the table moved {spread(frames, 'tbl'):.1f} px"
    assert page.input_value("[data-k=search] input") == "eng"
    assert motion.no_lost_focus(page, "INPUT")
    assert page.locator("[data-k=table-loading] [data-edge]").count() == 0, "the edge bar was still on"
    page.fill("[data-k=search] input", "")

    # 23. a tailor's pass: three segments, one marked as now, the count said aloud
    segs = page.eval_on_selector("[data-k=tailor] .segs", """s => [s.children.length,
        s.querySelectorAll('.done').length, s.querySelectorAll('.now').length, s.getAttribute('aria-valuenow'),
        s.getAttribute('aria-valuemax')]""")
    assert segs == [3, 1, 1, "2", "3"], f"segments: {segs}"
    said = page.locator("[data-k=tailor] .job-words")
    assert said.inner_text() == "Tailoring, pass 2 of 3" and said.get_attribute("aria-live") == "polite"
    page.click("[data-k=next-pass]")
    assert said.inner_text() == "Tailoring, pass 3 of 3"
    assert page.eval_on_selector("[data-k=tailor] .segs", "s => s.querySelectorAll('.done').length") == 2
    box = page.eval_on_selector("[data-k=tailor]", "e => e.getBoundingClientRect().top")
    page.click("[data-k=next-pass]")
    assert page.locator("[data-k=tailor] .job-result").inner_text() == "The page is ready: it passed every check."
    assert page.eval_on_selector("[data-k=tailor]", "e => e.getBoundingClientRect().top") == box

    # 21. a page loading: the heading at once, grey blocks, the top bar, then the page; the heading never moves
    page.evaluate("window.scrollTo(0, 0)")
    page.click("[data-k=open-loading]")
    page.wait_for_function("document.querySelector('#view .pageskel') !== null && "
                           "document.getElementById('view').dataset.phase === 'showing'")
    assert "H1" in motion.no_lost_focus(page, "H1")
    frames = motion.record(page, lambda: None, 1800, {"h": "#view h1", "bar": BAR})   # 20% past 1500 ms, for a near miss
    assert page.locator("#view [data-page]").count() == 1 and page.locator("#view .pageskel").count() == 0, \
        "the page never landed"
    seen_h = [f for f in frames if f["tr"].get("h")]
    assert seen_h and spread(seen_h, "h") < 0.5, f"the heading moved {spread(seen_h, 'h'):.1f} px"
    ops = [f["tr"]["bar"]["op"] for f in frames if f["tr"].get("bar")]
    assert max(ops) > 0.99, f"the top bar's opacity peaked at {max(ops):.2f}"
    lit = next(i for i, f in enumerate(frames) if f["tr"].get("bar") and f["tr"]["bar"]["op"] > 0.99)
    out = next((f["t"] for f in frames[lit:] if f["tr"].get("bar") and f["tr"]["bar"]["op"] < 0.01), None)
    load_retry.within(None if out is None else out - frames[0]["t"], high=1500, said="the top bar gone, in ms")
    assert ops[-1] < 0.01, f"the top bar's opacity ended at {ops[-1]:.2f}"
    assert "H1" in motion.no_lost_focus(page, "H1")


# ------------------------------------------------------------- the top bar: 149 and 151 ms, and a slowed route


def held(page, path: str) -> list:
    """`GET path` held until the test lets it go: the routes held, in order."""
    waiting: list = []
    page.route(f"**{path}", lambda route: waiting.append(route))
    return waiting


def test_a_request_under_150_ms_shows_no_bar_and_one_over_does(harness):
    h = make(harness, clock=True)
    page = h.page
    page.clock.pause_at(time.time() + 60)
    for ms, shows in ((149, False), (151, True)):
        waiting = held(page, "/api/activity")
        page.goto(f"http://proof.test/next/?r={ms}#/tonight")
        page.wait_for_selector("main h1")
        for _ in range(100):
            if waiting:
                break
            page.wait_for_timeout(20)
        assert waiting, "the frame never asked for GET /api/activity"
        page.clock.run_for(ms)
        page.wait_for_timeout(60)
        state = page.get_attribute(BAR, "data-busy")
        assert state == ("on" if shows else "off"), f"{ms} ms into the read the bar is {state}"
        waiting.pop().fulfill(status=200, content_type="application/json",
                              body=(h.folder / "activity.json").read_bytes())
        page.wait_for_timeout(200)
        page.clock.run_for(1)
        page.wait_for_timeout(60)
        assert page.get_attribute(BAR, "data-busy") == ("ending" if shows else "off")
        page.clock.run_for(600)
        page.wait_for_timeout(60)
        assert page.get_attribute(BAR, "data-busy") == "off"
        assert page.inner_text("[data-working]") == "Tailor: Northwind Labs, and 2 in a batch"
        page.unroute("**/api/activity")


def test_a_held_route_runs_the_bar_then_it_fades(harness):
    h = make(harness)
    page = h.page
    waiting = held(page, "/api/activity")
    page.goto("http://proof.test/next/#/tonight")
    page.wait_for_selector("main h1")
    page.wait_for_function("document.querySelector('.topprog')?.dataset.busy === 'on'", timeout=2000)
    assert bars(page, BAR) == [{"label": "Waiting for the API", "now": None, "max": None, "hidden": False}]
    page.wait_for_timeout(400)
    assert len(waiting) == 1
    waiting.pop().fallback()
    page.wait_for_function("document.querySelector('.topprog').dataset.busy === 'off'", timeout=3000)
    # The fade is waited for, not read after a fixed 50 ms: on a machine busy with the other test workers its last
    # frames come late (issue 462, review of #636).
    page.wait_for_function("s => +getComputedStyle(document.querySelector(s)).opacity === 0", arg=BAR, timeout=1000)
    box = page.eval_on_selector(BAR, "e => { const r = e.getBoundingClientRect(); return [r.top, r.left, r.height]; }")
    rail = page.eval_on_selector(".column", "e => e.getBoundingClientRect().left")
    assert box == [0, rail, 3], f"the bar is at {box}, not 3 px at the top of the page column"


# ------------------------------------------------------------- the 8 second line, and every bar


def test_still_loading_after_8_seconds_with_retry(harness, ui_dist):
    routed(ui_dist)
    h = make(harness, clock=True)
    page = h.page
    page.goto("http://proof.test/next/?sample#/kit?wait=60000")
    page.wait_for_selector("#view .pageskel")
    page.clock.pause_at(page.evaluate("Date.now()") / 1000 + 0.2)
    page.clock.run_for(7_000)
    assert page.locator("[data-still]").count() == 0
    page.clock.run_for(1_100)
    line = page.locator("[data-still]")
    assert line.inner_text().startswith("Still loading. The server may be busy.")
    assert page.locator("#view h1").inner_text() == "Kit"
    line.get_by_role("button", name="Retry").click()
    page.clock.run_for(100)
    assert page.locator("[data-still]").count() == 0
    page.clock.run_for(8_100)
    assert page.locator("[data-still]").count() == 1


def test_every_bar_has_a_value_only_with_an_amount_and_nothing_moves_under_reduced_motion(harness, ui_dist):
    routed(ui_dist)
    h = make(harness, reduced=True, clock=True)
    page = kit(h)
    page.locator("[data-k=jobs]").scroll_into_view_if_needed()
    for k, label, now, top in (("tailor", "Tailoring", "2", "3"), ("night", "Postings read tonight", "41", "150"),
                               ("fill", "Fields filled", "11", "22"), ("pile", "Read", "12", "39")):
        bar = bars(page, f"[data-k={k}] [role=progressbar]")
        assert bar == [{"label": label, "now": now, "max": top, "hidden": False}], f"{k}: {bar}"
    for k, label in (("tailor-unknown", "Tailoring"), ("night-unknown", "Postings read tonight"),
                     ("fill-unknown", "Fields filled"), ("review", "Reviewing")):
        bar = bars(page, f"[data-k={k}] [role=progressbar]")
        assert bar == [{"label": label, "now": None, "max": None, "hidden": False}], f"{k}: {bar}"
    words = page.locator("[data-k=jobs]").inner_text()
    assert "%" not in words
    assert page.locator("[data-k=night] .job-words").inner_text() == \
        "Round 2 of 3 batches. 41 of about 150 postings read. $2.74 of $10.00 spent."
    assert page.locator("[data-k=fill] .job-words").inner_text() == "Filling the form on the server: 11 of 22 fields"
    assert page.locator("[data-k=pile] .job-words").inner_text() == "12 of 39 read"
    # under reduced motion a moving bar is still and half-tone, and a waiting button's spinner steps, never turns
    assert moving(page, "[data-k=jobs] .pbar:not(.det)") == []
    assert page.eval_on_selector("[data-k=review] .pbar > i", "e => +getComputedStyle(e).opacity") == 0.5
    page.fill("[data-k=read-ms] input", "1500")
    page.click("[data-k=read]")
    page.wait_for_function("document.querySelector('.topprog').dataset.busy === 'on'")
    assert moving(page, ".topprog") == []
    spin = page.eval_on_selector("[data-k=read] .spin", "e => e.getAnimations().map(a => a.animationName)")
    assert spin == ["kit-stepdots"], f"the spinner runs {spin}"
    page.click("[data-k=reload]")
    page.wait_for_selector("[data-k=table-loading] tr.skel-row")
    assert moving(page, "[data-k=table-loading] .skel") == []
    page.clock.run_for(1_500)                                            # the read's own 1.5 s
    page.wait_for_function("document.querySelector('.topprog').dataset.busy === 'off'", timeout=3000)

