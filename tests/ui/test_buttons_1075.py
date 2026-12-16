"""
Issue 1075: buttons colored by what they do, and Insights' tables that never scroll inside (docs/architecture.md §6,
Proof, the new interface: The kit and Insights; docs/console/kit.md, Colored by what it does; docs/console/insights.md,
Its tables; docs/decisions/issue-1075.md).

Item 27: the colors' every text and edge pair, computed from ui/src/tokens.css in both themes (the default run, one
file read); then, in a browser on the kit page, each kind in its color (safe for the outlined default, the stop color
for danger, the accent for filled and tonal) and the paid color at every rank, the Ask's own button paid unless the run
is free, and a dimmed or waiting paid button drawn as every dimmed or waiting one; axe on the kit page, which draws
them all, is the kit's scan in tests/ui/test_scans.py (issue 1227).

Item 30: on both of Insights' tabs, every chart switched to its table, at 1440, 1024 and 390 px, no table scrolls
inside, up and down or sideways, the breakdown's table under each of its four switches too; the grid's piles are drawn
in the paid color; and each page's scan with every table open is in
tests/ui/test_scans.py (issue 1227). The browser tests are marked slow: they need
the build and a browser.
"""

import pytest

from tests.ui.harness import browsers, harness  # noqa: F401 (fixtures)
from tests.ui.test_contrast_462 import EDGE, TEXT, ratio, themes

TEXT_PAIRS = [
    ("safe", "safe-soft", "an outlined button, the safe one"),
    ("stop", "stop-soft", "a danger button"),
    ("paid", "paid-soft", "a paid button at the tonal or outlined rank, a pile in Insights' grid"),
    ("paid", "raised", "a quiet paid button on a panel"),
    ("paid", "ground", "a quiet paid button on the page"),
    ("paid-fill-ink", "paid-fill", "the Ask's own button, a filled paid one"),
]
EDGE_PAIRS = [
    ("safe-line", "raised", "an outlined button's edge on a panel"),
    ("safe-line", "ground", "an outlined button's edge on the page"),
    ("paid-line", "raised", "a paid button's edge on a panel"),
    ("paid-line", "ground", "a paid button's edge on the page"),
    ("stop", "raised", "a danger button's edge on a panel"),
    ("stop", "ground", "a danger button's edge on the page"),
]


def test_every_button_color_meets_section_9_in_both_themes():
    found = []
    for theme, tokens in themes().items():
        for pairs, least, kind in ((TEXT_PAIRS, TEXT, "text"), (EDGE_PAIRS, EDGE, "edge")):
            for fg, bg, what in pairs:
                measured = ratio(tokens[fg], tokens[bg])
                if measured < least:
                    found.append(f"{kind} --{fg} on --{bg} in {theme}: {measured:.2f} to 1, under {least} ({what})")
    assert not found, "\n".join(found)


def test_the_four_meanings_are_four_colors_in_both_themes():
    for theme, tokens in themes().items():
        faces = {"primary": tokens["accent"], "safe": tokens["safe-soft"], "destructive": tokens["stop-soft"],
                 "paid": tokens["paid-soft"], "paid, filled": tokens["paid-fill"]}
        assert len({c.lower() for c in faces.values()}) == len(faces), (theme, faces)


# ------------------------------------------------------------- in a browser


def rgb(color: str) -> str:
    return "rgb({}, {}, {})".format(*(int(color[i:i + 2], 16) for i in (1, 3, 5)))


def kit(harness, width: int, theme: str):
    h = harness("chromium", width=width, theme=theme)
    page = h.open("#/kit", query="?sample")
    page.wait_for_function("document.querySelector('#view h1')?.textContent === 'Kit' && "
                           "document.getElementById('view').dataset.phase === 'showing'")
    return h, page


def face(page, selector: str) -> tuple[str, str, str]:
    """Its fill, its words' color and its edge, once its transitions have ended (a press or a state eases in 120 ms)."""
    page.wait_for_function("s => document.querySelector(s).getAnimations()"
                           ".every(a => a.playState !== 'running' || a.effect.getTiming().iterations === Infinity)",
                           arg=selector, timeout=3_000)
    return tuple(page.eval_on_selector(selector, "e => { const s = getComputedStyle(e);"
                                                 " return [s.backgroundColor, s.color, s.borderTopColor]; }"))


