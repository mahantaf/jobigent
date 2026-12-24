"""
The chart kit in a browser (docs/architecture.md §6, Proof, the new interface: Charts; docs/console/charts.md), on the kit
page, #/kit, on the harness's fixtures (tests/ui/harness.py) in Chromium: only what a browser shows. The tooltip inside
its chart's box, on a top row, on a column as tall as the plot and on one of Tonight's small charts, covering neither
the legend nor the title; and a hovered mark's tooltip giving way to the focused one's as a real mouse leaves it (issue
1463). The rest of issue 1463's is in jsdom, ui/test/charts.test.ts. Marked slow: they need the build and a browser.
"""

import pytest

from tests.ui.harness import browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

SHOWN = "document.querySelector('.chart-tip.on')?.dataset.tip === {!r}"
PLACE = """() => { const t = document.querySelector('.chart-tip.on'), b = t.parentElement;
    const r = e => { const { left, right, top, bottom } = e.getBoundingClientRect(); return { left, right, top, bottom }; };
    return { tip: r(t), box: r(b) }; }"""


def kit(harness, width: int = 1440):
    page = harness(width=width).open("#/kit?charts", query="?sample")
    page.wait_for_function("document.getElementById('view').dataset.phase === 'showing'")
    page.evaluate("document.fonts.ready")
    page.wait_for_function("document.querySelectorAll('[data-k=charts] .chart svg').length === 14")
    return page


@pytest.mark.parametrize("width", [1440, 390])
def test_the_tooltip_stays_inside_its_charts_box(harness, width):
    page = kit(harness, width)
    for chart, mark in (("chart-unread", "Added by you"), ("chart-kinds", "Software Engineer"), ("chart-weeks", "Oct 13"),
                        ("chart-funnel", "Found"), ("chart-minis", "Nov 24"), ("chart-unread", "Senior")):
        page.locator(f"[data-k={chart}] .mark[data-mark='{mark}']").first.focus()
        page.wait_for_function(SHOWN.format(mark))
        at = page.evaluate(PLACE)
        tip, box = at["tip"], at["box"]
        assert tip["top"] >= box["top"] - 1 and tip["bottom"] <= box["bottom"] + 1, (chart, mark, at)
        assert tip["left"] >= box["left"] - 1 and tip["right"] <= box["right"] + 1, (chart, mark, at)


def test_leaving_a_hovered_mark_brings_back_the_focused_marks_tooltip(harness):
    page = kit(harness)
    marks = page.locator("[data-k=chart-unread] .mark")
    marks.nth(1).click()
    page.wait_for_function(SHOWN.format("Other"))
    marks.nth(3).hover()
    page.wait_for_function(SHOWN.format("Testing and QA"))
    page.mouse.move(2, 2)
    page.wait_for_function(SHOWN.format("Other"))
