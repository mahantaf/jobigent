"""
The workspace in a browser (docs/architecture.md §6, Proof, the new interface: The workspace, The highlight;
docs/console/workspace.md; issues 468 and 475, gathered here by issue 1109), on the harness's fixtures
(tests/ui/harness.py) in Chromium, one browser a module, and drawn in WebKit: only what a browser shows. The page column
at each width and the pane that sticks; Read full screen at paper size; Picture and Text on a phone; previous and next
with focus on the heading and the keys, none while the user types; a reload reopening the tab with the page asked once across
tabs; a refresh that moves nothing; motion checks 2 (row to workspace and back) and 3 (previous and next) with full
motion at 1440 px light and reduced at 1024 px light; the page's scans in tests/ui/test_scans.py (issue 1227);
the page drawn in WebKit on a phone. The highlight on an invented PDF of each of the five variants (`@highlight-a` to
`@highlight-e`), set in Helvetica with WinAnsi's curly apostrophe and `×`, each section after the first on page 2 and a
word broken at a hyphen: every printed bullet found in the text layer; pointing at a requirement marks its bullets and
pointing at a bullet its requirements, a click pins and the same again clears it, and a bullet left out of the PDF gets
no mark and a tap opens its text; at 1440 px a requirement on page 2 scrolls the page to it, Enter pins, and a refresh
and a change of tab keep the pin, the scroll and the focus; below 1100 px a tap opens the sheet and Show it on the page
opens the page's tab with the bullet marked and in sight; axe with a pin in both themes. What the workspace shows, reads
and sends, the header's button in each state and its step, Posting, History, the highlight's proofs and its pin rules,
is checked in jsdom, ui/test/workspace.test.ts, workspace-468.test.ts and highlight-475.test.ts. Every wait is on a
state of the page, never a sleep (issue 1109). Marked slow: they need the build and a browser.
"""

import copy
import json

import pytest

from jobagent.verify.review_score import QUOTE_PLACES, place_found
from tests.ui import load_retry, motion
from tests.ui.harness import SAMPLE, browsers, drawn, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

ROUTE = "/api/applications/{application_id}"
BASE = json.loads((SAMPLE / "applications.{application_id}.json").read_text(encoding="utf-8"))
TITLE = BASE["title"]                    # the workspace's heading, the company under it (issue 1460)
CONFIGS = [(1440, "light", False), (1024, "light", True)]      # full motion, and reduced (issue 1109)
IDS = ["1440-light", "1024-light-reduced"]
TALL = "#view { min-height: 3200px; }"
DRAWN = "[data-workspace][data-settled]"
PAGE_ONE = ["Experience", "Software Engineer, Fernway Systems",
            "Built a build cache for a monorepo of 40 services that cut the median CI run from 22 to 9 minutes."]
PAGE_TWO = ["Projects", "Quillmark, an open source linter",
            "Wrote a linter for configuration files that 300 repositories run in their CI."]
PANE = "[data-workspace][data-settled] [data-tab-body=review]"
FOUND = "[data-paper] [data-found]"
LIVE_PANEL = ".live-panel"
LEFT_OUT = {"e": "E2"}                  # a bullet the PDF doesn't print as the page view has it: no mark, its text on a tap
# every animation with an end over: the page and its tab have faded in
STILL_ANIMATIONS = """() => document.getElementById('view')?.dataset.phase === 'showing' && document.getAnimations()
    .every(a => a.playState !== 'running' || !Number.isFinite(a.effect?.getComputedTiming().endTime))"""


def pdf(pages: list[list[str]]) -> bytes:
    """An invented PDF of letter-size pages, one list of lines a page, set in Helvetica with WinAnsi's characters."""
    objects: list[bytes] = [b"", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    kids = []
    for lines in pages:
        text = "BT /F1 10 Tf 54 740 Td 14 TL " + " ".join(
            "(" + line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") '" for line in lines) + " ET"
        stream = text.encode("cp1252")
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> "
                       b"/Contents %d 0 R >>" % len(objects))
        kids.append(len(objects))
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids) + b"] /Count %d >>" % len(kids)
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % off for off in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


PDF = pdf([PAGE_ONE, PAGE_TWO])


def read(**changes) -> dict:
    out = copy.deepcopy(BASE)
    out.update(changes)
    return out


def make(harness, width: int = 1440, theme: str = "light", *, reduced: bool = False, engine: str = "chromium"):
    """A harness at `width` whose page's PDF is answered from PDF, each ask counted in `h.pdfs`."""
    h = harness(engine, width=390 if width == 390 else 1440, theme=theme)
    if width not in (390, 1440):
        h.page.set_viewport_size({"width": width, "height": 768})
    if reduced:
        h.page.emulate_media(reduced_motion="reduce")
    h.pdfs = []

    def answer(route):
        h.pdfs.append(route.request.url)
        route.fulfill(status=200, body=PDF, headers={"Content-Type": "application/pdf", "ETag": '"page-1"'})

    h.page.route("**/api/applications/*/resume", answer)
    return h


