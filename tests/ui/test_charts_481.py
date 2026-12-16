"""
Issue 481: the chart kit on the kit page, #/kit, in a browser (docs/architecture.md §6, Proof, the new interface:
Charts; docs/console/charts.md; the plan's §6.6 and §7.6 moment 20), on the harness's fixtures (tests/ui/harness.py) in
Chromium, one browser a module: each of the five forms drawn from its data; the tooltip on hover, keyboard focus and a
tap; Tab through the marks, each read out as a sentence; the legend in the order the marks are drawn; the box 358 px
wide clipping no label and drawn again when its width changes; the same nodes, and the tooltip still open, after a
refresh with the same numbers; motion check 20 at 1440 px light, 390 px dark and 1024 px light with reduced motion;
the fold that holds them on the kit page; the charts' scan with a table and a tooltip showing is
the kit's in tests/ui/test_scans.py (issue 1227). Marked slow: they
need the build and a browser.
"""

import re

import pytest

from tests.ui import load_retry, motion
from tests.ui.harness import browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

CONFIGS = [(1440, "light", False), (390, "dark", False), (1024, "light", True)]
SENTENCE = re.compile(r"^(\$[\d,.]+|[\d,.]+ [a-z]+)( [^.]+)?\. .+\.$")   # its number and unit first


def make(harness, width: int = 1440, theme: str = "light", *, reduced: bool = False):
    h = harness("chromium", width=390 if width == 390 else 1440, theme=theme)
    if width == 1024:
        h.page.set_viewport_size({"width": 1024, "height": 768})
    if reduced:
        h.page.emulate_media(reduced_motion="reduce")
    return h


def kit(h):
    page = h.open("#/kit?charts", query="?sample")
    page.wait_for_function("document.querySelector('#view h1')?.textContent === 'Kit' && "
                           "document.getElementById('view').dataset.phase === 'showing'")
    page.evaluate("document.fonts.ready")
    page.wait_for_function("document.querySelectorAll('[data-k=charts] .chart svg').length === 14")
    return page


def test_the_charts_fold_draws_nothing_until_it_opens(harness):
    page = make(harness).open("#/kit", query="?sample")
    page.wait_for_function("document.getElementById('view').dataset.phase === 'showing'")
    assert page.locator("[data-k=charts] svg, [data-k=charts] .chart-panel").count() == 0
    page.click("[data-k=charts] summary")
    page.wait_for_function("document.querySelectorAll('[data-k=charts] .chart svg').length === 14")


def tip(page) -> str | None:
    """The tooltip's text while it shows, else None."""
    return page.evaluate("""() => { const t = document.querySelector('.chart-tip.on');
        return t && +getComputedStyle(t).opacity > 0 ? t.innerText.replace(/\\n/g, ' | ') : null; }""")


def wait_tip(page, starts: str, ends: str = "") -> str:
    """The tooltip's text once it shows, starting with `starts` and ending with `ends`."""
    try:
        page.wait_for_function("""([s, e]) => { const t = document.querySelector('.chart-tip.on');
            return t && +getComputedStyle(t).opacity > 0 && t.innerText.startsWith(s) && t.innerText.endsWith(e); }""",
                               arg=[starts, ends], timeout=2000)
    except Exception:
        raise AssertionError(f"no tooltip {starts!r} ... {ends!r}: {tip(page)!r}") from None
    return tip(page) or ""


def marks(page, panel: str) -> list[dict]:
    return page.eval_on_selector_all(f"[data-k={panel}] .mark", """ms => ms.map(m => ({
        id: m.dataset.mark, label: m.getAttribute('aria-label'), tab: m.getAttribute('tabindex'),
        shapes: [...m.querySelectorAll('path, rect:not(.hit), circle')].map(s => ({ cls: s.getAttribute('class'),
          box: (({ x, y, width, height }) => ({ x, y, w: width, h: height }))(s.getBBox()),
          fill: getComputedStyle(s).fill, dash: getComputedStyle(s).strokeDasharray })),
        texts: [...m.querySelectorAll('text')].map(t => ({ cls: t.getAttribute('class'), s: t.textContent,
          x: t.getBBox().x, fill: getComputedStyle(t).fill })) }))""")


