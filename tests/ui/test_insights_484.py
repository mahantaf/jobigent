"""
Issue 484: Insights in the new console, chart first, in a browser (docs/architecture.md §6, Proof, the new interface:
Insights; docs/console/insights.md), on the harness's fixtures (tests/ui/harness.py) in Chromium, one browser a module.
Funnel's every chart from the fixtures in one page load, each chart's table holding its chart's numbers (read from
both), the five rates, and the breakdown's switch; By kind of role's four charts and the grid behind them, the same
numbers; a pile's question with its price before anything is sent, from a bar and from the grid, Not now sending
nothing and Triage sending the listed ids with no quote; an empty pile and a free one; the source switch; the 30 s
staleness on focus; a refresh keeping scroll, focus, an open fold and a pinned tooltip; the empty and failed states;
the page's scans in tests/ui/test_scans.py (issue 1227). Marked slow: they need the build and a browser.
"""

import json
import re

import pytest

from tests.ui.harness import SAMPLE, browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

READY = "#view [data-page]"
FUNNEL = json.loads((SAMPLE / "funnel.json").read_text(encoding="utf-8"))
KINDS = json.loads((SAMPLE / "stats.kinds.json").read_text(encoding="utf-8"))
FORECAST = json.loads((SAMPLE / "triage-all.json").read_text(encoding="utf-8"))
BROKE = "Something broke while loading this. Try again; it is noted."
NUMBER = re.compile(r"\$?\d[\d,]*(?:\.\d+)?")


def opened(harness, address="#/insights/funnel", fixtures: dict | None = None, *, width=1440, theme="light", clock=False):
    h = harness(width=width, theme=theme, clock=clock)
    for route, variant in (fixtures or {}).items():
        h.answer("GET", route, fixture=variant)
    page = h.open(address, wait=READY)
    return h, page


def sideways(page) -> int:
    try:
        page.wait_for_function("document.documentElement.scrollWidth - window.innerWidth <= 0", timeout=2_000)
    except Exception:
        pass
    return page.evaluate("document.documentElement.scrollWidth - window.innerWidth")


def panel(page, title: str):
    return page.locator(f"[data-chart-panel='{title}']")


def sentences(p) -> list[str]:
    return p.locator(".mark").evaluate_all("ms => ms.map(m => m.getAttribute('aria-label'))")


def table_rows(p) -> list[list[str]]:
    p.get_by_role("tab", name="Table").click()
    p.locator("table").wait_for()
    rows = p.locator("tbody tr").evaluate_all("rs => rs.map(r => [...r.cells].map(c => c.innerText.trim()))")
    p.get_by_role("tab", name="Chart").click()
    p.locator(".chart").wait_for()
    return rows