def opened(h, address: str = "#/page/302/review", *, sheets: bool = True):
    page = h.open(address, wait=DRAWN)
    if sheets:
        page.wait_for_selector(".ws-sheet.drawn")
    page.wait_for_function(STILL_ANIMATIONS)                                 # the page and its tab have faded in
    return page


def sideways(page) -> int:
    return page.evaluate("document.documentElement.scrollWidth - window.innerWidth")


def box(page, selector: str) -> dict:
    return page.locator(selector).first.bounding_box()


def toast(page, text: str) -> None:
    page.wait_for_function("t => document.querySelector('.toast:not(.out)')?.textContent.includes(t)", arg=text)


def settled(page, heading: str) -> None:
    page.wait_for_function(
        "h => document.querySelector('#view h1')?.textContent === h && document.getElementById('view').dataset.phase === 'showing'",
        arg=heading)


def writes(page) -> list:
    sent = []
    page.on("request", lambda r: sent.append((r.method, r.url.split("proof.test")[1], r.post_data_json))
            if r.method in ("POST", "PATCH", "PUT") else None)
    return sent


def read_again(h, page) -> None:
    """The tab shown again: the read is asked again and its reply drawn, waited for on the requests the harness saw and
    the page's frames, never on a clock."""
    asked = h.asked("GET", ROUTE)
    page.evaluate("window.dispatchEvent(new Event('visibilitychange')); window.dispatchEvent(new Event('focus'))")
    for _ in range(300):                                                    # five seconds of frames at most
        if h.asked("GET", ROUTE) > asked:
            break
        drawn(page, 1)
    assert h.asked("GET", ROUTE) > asked, "the read wasn't asked again"
    page.wait_for_load_state("networkidle")
    drawn(page)


# ------------------------------------------------------------- the page column at each width


@pytest.mark.parametrize("width", [1440, 1200, 390])     # each rule: 1280 and wider, 1100 to 1279, a phone
def test_the_page_column_at_each_width(harness, width):
    h = make(harness, width)
    page = opened(h, sheets=width >= 1100)
    assert sideways(page) <= 0, f"{sideways(page)} px sideways at {width}"
    if width >= 1100:
        paper, pane = box(page, "[data-page-column]"), box(page, "[data-pane]")
        share = paper["width"] / (paper["width"] + pane["width"])
        if width >= 1280:
            assert paper["width"] >= 640 - 0.5
            assert paper["width"] == pytest.approx(max(640, pane["width"] * 1.3), abs=2)
        else:
            assert share == pytest.approx(0.58, abs=0.01)
        sheet = box(page, ".ws-sheet.drawn")
        assert sheet["width"] == pytest.approx(paper["width"], abs=2)
        assert page.evaluate("getComputedStyle(document.querySelector('[data-pane]')).position") == "sticky"
        assert page.locator("[data-tab=page]").count() == 0
    else:
        assert page.locator("[data-page-column]").count() == 0
        tabs = page.locator("[data-pane] [role=tab]").all_inner_texts()
        assert tabs[0] == "Page" and tabs[1:] == ["Review", "Revise", "Form", "Posting", "History"]
        page.click("[data-tab=page]")
        page.wait_for_url("**#/page/302/page")
        page.wait_for_selector(".ws-sheet.drawn")
        assert box(page, ".ws-sheet.drawn")["width"] <= 900
        assert sideways(page) <= 0
    assert len(h.pdfs) == 1


# ------------------------------------------------------------- Read full screen, Picture and Text


def test_read_full_screen_shows_both_pages_at_paper_size(harness):
    h = make(harness)
    page = opened(h)
    assert page.locator(".ws-sheet.drawn").count() == 2
    assert page.inner_text(".ws-paper-hd") .startswith("The page Version A, Developer tools. 2 pages.")
    texts = page.locator("[data-page-column] .textLayer span").all_inner_texts()
    assert PAGE_ONE[2] in texts and PAGE_TWO[2] in texts                    # its text layer, to select and to find
    page.click("[data-full]")
    page.wait_for_selector("dialog[data-k=full] .ws-sheet.drawn >> nth=1")
    sheets = page.locator("dialog[data-k=full] .ws-sheet.drawn")
    assert sheets.count() == 2
    # its pages can draw before the dialog's 200 ms entrance ends, which scales it from 97.5%: measured once it has
    page.wait_for_function("document.querySelector('dialog[data-k=full]').getAnimations().every(a => a.playState === 'finished')")
    page.wait_for_function("""document.querySelector('dialog[data-k=full]').getAnimations({subtree: true})
                              .every(a => a.playState !== 'running')""")   # measured once dlg-in's scale has ended
    room = page.evaluate("document.querySelector('[data-full-pages]').clientWidth")
    for i in range(2):
        assert sheets.nth(i).bounding_box()["width"] == pytest.approx(min(816, room), abs=1)
    assert "At this size the text is as large as on paper." in page.inner_text("dialog[data-k=full]")
    page.keyboard.press("Escape")
    page.wait_for_selector("dialog[data-k=full]", state="detached")
    assert page.url.endswith("#/page/302/review")                           # Escape closed the dialog, not the page
    assert len(h.pdfs) == 1