def color(page, token: str) -> str:
    return page.evaluate("""t => { const d = document.createElement('i');
        d.style.color = getComputedStyle(document.documentElement).getPropertyValue(t); document.body.append(d);
        const v = getComputedStyle(d).color; d.remove(); return v; }""", token)


# ------------------------------------------------------------- each form from its data


def test_each_form_is_drawn_from_its_data(harness):
    page = kit(make(harness))
    series = [color(page, f"--s{i}") for i in (1, 2, 3)]
    texts = [color(page, t) for t in ("--ink", "--ink-2", "--ink-3")]

    # columns, two series side by side: a mark a week, bars from zero in proportion, s1 then s2 left to right
    weeks = marks(page, "chart-weeks")
    assert [m["id"] for m in weeks] == ["Oct 13", "Oct 20", "Oct 27", "Nov 3", "Nov 10", "Nov 17"]
    first = weeks[0]["shapes"]
    assert [s["fill"] for s in first] == series[:2]
    assert first[0]["box"]["x"] < first[1]["box"]["x"]
    assert abs(first[0]["box"]["h"] / first[1]["box"]["h"] - 412 / 96) < 0.05
    bottoms = {round(s["box"]["y"] + s["box"]["h"], 1) for m in weeks for s in m["shapes"]}
    assert len(bottoms) == 1, f"columns don't share a baseline: {bottoms}"
    assert all(s["box"]["w"] <= 34 for m in weeks for s in m["shapes"])
    gap = first[1]["box"]["x"] - (first[0]["box"]["x"] + first[0]["box"]["w"])
    assert abs(gap - 2) < 0.01, f"neighbours {gap:.2f} px apart"
    assert weeks[0]["label"] == "412 postings added, 96 postings read by the model. Oct 13."

    # three series: s1, s2, s3 in order; one series alone: ink at 80%; today hollow with a dashed outline
    assert [s["fill"] for s in marks(page, "chart-pages")[0]["shapes"]] == series
    spend = marks(page, "chart-spend")
    assert len(spend) == 14
    assert page.eval_on_selector("[data-k=chart-spend] .mark path.s0", "e => getComputedStyle(e).fillOpacity") == "0.8"
    today = spend[-1]["shapes"][0]
    assert today["cls"] == "hollow" and today["dash"] not in ("none", ""), today
    assert spend[-1]["label"] == "$1.85. So far: today isn't over. Nov 24."
    ticks = page.eval_on_selector_all("[data-k=chart-spend] text.tk", "ts => ts.map(t => t.textContent)")
    assert ticks[0] == "$0" and all(t.startswith("$") for t in ticks), ticks

    # horizontal bars: the value printed at the end of each, hollow for not read yet
    unread = marks(page, "chart-unread")
    for m in unread:
        shape = m["shapes"][0]
        value = next(t for t in m["texts"] if t["cls"] == "v")
        assert value["x"] >= shape["box"]["x"] + shape["box"]["w"], m["id"]
        assert shape["cls"] == "hollow"
    assert [next(t["s"] for t in m["texts"] if t["cls"] == "v") for m in unread] == ["4", "212", "37", "18", "9"]

    # stacked bars: parts in order, 2 px apart, the total at the end
    kinds = marks(page, "chart-kinds")
    parts = kinds[0]["shapes"]
    assert [s["fill"] for s in parts] == series
    for a, b in zip(parts, parts[1:]):
        assert abs(b["box"]["x"] - (a["box"]["x"] + a["box"]["w"]) - 2) < 0.6
    assert next(t["s"] for t in kinds[0]["texts"] if t["cls"] == "v") == "97"
    assert kinds[0]["label"] == "97 postings. 14 apply, 22 consider, 61 skip. Software Engineer."

    # dots on a log axis: gridlines a power of ten apart, 811 nine tenths of a decade past 100
    funnel = marks(page, "chart-funnel")
    assert len(funnel) == 6
    grid = page.eval_on_selector_all("[data-k=chart-funnel] svg > line.grid", "ls => ls.map(l => +l.getAttribute('x1'))")
    steps = [b - a for a, b in zip(grid, grid[1:])]
    assert max(steps) - min(steps) < 0.01, f"the log axis's decades differ: {steps}"
    dot = next(s for s in funnel[2]["shapes"] if s["cls"] == "pt")
    cx = dot["box"]["x"] + dot["box"]["w"] / 2
    assert abs((cx - grid[2]) / steps[0] - (2.909 - 2)) < 0.01
    assert funnel[2]["label"] == "811 postings. 12.7% of the step above. Read by the model."

    # a line: a point a week, joined in order
    days = marks(page, "chart-days")
    assert len(days) == 6
    points = page.eval_on_selector("[data-k=chart-days] polyline", "p => p.getAttribute('points').split(' ').length")
    assert points == 6

    # text is ink, never a series color; no frame around a plot
    fills = page.eval_on_selector_all("[data-k=charts] .chart text", "ts => [...new Set(ts.map(t => getComputedStyle(t).fill))]")
    assert set(fills) <= set(texts), f"chart text in {set(fills) - set(texts)}"
    assert page.eval_on_selector_all("[data-k=charts] .chart-box", "bs => bs.map(b => getComputedStyle(b).borderTopWidth)") \
        == ["0px"] * 14

    # Tonight's small charts: 52 to 62 px tall, their first and last day their only axis text
    minis = page.eval_on_selector_all("[data-k=chart-minis] svg", """ss => ss.map(s => ({ h: s.getBoundingClientRect().height,
        t: [...s.querySelectorAll('text')].map(t => t.textContent) }))""")
    assert [m["t"] for m in minis] == [["Nov 18", "Nov 24"], ["Nov 18", "Nov 24"]]
    assert all(52 <= m["h"] <= 62 for m in minis), minis