@pytest.mark.slow
@pytest.mark.parametrize("theme", ("light", "dark"))
def test_each_kind_is_drawn_in_the_color_of_what_it_does(harness, theme):
    t = themes()[theme]
    h, page = kit(harness, 1440, theme)
    md = "[data-k=buttons-md]"
    assert face(page, f"{md} .btn.outlined") == (rgb(t["safe-soft"]), rgb(t["safe"]), rgb(t["safe-line"]))
    assert face(page, f"{md} .btn.danger") == (rgb(t["stop-soft"]), rgb(t["stop"]), rgb(t["stop"]))
    assert face(page, f"{md} .btn.filled")[:2] == (rgb(t["accent"]), rgb(t["accent-ink"]))
    assert face(page, f"{md} .btn.tonal")[:2] == (rgb(t["accent-soft"]), rgb(t["accent-strong"]))
    paid = "[data-k=buttons-paid]"
    assert face(page, f"{paid} .btn.filled.paid") == (rgb(t["paid-fill"]), rgb(t["paid-fill-ink"]), rgb(t["paid-line"]))
    for rank in ("tonal", "outlined"):
        assert face(page, f"{paid} .btn.{rank}.paid:not(:disabled)") == (rgb(t["paid-soft"]), rgb(t["paid"]),
                                                                          rgb(t["paid-line"])), rank
    assert face(page, f"{paid} .btn.quiet.paid")[1] == rgb(t["paid"])
    assert face(page, f"{paid} .btn.paid:disabled") == face(page, "[data-k=buttons-disabled] .btn.outlined")
    page.click("[data-k=ask-tailor]")                                     # the Ask's own button spends: paid
    go = "[data-k=asked-tailor] [data-go]"
    page.wait_for_function(f"!document.querySelector('{go}').hasAttribute('aria-busy')")
    assert page.eval_on_selector(go, "e => e.hasAttribute('data-paid')")
    assert face(page, go)[:2] == (rgb(t["paid-fill"]), rgb(t["paid-fill-ink"]))
    page.keyboard.press("Escape")
    assert page.eval_on_selector("[data-k=ask-free]", "e => !e.hasAttribute('data-paid')")    # a free run isn't paid
    page.click("[data-k=ask-free]")
    assert page.eval_on_selector("[data-k=asked-free] [data-go]", "e => !e.hasAttribute('data-paid')")
    page.keyboard.press("Escape")
    _, phone = kit(harness, 390, theme)
    assert face(phone, "[data-k=buttons-paid] .btn.quiet.paid")[2] == rgb(t["paid-line"])   # it takes its border


@pytest.mark.slow
def test_a_waiting_paid_button_waits_as_every_button(harness):
    h, page = kit(harness, 1440, "light")
    t = themes()["light"]
    page.evaluate("""() => { const b = document.querySelector('[data-k=buttons-paid] .btn.filled.paid');
                             b.setAttribute('aria-busy', 'true'); }""")
    bg, color, _ = face(page, "[data-k=buttons-paid] .btn.filled.paid")
    assert (bg, color) == (rgb(t["sunken"]), rgb(t["ink-2"]))


READY = "#view [data-page]"
INSIDE = """() => [...document.querySelectorAll('[data-chart-panel]')].map(p => {
  const t = p.querySelector('.chart-table'), s = p.querySelector('.tblscroll');
  return { title: p.dataset.chartPanel, table: !!t,
           down: t ? t.scrollHeight - t.clientHeight : 0, sideways: s ? s.scrollWidth - s.clientWidth : 0 };
})"""


def every_table(page, *, only_first: bool = False) -> None:
    tabs = page.get_by_role("tab", name="Table").all()
    for tab in tabs[:1] if only_first else tabs:
        tab.click()
    page.wait_for_function("n => [...document.querySelectorAll('[data-chart-panel]')].slice(0, n)"
                           ".every(p => p.querySelector('.chart-table table, .chart-table .tbl-empty'))",
                           arg=1 if only_first else len(tabs))
    page.wait_for_function("[...document.querySelectorAll('.chart-fade')]"
                           ".every(e => e.getAnimations().every(a => a.playState !== 'running'))")


def scrolled(page) -> list[dict]:
    seen = page.evaluate(INSIDE)
    assert seen and all(p["table"] for p in seen), seen
    return [p for p in seen if p["down"] > 0 or p["sideways"] > 0]


@pytest.mark.slow
def test_no_insights_table_scrolls_inside_at_any_width(harness):
    for address in ("#/insights/funnel", "#/insights/kinds"):
        for width in (1440, 390):
            h = harness(width=width)
            page = h.open(address, wait=READY)
            every_table(page)
            assert scrolled(page) == [], (address, width)
            assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0
            if width == 1440:                                 # 1024 px: the funnel's charts two abreast, the narrowest
                page.set_viewport_size({"width": 1024, "height": 768})
                page.wait_for_timeout(100)
                assert scrolled(page) == [], (address, 1024)
            if address.endswith("funnel"):                    # the breakdown under each of its switches
                for split in ("By verdict", "By version", "By source", "By site"):
                    page.get_by_role("tab", name=split).click()
                    page.wait_for_timeout(100)
                    assert scrolled(page) == [], (address, width, split)


@pytest.mark.slow
def test_the_grids_piles_are_drawn_in_the_paid_color(harness):
    t = themes()["light"]
    h = harness(width=1440, theme="light")
    page = h.open("#/insights/kinds", wait=READY)
    page.locator("[data-chart-panel]").first.get_by_role("tab", name="Table").click()
    pile = page.locator(".in-pile").first
    pile.wait_for()
    colors = pile.evaluate("e => { const s = getComputedStyle(e); return [s.backgroundColor, s.color]; }")
    assert colors == [rgb(t["paid-soft"]), rgb(t["paid"])]