def test_picture_and_text_on_a_phone(harness):
    h = make(harness, 390)
    page = opened(h, "#/page/302/page")
    assert page.locator("[data-full]").count() == 0                         # no Read full screen on a phone
    seg = page.locator("[aria-label='Show the page as'] [role=tab]")
    assert seg.all_inner_texts() == ["Picture", "Text"]
    assert page.locator(".ws-sheet.drawn").count() == 2
    page.click("[aria-label='Show the page as'] [data-tab=text]")
    page.wait_for_selector("[data-text-page]")
    bullets = page.locator("[data-text-page] li").all_inner_texts()
    expected = [b["text"] or "A bullet the bank no longer holds." for s in BASE["page"]["sections"] for r in s["roles"]
                for b in r["bullets"]]
    assert bullets == expected                                               # the same bullets, in the same order
    size = page.evaluate("parseFloat(getComputedStyle(document.querySelector('[data-text-page] li')).fontSize)")
    assert size >= 16                                                        # reading size
    assert "Newsreader" in page.evaluate("getComputedStyle(document.querySelector('[data-text-page]')).fontFamily")
    assert page.is_hidden(".ws-sheets")
    page.click("[aria-label='Show the page as'] [data-tab=picture]")
    page.wait_for_selector(".ws-sheets:not([hidden])")
    assert sideways(page) <= 0 and len(h.pdfs) == 1
    assert page.evaluate("getComputedStyle(document.querySelector('.ws-title')).webkitLineClamp") == "2"


# ------------------------------------------------------------- previous and next, the keys, a reload


def neighbours(h) -> None:
    """Three applications in Tonight's order: Brightwater (the first), Larkspur Health, Meridian Rail (the last)."""
    h.answer("GET", "/api/applications/301", read(id=301, company="Brightwater", title="Backend Engineer, Billing",
                                                  previous=None, next={"application_id": 302, "company": "Larkspur Health", "title": "x"}))
    h.answer("GET", "/api/applications/309", read(id=309, company="Meridian Rail", title="Software Engineer, Scheduling",
                                                  previous={"application_id": 302, "company": "Larkspur Health", "title": "x"}, next=None))


def test_previous_and_next_at_each_end_and_the_keys(harness):
    h = make(harness)
    neighbours(h)
    page = h.open("#/tonight", wait="#view [data-page]")
    page.evaluate("location.hash = '#/page/302/review'")
    settled(page, TITLE)
    page.wait_for_selector(".ws-sheet.drawn")
    page.keyboard.press("]")
    page.wait_for_url("**#/page/309/review")
    settled(page, "Software Engineer, Scheduling")
    assert motion.focused(page) == "H1:Software Engineer, Scheduling"
    page.keyboard.press("]")
    toast(page, "That was the last one in Tonight's order.")
    page.keyboard.press("[")
    settled(page, TITLE)
    page.keyboard.press("[")
    settled(page, "Backend Engineer, Billing")
    page.keyboard.press("[")
    toast(page, "That was the first one in Tonight's order.")
    assert page.url.endswith("#/page/301/review")

    for key, tab in (("2", "revise"), ("3", "form"), ("4", "posting"), ("5", "history"), ("1", "review")):
        page.keyboard.press(key)
        page.wait_for_url(f"**#/page/301/{tab}")
        page.wait_for_selector(f"[data-pane] [data-tab={tab}][aria-selected=true]")
    page.keyboard.press("?")                                                 # listed under ?
    page.wait_for_selector("dialog.keys-list[open]")
    said = page.inner_text("dialog.keys-list")
    for words in ("Review, Revise, Form, Posting, History", "The previous and the next application in Tonight's order",
                  "Back to the page you came from"):
        assert words in said
    page.keyboard.press("Escape")
    page.wait_for_selector("dialog.keys-list:not([open])", state="attached")
    assert page.url.endswith("#/page/301/review")                           # Escape closed the list, not the page
    page.evaluate("""() => { const i = document.createElement('input'); i.id = 'typed'; i.setAttribute('aria-label', 'typed');
        document.querySelector('[data-pane]').append(i); i.focus(); }""")
    page.keyboard.type("2]")
    drawn(page)
    assert page.url.endswith("#/page/301/review") and page.input_value("#typed") == "2]"   # none while the user types
    page.locator("#view h1").focus()
    page.keyboard.press("Escape")                                           # Esc goes back
    settled(page, "Tonight")
    assert sorted(h.pdfs) == [f"http://proof.test/api/applications/{n}/resume" for n in (301, 302, 309)]   # each once