def test_every_mark_is_a_sentence_in_the_tab_order_and_the_legend_is_in_drawing_order(harness):
    page = kit(make(harness))
    every = page.eval_on_selector_all("[data-k=charts] .mark", "ms => ms.map(m => [m.getAttribute('tabindex'),"
                                      " m.getAttribute('role'), m.getAttribute('aria-label')])")
    assert len(every) > 80
    bad = [m for m in every if m[0] != "0" or m[1] != "img" or not SENTENCE.match(m[2] or "")]
    assert not bad, f"marks that aren't a sentence in the Tab order: {bad[:5]}"

    # Tab walks the marks in order, each showing the tooltip
    page.locator("[data-k=chart-pages] [role=tab][data-tab=chart]").focus()
    page.keyboard.press("Tab")
    for week in ("Oct 13", "Oct 20", "Oct 27"):
        assert page.evaluate("document.activeElement.dataset.mark") == week
        wait_tip(page, "9 pages tailored" if week == "Oct 13" else "", week)
        page.keyboard.press("Tab")
    page.keyboard.press("Escape")
    assert tip(page) is None

    # the legend, above the plot, in the order the marks are drawn
    for panel, names in (("chart-weeks", ["Added", "Read by the model"]), ("chart-pages", ["Tailored", "Sent", "Answered"]),
                         ("chart-kinds", ["Apply", "Consider", "Skip"])):
        legend = page.eval_on_selector_all(f"[data-k={panel}] .legend li", "ls => ls.map(l => [l.textContent, "
                                           "getComputedStyle(l.querySelector('.key')).backgroundColor, getComputedStyle(l).color])")
        assert [l[0] for l in legend] == names
        drawn = [s["fill"] for s in marks(page, panel)[0]["shapes"]]
        assert [l[1] for l in legend] == drawn, f"{panel}: the legend's order isn't the marks'"
        assert all(l[2] == color(page, "--ink-2") for l in legend)
        above = page.eval_on_selector(f"[data-k={panel}] .legend", "l => l.getBoundingClientRect().bottom")
        assert above <= page.eval_on_selector(f"[data-k={panel}] svg", "s => s.getBoundingClientRect().top")
    for panel in ("chart-spend", "chart-unread", "chart-funnel", "chart-days", "chart-minis"):
        assert page.locator(f"[data-k={panel}] .legend").count() == 0, f"{panel} has one series and a legend"