def until(page, done, timeout_ms: int = 3_000) -> None:
    """Waits, letting the page run, until `done()` holds; fails when it never does."""
    for _ in range(timeout_ms // 50):
        if done():
            return
        page.wait_for_timeout(50)
    assert done()


def numbers(text: str) -> list[str]:
    return NUMBER.findall(text)


def same_numbers(p) -> None:
    """Each mark's numbers, its head and its notes, are its table row's, row for row, and the row is named as the mark."""
    said = sentences(p)
    rows = table_rows(p)
    assert len(said) == len(rows) and said, (said, rows)
    for sentence, row in zip(said, rows):
        name = row[0].split(" (")[0]
        assert sentence.rstrip(".").endswith(name), (sentence, row)
        assert numbers(sentence.removesuffix(name + ".")) == numbers(" ".join(row[1:])), (sentence, row)


FUNNEL_CHARTS = ["From found to answered", "Postings each week", "Pages each week", "Days from found to sent",
                 "Where sent applications stand", "How pages went out"]


def test_funnel_draws_every_chart_and_each_table_holds_its_charts_numbers(harness):
    h, page = opened(harness)
    assert page.inner_text("#view h1") == "Insights"
    tabs = page.get_by_role("tablist", name="Insights")
    assert tabs.get_by_role("tab", selected=True).inner_text() == "Funnel"
    for title in FUNNEL_CHARTS + ["Tailored, sent and answered"]:
        p = panel(page, title)
        assert p.locator(".unit-line").inner_text(), title
        assert p.get_by_role("tablist", name=f"Show {title} as").is_visible()
    funnel = panel(page, "From found to answered")
    assert "log scale" in funnel.locator(".unit-line").inner_text()
    assert sentences(funnel)[1] == "1,873 postings. 71.7% of the step above. Triaged."
    for title in FUNNEL_CHARTS:
        same_numbers(panel(page, title))
    weeks = panel(page, "Postings each week")
    assert weeks.locator(".mark").count() == 6                          # Oct 19 to Nov 23, the quiet week of Oct 26 as zeros
    assert panel(page, "Postings each week").locator(".legend").inner_text().split("\n") == ["Found", "Triaged"]
    assert panel(page, "Days from found to sent").locator(".mark").count() == 4
    assert panel(page, "How pages went out").locator(".unit-line").inner_text() == (
        "Pages. Dropped because: the role, on a closer read 1; the posting closed 1.")
    rates = page.locator("[data-rate]").evaluate_all("rs => rs.map(r => r.innerText.split('\\n'))")
    assert rates == [["25%", "Consider pages sent", "2 of 8 consider pages tailored."],
                     ["50%", "Pages changed before sending", "3 of 6 sent pages where you said how it went out."],
                     ["33%", "Changed because of a review fix", "2 of 6. 3 sent pages don't say how they went out yet."],
                     ["3 of 9", "Good answers", "Sent applications that got a screen, an onsite or an offer."],
                     ["1 of 9", "Turned down", "Sent applications the company said no to."]]
    # the breakdown: its switch beside Chart and Table, the chart's numbers in its wider table
    split = panel(page, "Tailored, sent and answered")
    assert split.locator(".mark").count() == len(FUNNEL["splits"]["verdict"])
    said = sentences(split)
    rows = table_rows(split)
    assert [r[0] for r in rows] == ["Not triaged", "Skip", "Apply", "Consider", "Blocked"]
    for sentence, row in zip(said, rows):                               # tailored, sent and good answers, in the table too
        assert numbers(sentence) == numbers(" ".join(row[3:6])), (sentence, row)
    assert rows[2][-1] == "3 days"
    split.get_by_role("tab", name="By site").click()
    page.wait_for_function("document.querySelectorAll(\"[data-chart-panel='Tailored, sent and answered'] .mark\").length === 4")
    assert "the site that holds the form" in split.locator(".unit-line").inner_text()
    assert sentences(split)[0].endswith("Greenhouse.")
    assert h.asked("GET", "/api/funnel") == 1 and h.asked("GET", "/api/stats/kinds") == 0


def grid(page) -> dict[str, list[str]]:
    p = panel(page, "Read by the model, by kind")
    p.get_by_role("tab", name="Table").click()
    p.locator("table").wait_for()
    heads = p.locator("thead th").all_inner_texts()
    rows = p.locator("tbody tr").evaluate_all("rs => rs.map(r => [...r.cells].map(c => c.innerText.trim().split('\\n')[0]))")
    p.get_by_role("tab", name="Chart").click()
    return {"heads": heads, **{r[0]: r for r in rows}}


def test_kinds_draws_four_charts_and_the_grid_behind_them_holds_their_numbers(harness):
    h, page = opened(harness, "#/insights/kinds")
    assert page.get_by_role("tablist", name="Insights").get_by_role("tab", selected=True).inner_text() == "By kind of role"
    read, unread = panel(page, "Read by the model, by kind"), panel(page, "Not read yet, by kind")
    rules, sent = panel(page, "Stopped by rules, by kind"), panel(page, "Tailored and sent, by kind")
    assert read.locator(".legend").inner_text().split("\n") == ["Apply", "Consider", "Skip"]
    assert unread.locator(".mark[role=button]").count() == unread.locator(".mark").count() > 0
    assert unread.locator(".mark .hollow").count() == unread.locator(".mark").count()
    assert unread.locator(".mark").first.get_attribute("aria-label") == (
        "15 postings not read yet. Research. Send this pile to the model.")
    g = grid(page)
    assert g["heads"] == ["Kind", "Not read yet: Other", "Not read yet: Research", "Not read yet: Testing and QA",
                          "Not read yet: Senior", "Not read yet: in all", "Model: Apply", "Model: Consider", "Model: Skip",
                          "Rules: Skipped", "Rules: Blocked", "Tailored", "Sent"]
    assert list(g)[-1] == "All kinds" and len(g) == 1 + len(KINDS["kinds"]) + 1
    n = lambda s: int(s.replace(",", ""))                                # noqa: E731
    for s in sentences(read):                                            # "30 postings. 7 apply, 4 consider, 19 skip. Backend."
        kind = s.rstrip(".").rsplit(". ", 1)[-1]
        assert [n(x) for x in numbers(s)] == [sum(n(c) for c in g[kind][6:9]), *(n(c) for c in g[kind][6:9])], s
    for s in sentences(unread):
        kind = s.split(". ")[1]
        assert n(numbers(s)[0]) == n(g[kind][5]) == sum(n(c) for c in g[kind][1:5]), s
    for s in sentences(rules):
        kind = s.rstrip(".").rsplit(". ", 1)[-1]
        assert n(numbers(s)[0]) == n(g[kind][9]) + n(g[kind][10]), s
    for s in sentences(sent):                                            # "9 pages tailored, 3 pages sent. AI and LLM."
        kind = s.rstrip(".").rsplit(". ", 1)[-1]
        assert [n(x) for x in numbers(s)] == [n(g[kind][11]), n(g[kind][12])], s
    assert sent.locator(".mark").count() == sum(1 for k in KINDS["kinds"] if k["tailored"])
    # the Skipped cell opens to its rules
    rules.get_by_role("tab", name="Table").click()
    general = rules.locator("tbody tr", has_text="Software, unqualified")
    general.locator("summary").click()
    assert "outside your field 60: security 60" in general.inner_text()
    assert page.inner_text("[data-unsure]") == "12 unsure postings are waiting; the oldest has waited 2 days."   # issue 1716
    assert page.inner_text("[data-order]").startswith("The model reads in this order: the postings you added first")


def ask_dialog(page):
    dialog = page.get_by_role("dialog")
    dialog.wait_for()
    page.wait_for_selector("dialog.dialog [data-figure]")
    return dialog


def test_a_bar_asks_with_the_price_before_it_sends_its_pile_and_triage_sends_the_ids(harness):
    h, page = opened(harness, "#/insights/kinds")
    bar = panel(page, "Not read yet, by kind").locator(".mark[data-mark=Backend]")
    bar.click()
    dialog = ask_dialog(page)
    assert ("GET", "/api/triage-all?kind=backend") in h.requests
    assert dialog.locator("h2").inner_text() == "Triage 128 postings?"
    lines = dialog.locator(".dlg-line").all_inner_texts()
    assert lines == ["128 postings not read yet in this pile (Backend, every group), none with a triage in line.",
                     "The free rules stop 17 of them: no model reads them.", "Read in this order: Other 88, Senior 40."]
    assert dialog.locator("[data-figure]").inner_text() == "$1.89 to $3.00"     # 111 at GET /api/estimates' range
    assert dialog.locator("[data-line]").inner_text() == (
        "111 go to the model, at $0.02 to $0.03 each: the middle half of your last 30 triages.")
    dialog.get_by_role("button", name="Not now").click()
    page.wait_for_selector("dialog.dialog", state="detached")
    assert h.asked("POST", "/api/triage-all") == 0                       # nothing is sent before Triage
    h.answer("POST", "/api/triage-all", {"queued": 126, "job_ids": list(range(126)), "skipped": 2})
    posted = []
    page.on("request", lambda r: posted.append(r.post_data_json)
            if r.method == "POST" and r.url.endswith("/api/triage-all") else None)
    kinds_reads = h.asked("GET", "/api/stats/kinds")
    bar.focus()
    page.keyboard.press("Enter")                                         # the bar is a button by the keyboard too
    ask_dialog(page).get_by_role("button", name="Triage").click()
    page.wait_for_function("document.querySelector('.toast')?.textContent.includes("
                           "'Queued 126 triages. 2 no longer waiting, left as they are.')")
    assert posted == [{"posting_ids": FORECAST["posting_ids"]}]          # no quote: the route keeps none
    until(page, lambda: h.asked("GET", "/api/stats/kinds") > kinds_reads)   # asked again after the action


def test_the_grids_piles_ask_by_kind_and_group_an_empty_pile_toasts_and_a_free_one_says_so(harness):
    h, page = opened(harness, "#/insights/kinds")
    table = panel(page, "Not read yet, by kind")
    table.get_by_role("tab", name="Table").click()
    table.locator("[data-pile='backend/senior']").click()
    dialog = ask_dialog(page)
    assert ("GET", "/api/triage-all?kind=backend&group=senior") in h.requests
    assert "(Backend, Senior)" in dialog.locator(".dlg-line").first.inner_text()
    dialog.get_by_role("button", name="Not now").click()
    page.wait_for_selector("dialog.dialog", state="detached")
    total = table.locator("tbody tr", has_text="All kinds")
    assert total.locator("[data-pile]").count() == 5                     # each group's pile of every kind, and all of it
    h.answer("GET", "/api/triage-all", fixture="empty")
    total.locator("[data-pile='all/other']").click()
    page.wait_for_function("document.querySelector('.toast')?.textContent.includes("
                           "'No posting in this pile waits for the model.')")
    assert ("GET", "/api/triage-all?group=other") in h.requests
    assert page.locator("dialog.dialog").count() == 0
    h.answer("GET", "/api/triage-all", fixture="free")
    total.locator("[data-pile='all/all']").click()
    dialog = page.get_by_role("dialog")
    dialog.wait_for()
    assert dialog.locator("[data-figure]").inner_text() == "Free"
    assert dialog.locator("[data-line]").inner_text() == "None goes to the model, so it costs nothing."
    assert ("GET", "/api/triage-all") in h.requests
    assert table.locator("tbody tr", has_text="Quant and trading").locator("td").nth(2).inner_text() == "0"   # a 0 is no button
    assert h.asked("POST", "/api/triage-all") == 0


def test_the_source_switch_reads_its_own_counts_and_its_piles_ask_for_that_source(harness):
    h, page = opened(harness, "#/insights/kinds")
    h.answer("GET", "/api/stats/kinds", fixture="you")
    page.get_by_role("tablist", name="Postings").get_by_role("tab", name="Added by you").click()
    page.wait_for_function("document.querySelectorAll(\"[data-chart-panel='Not read yet, by kind'] .mark\").length === 2")
    assert ("GET", "/api/stats/kinds?source=you") in h.requests
    panel(page, "Not read yet, by kind").locator(".mark[data-mark=Backend]").click()
    ask_dialog(page)
    assert ("GET", "/api/triage-all?kind=backend&added_by=you") in h.requests


def test_a_read_older_than_30_s_is_asked_again_on_focus_and_a_refresh_keeps_his_place(harness):
    h, page = opened(harness, "#/insights/kinds", width=390, clock=True)
    rules = panel(page, "Stopped by rules, by kind")
    rules.get_by_role("tab", name="Table").click()
    rules.locator("tbody tr", has_text="Backend").locator("summary").click()
    page.mouse.move(1, 1)          # the pointer off every chart: the table at its own height (issue 1075) moves them
    mark = panel(page, "Read by the model, by kind").locator(".mark[data-mark=Backend]")
    mark.focus()
    page.wait_for_selector("[data-chart-panel='Read by the model, by kind'] .chart-tip[data-tip=Backend]")
    page.evaluate("window.scrollTo(0, 300)")
    scrolled = page.evaluate("window.scrollY")
    shown = lambda: page.evaluate("document.dispatchEvent(new Event('visibilitychange', {bubbles: true}))")   # noqa: E731
    reads = h.asked("GET", "/api/stats/kinds")
    page.clock.run_for(20_000)
    shown()
    page.wait_for_timeout(200)
    assert h.asked("GET", "/api/stats/kinds") == reads                  # 20 s old: not asked again
    page.clock.run_for(11_000)
    shown()
    until(page, lambda: h.asked("GET", "/api/stats/kinds") == reads + 1)   # past 30 s: asked again on focus
    page.wait_for_timeout(200)
    assert page.evaluate("window.scrollY") == scrolled
    assert page.evaluate("document.activeElement.getAttribute('data-mark')") == "Backend"
    assert page.locator("[data-chart-panel='Read by the model, by kind'] .chart-tip[data-tip=Backend]").count() == 1
    assert rules.locator("tbody tr", has_text="Backend").locator("details").evaluate("d => d.open")
    assert page.locator("[data-chart-panel='Stopped by rules, by kind'] table").count() == 1   # the switch held
    assert h.asked("GET", "/api/funnel") == 0


def test_the_empty_funnel_says_so_and_a_failed_read_never_shows_a_fixture(harness):
    h, page = opened(harness, fixtures={"/api/funnel": "empty"})
    assert panel(page, "Postings each week").locator("[data-chart-empty]").inner_text() == "No posting found yet."
    assert panel(page, "Days from found to sent").locator("[data-chart-empty]").inner_text() == "No application sent yet."
    assert page.locator("[data-rate] [data-figure]").all_inner_texts() == ["None yet", "None yet", "None yet", "0 of 0", "0 of 0"]
    assert panel(page, "From found to answered").locator(".mark").count() == 6
    h2 = harness()
    h2.answer("GET", "/api/stats/kinds", None, status=500)
    down = h2.open("#/insights/kinds", wait="[data-page-error]")
    assert down.inner_text("[data-page-error]").startswith(BROKE)
    assert down.locator("[data-page]").count() == 0
    h2.answer("GET", "/api/stats/kinds", fixture="")
    down.get_by_role("button", name="Try again").click()
    down.wait_for_selector(READY)
    h3, other = opened(harness, "#/insights/stats", fixtures={})       # an address it doesn't know opens Funnel
    assert other.evaluate("location.hash") == "#/insights/funnel"