def test_a_reload_reopens_the_tab_and_the_page_is_asked_once_across_tabs(harness):
    h = make(harness)
    page = opened(h, "#/page/302/posting")
    for tab in ("history", "review", "revise", "form", "posting", "history"):
        page.click(f"[data-pane] [data-tab={tab}]")
        page.wait_for_url(f"**#/page/302/{tab}")
    assert len(h.pdfs) == 1
    assert page.evaluate("history.length") <= 2                              # tabs replace the address
    page.reload()
    page.wait_for_selector(DRAWN)
    assert page.url.endswith("#/page/302/history")
    assert page.locator("[role=tab][aria-selected=true]").inner_text() == "History"


def test_tonights_live_view_opens_once_and_neither_a_reload_nor_back_opens_it_again(harness):
    """Issue 1442: the mark Tonight's Live view leaves in the history entry goes once the panel has opened."""
    h = make(harness)
    tonight = json.loads((SAMPLE / "tonight@actions.json").read_text(encoding="utf-8"))
    rows = {r["id"]: r for lane in ("ready", "almost", "moving", "to_tailor", "to_look") for r in tonight[lane]}
    rows[1202].update(submit_said="Submit queued", submit_live=True)
    h.answer("GET", "/api/tonight", tonight)
    h.answer("GET", ROUTE, fixture="submit-queued")
    h.answer("GET", ROUTE + "/live", fixture="queued")
    page = h.open("#/tonight", wait="#view [data-page]")
    sent = writes(page)
    page.click("#view [data-row='1202'] [data-live-view]")
    page.wait_for_selector(LIVE_PANEL)
    page.wait_for_function("() => history.state?.usr && !('live' in history.state.usr)")
    assert page.evaluate("history.state.usr") == {"from": "/tonight"}        # Back still names Tonight
    page.reload()
    page.wait_for_selector(DRAWN)
    page.wait_for_load_state("networkidle")
    drawn(page)
    assert page.url.endswith("#/page/302/form") and page.locator(LIVE_PANEL).count() == 0
    page.evaluate("location.hash = '#/applications'")                       # away, and Back to it
    page.wait_for_selector(DRAWN, state="detached")
    page.go_back()
    page.wait_for_selector(DRAWN)
    page.wait_for_load_state("networkidle")
    drawn(page)
    assert page.locator(LIVE_PANEL).count() == 0
    page.click("[data-bar-button=live_view]")                               # the bar's own Live view still opens it
    page.wait_for_selector(LIVE_PANEL)
    assert sent == []                                                       # and no Submit was sent


def test_a_refresh_moves_nothing(harness):
    h = make(harness)
    page = opened(h, "#/page/302/history")
    page.wait_for_selector("[data-built=shown]")
    page.add_style_tag(content=TALL)
    fold = page.locator("details.ws-orig").first
    fold.locator("summary").click()
    fold.locator("summary").focus()
    page.evaluate("window.scrollTo(0, 400)")
    before = (page.evaluate("scrollY"), motion.focused(page))
    read_again(h, page)                                                     # the tab shown again: read on focus
    assert (page.evaluate("scrollY"), motion.focused(page)) == before
    assert fold.evaluate("d => d.open")
    page.click("[data-head] [aria-label='More actions']")                  # an open menu stays open
    page.wait_for_selector("[role=menu]")
    read_again(h, page)
    assert page.locator("[role=menu]").count() == 1
    assert len(h.pdfs) == 1


# ------------------------------------------------------------- motion checks 2 and 3


def ghost_free(frames, new: str, *, reduced: bool) -> None:
    """motion.no_ghost, its one clock reading, the page landed whole by the recording's end, stated through
    load_retry (issue 660's rule: on an overloaded machine a missed reading is noted, not failed); every ghost and
    travel check stays an assertion."""
    try:
        motion.no_ghost(frames, new, reduced=reduced)
    except AssertionError as e:
        if not str(e).startswith("the page ended at"):
            raise
        load_retry.missed(f"{new}: {e}", float("inf"))