def test_the_tooltip_on_hover_focus_and_tap(harness):
    h = make(harness)
    page = kit(h)
    bar = page.locator("[data-k=chart-unread] .mark[data-mark=Research]")
    bar.scroll_into_view_if_needed()
    bar.hover()
    assert wait_tip(page, "37 postings") == "37 postings | Not read yet. Research"
    place = page.eval_on_selector(".chart-tip.on", "t => t.getBoundingClientRect().bottom")
    assert place <= bar.evaluate("m => m.querySelector('.hit').getBoundingClientRect().top")
    page.mouse.move(2, 2)
    page.wait_for_function("!document.querySelector('.chart-tip')")

    page.locator("[data-k=chart-funnel] .mark[data-mark=Found]").focus()
    assert wait_tip(page, "27,120 postings").endswith("Found")
    page.locator("[data-k=refresh]").focus()
    page.wait_for_function("!document.querySelector('.chart-tip')")

    cdp = h.context.new_cdp_session(page)
    cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 1})
    dot = page.locator("[data-k=chart-days] .mark[data-mark='Nov 3']")
    dot.scroll_into_view_if_needed()
    box = dot.locator(".hit").bounding_box()
    point = {"x": box["x"] + box["width"] / 2, "y": box["y"] + box["height"] / 2}
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [point]})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    assert wait_tip(page, "3 days") == "3 days | Nov 3"
    # a tap elsewhere hides it
    head = page.locator("[data-k=chart-days] h3").bounding_box()
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": head["x"] + 4, "y": head["y"] + 4}]})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    page.wait_for_function("!document.querySelector('.chart-tip')")


# ------------------------------------------------------------- 358 px, and the width


CLIPS = """box => [...document.querySelectorAll(box + ' svg')].map(svg => {
    const r = svg.getBoundingClientRect();
    const ts = [...svg.querySelectorAll('text')].map(t => { const b = t.getBoundingClientRect();
        return { s: t.textContent, l: b.left - r.left, r: b.right - r.left, t: b.top, b: b.bottom }; });
    const out = ts.filter(t => t.l < -0.5 || t.r > r.width + 0.5).map(t => t.s);
    const touch = [];
    ts.forEach((a, i) => ts.slice(i + 1).forEach(b => {
        if (Math.min(a.r, b.r) - Math.max(a.l, b.l) > 0.5 && Math.min(a.b, b.b) - Math.max(a.t, b.t) > 0.5) touch.push(a.s + ' / ' + b.s);
    }));
    return { title: svg.getAttribute('aria-label'), width: r.width, out, touch };
})"""


@pytest.mark.parametrize("width", [1440, 390])
def test_a_chart_358_px_wide_clips_no_label_and_is_drawn_again_when_its_width_changes(harness, width):
    page = kit(make(harness, width))
    box = "[data-k=charts-358]"
    page.locator(box).scroll_into_view_if_needed()
    drawn = page.evaluate(CLIPS, box)
    assert len(drawn) == 5
    if width == 1440:
        assert {d["width"] for d in drawn} == {358}
    for d in drawn:
        assert not d["out"], f"{d['title']} at {d['width']:.0f} px clips {d['out']}"
        assert not d["touch"], f"{d['title']} at {d['width']:.0f} px: labels touch: {d['touch']}"
    # a long row label is cut with an ellipsis, whole in its sentence and its tooltip
    label = page.locator(f"{box} .mark[data-mark^='Senior Machine'] text.l")
    assert label.text_content().endswith("…")
    mark = page.locator(f"{box} .mark[data-mark^='Senior Machine']")
    assert "Senior Machine Learning Infrastructure Engineer" in mark.get_attribute("aria-label")
    mark.focus()
    assert wait_tip(page, "1,240 postings").endswith("Senior Machine Learning Infrastructure Engineer")
    # the page never scrolls sideways
    assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0
    # narrower: drawn again at the new width, still clipping nothing
    page.eval_on_selector(box, "b => { b.style.width = '300px'; }")
    page.wait_for_function("b => [...document.querySelectorAll(b + ' svg')].every(s => s.getAttribute('width') === '300')",
                           arg=box, timeout=2000)
    for d in page.evaluate(CLIPS, box):
        assert not d["out"] and not d["touch"], d


# ------------------------------------------------------------- a refresh


WATCH = """sel => { const c = document.querySelector(sel); window.__mut = 0; c.querySelector('svg').__kept = 1;
    window.__obs?.disconnect(); window.__obs = new MutationObserver(rs => { window.__mut += rs.length; });
    window.__obs.observe(c, { subtree: true, childList: true, attributes: true, characterData: true }); }"""


def test_a_refresh_with_the_same_numbers_redraws_nothing_and_keeps_the_tooltip_open(harness):
    page = kit(make(harness))
    chart = "[data-k=chart-weeks] .chart"
    page.locator(chart).scroll_into_view_if_needed()
    page.locator(f"{chart} .mark[data-mark='Nov 3']").click()
    assert wait_tip(page, "501 postings added")
    page.evaluate(WATCH, chart)
    for n in (1, 2, 3):
        page.evaluate("document.querySelector('[data-k=refresh]').click()")       # the poll moves no focus
        page.wait_for_function("n => document.querySelector('[data-k=refreshes]').textContent === `Refreshed ${n} ${n === 1 ? 'time' : 'times'}.`",
                               arg=n)
    page.wait_for_timeout(150)
    assert page.evaluate("window.__mut") == 0, "a refresh with the same numbers changed the chart"
    assert page.eval_on_selector(f"{chart} svg", "s => s.__kept") == 1
    assert tip(page).startswith("501 postings added")
    # new numbers draw it again
    page.evaluate("document.querySelector('[data-k=renumber]').click()")
    page.wait_for_function("document.querySelector('[data-k=chart-weeks] .mark[data-mark=\"Nov 17\"]').getAttribute('aria-label').startsWith('476')")
    assert page.evaluate("window.__mut") > 0


# ------------------------------------------------------------- motion check 20


@pytest.mark.parametrize(("width", "theme", "reduced"), CONFIGS, ids=["1440-light", "390-dark", "1024-light-reduced"])
@load_retry.read                                                                  # the fades are wall-clock readings (issue 695)
def test_motion_check_20(harness, width, theme, reduced):
    page = kit(make(harness, width, theme, reduced=reduced))
    motion.install(page)
    panel = "[data-k=chart-spend] .chart-panel"
    below = "[data-k=chart-kinds] .chart-panel"
    page.locator(panel).scroll_into_view_if_needed()
    track = {"panel": panel, "below": below, "bd": f"{panel} .chart-bd", "table": f"{panel} .chart-table"}
    tall = page.eval_on_selector(f"{panel} .chart-bd", "b => b.getBoundingClientRect().height")

    # chart to table: the table fades in inside the chart's box; nothing moves; focus stays on the switch
    frames = motion.record(page, lambda: page.click(f"{panel} [role=tab][data-tab=table]"), 400, track)
    motion.still(frames, "panel")
    motion.still(frames, "below")
    fades = [f["tr"]["table"]["op"] for f in frames if f["tr"].get("table")]
    load_retry.holds(fades and min(fades) < 0.9 and fades[-1] == 1, f"the table's opacity went {fades[:3]} to {fades[-1:]}")
    assert abs(frames[-1]["tr"]["bd"]["h"] - tall) < 0.5
    rows = page.eval_on_selector(f"{panel} .chart-table", "t => [t.scrollHeight, t.clientHeight]")
    assert rows[0] > rows[1], "the table is shorter than the chart: nothing tests its scroll"
    assert page.locator(f"{panel} .chart-table tbody tr").count() == 14
    assert "Table" in motion.no_lost_focus(page, "BUTTON")

    # and back
    track = {"panel": panel, "below": below, "chart": f"{panel} .chart-bd > .chart-fade"}
    frames = motion.record(page, lambda: page.click(f"{panel} [role=tab][data-tab=chart]"), 400, track)
    fades = [f["tr"]["chart"]["op"] for f in frames if f["tr"].get("chart")]
    load_retry.holds(fades and min(fades) < 0.9 and fades[-1] == 1, f"the chart's opacity went {fades[:3]} to {fades[-1:]}")
    motion.still(frames, "panel")
    motion.still(frames, "below")
    assert "Chart" in motion.no_lost_focus(page, "BUTTON")

    # the tooltip shows on keyboard focus
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement.dataset.mark") == "Nov 11"
    assert wait_tip(page, "$3.12").endswith("Nov 11")

    # a refresh leaves the same chart node
    page.evaluate(WATCH, f"{panel} .chart")
    page.evaluate("document.querySelector('[data-k=refresh]').click()")
    page.wait_for_timeout(120)
    assert page.evaluate("window.__mut") == 0
    assert page.eval_on_selector(f"{panel} svg", "s => s.__kept") == 1
    assert tip(page).startswith("$3.12")