@pytest.mark.parametrize(("width", "theme", "reduced"), CONFIGS, ids=IDS)
def test_motion_check_2_row_to_workspace_and_back(harness, width, theme, reduced):
    with load_retry.readings():
        check_2(harness, width, theme, reduced)


def check_2(harness, width, theme, reduced):
    h = make(harness, width, theme, reduced=reduced)
    page = h.open("#/tonight", wait="#view [data-page]")
    motion.install(page)
    page.add_style_tag(content=TALL)
    row = page.locator("#view [data-k=row-1202]")
    row.focus()
    page.evaluate("window.scrollTo(0, 500)")
    drawn(page)
    left = page.evaluate("scrollY")
    # Shift Enter, the row's own step (Fill the form): Enter opens the posting's drawer over Tonight (issue 892)
    frames = motion.record(page, lambda: page.keyboard.press("Shift+Enter"), 520)
    ghost_free(frames, TITLE, reduced=reduced)
    travel = [f["tx"] for f in frames]
    if not reduced:
        assert min(travel) >= -0.1, "forward enters from the right"
        load_retry.within(max(travel), 11.4, 12.6, said="forward, the page's entry from the right, in px")
    assert all(abs(f["ty"]) < 0.1 for f in frames), "it slides, it doesn't rise"
    assert page.url.endswith("#/page/302/form")
    motion.no_lost_focus(page, f"H1:{TITLE[:40]}")
    page.evaluate("""() => { window.__flashed = []; const animate = HTMLElement.prototype.animate;
        HTMLElement.prototype.animate = function (...a) { window.__flashed.push(this.dataset.k || this.tagName); return animate.apply(this, a); }; }""")
    frames = motion.record(page, lambda: page.click("[data-back]"), 520)
    ghost_free(frames, "Tonight", reduced=reduced)
    if not reduced:
        travel = [f["tx"] for f in frames if f["h1"] == "Tonight"]
        assert max(travel) <= 0.1, "back enters from the left"
        load_retry.within(-min(travel), 11.4, 12.6, said="back, the page's entry from the left, in px")
    motion.no_lost_scroll(left, page.evaluate("scrollY"))
    assert page.evaluate("document.activeElement.dataset.k") == "row-1202"   # the row, focused
    assert "row-1202" in page.evaluate("window.__flashed")                    # and flashed once
    assert page.evaluate("window.__flashed").count("row-1202") == 1


@pytest.mark.parametrize(("width", "theme", "reduced"), CONFIGS, ids=IDS)
def test_motion_check_3_previous_and_next(harness, width, theme, reduced):
    with load_retry.readings():
        check_3(harness, width, theme, reduced)


def check_3(harness, width, theme, reduced):
    h = make(harness, width, theme, reduced=reduced)
    neighbours(h)
    page = opened(h, "#/page/302/review" if width >= 1100 else "#/page/302/posting", sheets=width >= 1100)
    motion.install(page)
    track = {"head": ".ws-head-wrap", "pane": "[data-pane]", "paper": "[data-page-column]"}
    before = page.evaluate("document.querySelector('[data-page-column]')?.getBoundingClientRect().left ?? null")
    frames = motion.record(page, lambda: page.keyboard.press("]"), 420, track)
    settled(page, "Software Engineer, Scheduling")
    heads = [f["tr"]["head"] for f in frames if f["tr"].get("head")]
    lefts = [b["left"] for b in heads]
    travel = max(lefts) - min(lefts)
    if reduced:
        assert travel < 0.5, f"under reduced motion the header moved {travel:.1f} px"
    else:
        load_retry.within(travel, 15.4, 16.6, said="the header's slide, in px")
        peak = lefts.index(max(lefts))                                       # it lands 16 px right, unseen, then slides
        home = [b - a for a, b in zip(lefts[peak:], lefts[peak + 1:]) if abs(b - a) > 0.1]
        load_retry.within(len(home), motion.JUMP_FRAMES, said="the frames of the header's slide home")
        load_retry.within(max((abs(s) for s in home), default=0.0), high=motion.JUMP_SHARE * travel,
                          said="the largest step of the header's slide home, in px")
        assert heads[peak]["op"] < 0.2, "it starts unseen"
        pane = [f["tr"]["pane"]["left"] for f in frames if f["tr"].get("pane")]
        load_retry.within(max(pane) - min(pane), 15.4, 16.6, said="the pane's slide, in px")
    assert min(b["op"] for b in heads) < 0.5, "the header fades in"
    assert all(abs(f["tx"]) < 0.1 and f["op"] > 0.99 for f in frames), "the page itself doesn't change"
    if width >= 1100:
        papers = [f["tr"]["paper"] for f in frames if f["tr"].get("paper")]
        assert {round(p["left"], 1) for p in papers} == {round(before, 1)}, "the paper never slides"
        assert min(p["op"] for p in papers) < 0.5, "the paper fades"
    motion.no_lost_focus(page, "H1:Software Engineer, Scheduling")
    assert page.evaluate("scrollY") == 0


# ------------------------------------------------------------- sideways, WebKit


def test_the_workspace_draws_in_webkit_on_a_phone(harness):
    h = make(harness, 390, engine="webkit")
    page = opened(h, "#/page/302/page")
    page.wait_for_selector(".ws-sheet.drawn >> nth=1")                      # both sheets drawn, not the first alone
    assert page.locator(".ws-sheet.drawn canvas").count() == 2
    painted = page.evaluate("""() => { const c = document.querySelector('.ws-sheet.drawn canvas');
        const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
        for (let i = 0; i < d.length; i += 4) if (d[i] < 128) return true; return false; }""")
    assert painted, "the page's text was drawn on its canvas"
    assert PAGE_ONE[2] in page.locator(".textLayer span").all_inner_texts()
    assert sideways(page) <= 0 and len(h.pdfs) == 1
    assert page.inner_text("[data-head] .btn.filled") == "Fill and watch here"   # no extension (issue 474)


# ------------------------------------------------------------- the highlight's own helpers


def read_variant(variant: str) -> dict:
    return json.loads((SAMPLE / f"applications.{{application_id}}@highlight-{variant}.json").read_text(encoding="utf-8"))


def lines_of(view: dict, left_out: str | None) -> list[list[str]]:
    """The page view as two pages of lines: the first section on page 1, the rest on page 2; a bullet with
    "configuration" broken at a hyphen inside the word, as TeX breaks one, a long one over two lines, and `left_out`
    printed in other words."""
    pages: list[list[str]] = [[], []]
    for n, s in enumerate(view["sections"]):
        out = pages[min(n, 1)]
        out.append(s["section"])
        for r in s["roles"]:
            out.append(r["role"])
            for b in r["bullets"]:
                text = b["text"]
                if text is None:
                    continue
                if b["key"] == left_out:
                    text = "A line the page view words differently."
                if "configuration" in text:
                    head, tail = text.split("configuration", 1)
                    out += [f"{head}con-", f"figuration{tail}"]
                elif len(text) > 80:
                    cut = text.rfind(" ", 0, 70)
                    out += [text[:cut], text[cut + 1:]]
                else:
                    out.append(text)
    return pages


def proofs(data: dict) -> dict[int, list[str]]:
    """Each required and preferred row's place in the tab's list of requirement rows, and the bullets that prove it,
    by verify/review_score.py's own rule: a quote's places, each found in one printed bullet."""
    bullets = [(b["key"], b["text"]) for s in data["page"]["sections"] for r in s["roles"] for b in r["bullets"] if b["text"]]
    card = data["review"]["scorecard"]
    out: dict[int, list[str]] = {}
    for i, q in enumerate(card["required"] + card["preferred"]):
        places = [p for p in q["evidence"].split(QUOTE_PLACES) if p.strip(" '")] if q["where"] == "a bullet" else []
        out[i] = [k for k, t in bullets if any(place_found(p, [t]) for p in places)]
    return out


def make_highlight(harness, variant: str, width: int = 1440, theme: str = "light", height: int | None = None):
    h = harness(width=390 if width == 390 else 1440, theme=theme)
    if width not in (390, 1440) or height is not None:
        h.page.set_viewport_size({"width": width, "height": height or 768})
    data = read_variant(variant)
    body = pdf(lines_of(data["page"], LEFT_OUT.get(variant)))
    h.page.route("**/api/applications/*/resume",
                 lambda route: route.fulfill(status=200, body=body, headers={"Content-Type": "application/pdf"}))
    h.answer("GET", ROUTE, fixture=f"highlight-{variant}")
    h.data = data
    return h


ROWS = f"{PANE} [data-row=required] [data-requirement], {PANE} [data-row=preferred] [data-requirement]"


def rows(page) -> list:
    return page.locator(ROWS).all()


MARKED = "() => [...document.querySelectorAll('[data-paper] .hl-box.hl-on')].map(b => b.dataset.hlBullet)"


def marked_bullets(page) -> set[str]:
    return set(page.evaluate(MARKED))


SETTLED = """([rows, bullets, marked]) => {
    const on = [...document.querySelectorAll('[data-paper] .hl-box.hl-on')].map(b => b.dataset.hlBullet);
    const lit = [...document.querySelectorAll(rows)].map((r, i) => r.hasAttribute('data-hl-on') ? i : -1).filter(i => i >= 0);
    const same = (a, b) => new Set(a).size === new Set(b).size && a.every(x => b.includes(x));
    return (bullets === null || same(on, bullets)) && (marked === null || same(lit, marked));
}"""


def settle(page, bullets: set[str] | None = None, marked: set[int] | None = None) -> None:
    """Waits, up to 5 s, until the page's marked bullets and the pane's marked rows are these, then checks them: a
    wait on the page's state, never a clock (issue 1109)."""
    want = [ROWS, None if bullets is None else sorted(bullets), None if marked is None else sorted(marked)]
    try:
        page.wait_for_function(SETTLED, arg=want, timeout=5000)
    except Exception:
        pass
    if bullets is not None:
        assert marked_bullets(page) == bullets
    if marked is not None:
        assert marked_rows(page) == marked


def marked_rows(page) -> set[int]:
    return {i for i, r in enumerate(rows(page)) if r.get_attribute("data-hl-on") is not None}


def pinned_rows(page) -> set[int]:
    return {i for i, r in enumerate(rows(page)) if r.get_attribute("data-pinned") is not None}


def away(page) -> None:
    page.mouse.move(2, 2)
    drawn(page)


STILL = """() => new Promise(done => {          // the window's scroll the same for five frames running, or 5 s gone
    let last = scrollY, same = 0;
    const until = performance.now() + 5000;
    const frame = () => {
        same = scrollY === last ? same + 1 : 0;
        last = scrollY;
        if (same >= 5 || performance.now() > until) done(same >= 5);
        else requestAnimationFrame(frame);
    };
    requestAnimationFrame(frame);
})"""


def away_and_still(page) -> None:
    """The pointer off every target and the page done scrolling, before the next point (issue 934). A smooth scroll a
    point asked for that is still moving can slide the next target under the still pointer; the hover that follows is
    then a move inside it with no enter, which the highlight reads, as it should, as the pointer leaving what it
    pointed at. A loaded machine draws that scroll slowly, so the test waits for the page, never for a time."""
    away(page)
    assert page.evaluate(STILL), "the page was still scrolling after 5 s"


def still(page) -> None:
    """The page done scrolling: its scroll the same for five frames running."""
    assert page.evaluate(STILL), "the page was still scrolling after 5 s"


# ------------------------------------------------------------- the highlight: every bullet found, both ways, the pin


def answering(body: bytes):
    return lambda route: route.fulfill(status=200, body=body, headers={"Content-Type": "application/pdf"})


def test_every_printed_bullet_is_found_in_the_text_layer_of_each_variant(harness):
    h = make_highlight(harness, "a")
    page = h.open("#/page/302/review", wait=PANE)
    for n, variant in enumerate("abcde"):
        data = read_variant(variant)
        body = pdf(lines_of(data["page"], LEFT_OUT.get(variant)))
        h.page.unroute("**/api/applications/*/resume")
        h.page.route("**/api/applications/*/resume", answering(body))
        h.answer("GET", ROUTE, fixture=f"highlight-{variant}")
        app = 600 + n
        page.evaluate("a => { location.hash = a; }", f"#/page/{app}/review")
        page.wait_for_selector(f"[data-workspace='{app}'][data-settled] [data-tab-body=review]")
        printed = [b["key"] for s in data["page"]["sections"] for r in s["roles"] for b in r["bullets"] if b["text"]]
        found = str(len(printed) - (1 if LEFT_OUT.get(variant) else 0))
        page.wait_for_function("n => document.querySelector('[data-paper] [data-found]')?.dataset.found === n", arg=found)


def test_both_ways_the_pin_and_a_bullet_left_out(harness):
    h = make_highlight(harness, "e")
    page = h.open("#/page/302/review", wait=PANE)
    page.wait_for_selector(FOUND)
    left = LEFT_OUT["e"]
    want = proofs(h.data)
    shown = {i: [k for k in keys if k != left] for i, keys in want.items()}
    assert len(rows(page)) == len(want)
    two = next(i for i, keys in shown.items() if len(keys) == 2)              # a requirement two bullets prove
    away_and_still(page)
    rows(page)[two].hover(position={"x": 8 + two, "y": 20})
    settle(page, set(shown[two]), {two})
    proving: dict[str, set[int]] = {}
    for i, keys in want.items():
        for k in keys:
            proving.setdefault(k, set()).add(i)
    key = next(k for k, reqs in proving.items() if k != left)               # a bullet marks the requirements it proves
    away_and_still(page)
    page.hover(f"[data-paper] .hl-box[data-hl-bullet='{key}'] >> nth=0")
    settle(page, {key}, proving[key])
    away(page)
    settle(page, set())

    first, second = [i for i in want if shown[i]][:2]                       # pin, replace, unpin
    rows(page)[first].click()
    away(page)
    settle(page, set(shown[first]))
    assert pinned_rows(page) == {first}
    rows(page)[second].click()
    away(page)
    settle(page, set(shown[second]))
    assert pinned_rows(page) == {second}
    rows(page)[second].click()
    away(page)
    settle(page, set())
    assert pinned_rows(page) == set()
    page.click(f"[data-paper] .hl-box[data-hl-bullet='{key}'] >> nth=0")    # a bullet pinned with a click
    away(page)
    settle(page, {key}, proving[key])
    page.click(f"[data-paper] .hl-box[data-hl-bullet='{key}'] >> nth=0")
    away(page)
    settle(page, set(), set())

    only = next(i for i, keys in want.items() if keys == [left])            # not found: no mark, a tap opens its text
    rows(page)[only].click()
    sheet = page.wait_for_selector("dialog[data-k=proof]")
    text = next(b["text"] for s in h.data["page"]["sections"] for r in s["roles"] for b in r["bullets"] if b["key"] == left)
    assert text in sheet.inner_text()
    assert "isn't marked on the page" in sheet.inner_text()
    assert page.locator("dialog[data-k=proof] [data-show-on-page]").count() == 0
    assert pinned_rows(page) == set()
    page.keyboard.press("Escape")
    page.wait_for_selector("dialog[data-k=proof]", state="detached")


def test_scroll_enter_and_a_refresh_keep_the_pin(harness):
    h = make_highlight(harness, "a", height=700)
    page = h.open("#/page/302/review", wait=PANE)
    page.wait_for_selector(FOUND)
    still(page)
    assert page.evaluate("window.scrollY") == 0
    on_one = next(i for i, keys in proofs(h.data).items() if keys == ["A1"])     # page 1, in sight
    rows(page)[on_one].hover(position={"x": 8 + on_one, "y": 20})
    settle(page, {"A1"})
    still(page)
    assert page.evaluate("window.scrollY") == 0                                  # in sight already: no scroll
    two = next(i for i, keys in proofs(h.data).items() if keys == ["A5"])        # page 2, off screen
    away(page)
    rows(page)[two].focus()                                                      # focus points, as the pointer does
    page.wait_for_function("""() => { const b = document.querySelector("[data-paper] .hl-box[data-hl-bullet='A5']");
        const r = b.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; }""")
    settle(page, {"A5"})
    page.keyboard.press("Enter")                                                 # Enter pins
    page.wait_for_selector(f"{PANE} [data-requirement='{two}'][data-pinned]")
    still(page)
    y = page.evaluate("window.scrollY")
    assert y > 0
    read_again(h, page)
    assert pinned_rows(page) == {two} and marked_bullets(page) == {"A5"}
    assert page.evaluate("window.scrollY") == y
    assert page.evaluate("document.activeElement.dataset.requirement") == str(two)
    assert page.url.endswith("#/page/302/review")
    page.keyboard.press("4")                                                     # Posting, and back to Review
    page.wait_for_selector("[data-tab-body=posting]")
    page.keyboard.press("1")
    page.wait_for_selector(PANE)
    settle(page, {"A5"})
    assert pinned_rows(page) == {two}
    still(page)
    assert page.evaluate("window.scrollY") == y


def test_the_sheet_below_1100_px(harness):
    h = make_highlight(harness, "d", width=390, theme="dark")
    page = h.open("#/page/302/review", wait=PANE)
    assert page.locator("[data-hl-hint]").inner_text() == "Tap a requirement or a fix to read the bullet that proves it."
    cost = next(i for i, keys in proofs(h.data).items() if keys == ["D3"])
    rows(page)[cost].click()
    sheet = page.wait_for_selector("dialog[data-k=proof]")
    assert "Cut the cloud bill by 30% by moving batch jobs to spot instances." in sheet.inner_text()
    page.click("dialog[data-k=proof] [data-show-on-page]")
    page.wait_for_url("**#/page/302/page")
    page.wait_for_selector(FOUND)
    page.wait_for_function("""() => { const b = document.querySelector("[data-paper] .hl-box.hl-on[data-hl-bullet='D3']");
        if (!b) return false; const r = b.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; }""")
    still(page)
    y = page.evaluate("window.scrollY")
    read_again(h, page)
    assert marked_bullets(page) == {"D3"}
    assert page.evaluate("window.scrollY") == y
    assert page.url.endswith("#/page/302/page")
    assert sideways(page) <= 0
    box = "[data-paper] .hl-box[data-hl-bullet='D3'] >> nth=0"
    page.click(box)                                                              # a tap pins the bullet itself
    assert page.get_attribute(box, "class") == "hl-box hl-on hl-pinned"
    page.click(box)                                                              # and again clears it
    settle(page, set())

