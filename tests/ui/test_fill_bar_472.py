"""
Issue 472: the fill bar, the extension's bridge and the form line in a browser (docs/architecture.md §6, Proof, the
new interface: The workspace, The fill bar, Where the form is; The extension's bridge; docs/console/workspace.md), on
the harness's fixtures (tests/ui/harness.py) in Chromium, one browser a module. A fake extension, an init script,
marks the page with its version and answers the page's `fill` from the page's own origin as extension/console.js
does, or stays silent. Each row of the bar's table (the plan's §4.3) with its buttons and routes: Opening and filling,
Filled, Another site, No answer in 30 s with its `aborted` post, a refusal, Old or newer extension, Recorded elsewhere
and Tab closed with no confirmation; Record, Next and Drop with Undo; the form link kept and its refusal; the search for
the Greenhouse form without the extension; read only after sending; the rail's extension line; motion check 6 in the
frame's three configurations; the page's scans in tests/ui/test_scans.py (issue 1227); and nothing sideways at 1440, 1024 or 390 px. Marked slow: they need
the build and a browser.

Each step that races one of the page's own timers holds the page's clock (issue 1438): the bar's 1.2 s of green, the
bridge's 30 s limit and the fake extension's reply then fire only as the test moves the clock, `page.clock.run_for` or
the motion recorder's frames, so a loaded machine makes the test slower, never different. A wait on the bar's own
220 ms opening or 200 ms change of color waits for its transitions to end, not on a fixed sleep.
"""

import json

import pytest

from tests.ui import motion
from tests.ui.harness import SAMPLE, browsers, harness, still  # noqa: F401 (fixtures)
from tests.ui.test_workspace import ROUTE, make, sideways, toast, writes

pytestmark = pytest.mark.slow

BAR = "[data-fill-bar-wrap]"
HEAD = "[data-head] .btn.filled"
BROWSER = "/api/applications/{application_id}/browser"
GREEN = f"{BAR}[data-open] [data-fill-bar=recorded]"
GREEN_MS = 1_200                                                             # fill.ts's GREEN_MS: green, then it collapses
CONFIGS = [(1440, "light", False), (390, "dark", False), (1024, "light", True)]
IDS = ["1440-light", "390-dark", "1024-light-reduced"]
CLICK_HERE = ("Opened in a new tab. This site needs your click: open the Jobigent extension there and click Fill this "
              "form, or press Alt+Shift+F.")
PANEL = "Filled 18 of 22. 2 drafts to read and 2 left for you, outlined. Check everything, then click Submit."

FAKE = """
(() => {
  const mark = () => { document.documentElement.dataset.jobagentFiller = %s; };   // at document_start, as console.js
  if (document.documentElement) mark();
  else { const o = new MutationObserver(() => { if (document.documentElement) { o.disconnect(); mark(); } });
         o.observe(document, { childList: true }); }
  window.__ext = { heard: [], ok: true, line: %s, delay: %d, silent: false };
  window.addEventListener('message', (event) => {
    if (event.source !== window || event.origin !== location.origin) return;
    const m = event.data;
    if (!m || m.jobagent !== 'fill' || !Number.isInteger(m.application)) return;
    __ext.heard.push(m);
    if (__ext.silent) return;
    setTimeout(() => window.postMessage({ jobagent: 'filling', application: m.application, ok: __ext.ok, line: __ext.line },
                                        location.origin), __ext.delay);
  });
})();
"""


def fixture(variant: str) -> dict:
    return json.loads((SAMPLE / f"applications.{{application_id}}@{variant}.json").read_text(encoding="utf-8"))


def extension(h, version: str = "1.8", line: str | None = PANEL, delay: int = 600) -> None:
    script = FAKE % (json.dumps(version), json.dumps(line), delay)
    h.page.add_init_script(script)


def opened(h, variant: str, tab: str = "review"):
    h.answer("GET", ROUTE, fixture=variant)
    page = h.open(f"#/page/302/{tab}", wait="[data-workspace][data-settled]")
    still(page)
    return page


def bar(page) -> str | None:
    return page.evaluate("() => document.querySelector('[data-fill-bar-wrap][data-open] [data-fill-bar]')?.dataset.fillBar ?? null")


def wait_bar(page, state: str | None, timeout: int = 8000) -> None:
    if state is None:
        page.wait_for_function("() => !document.querySelector('[data-fill-bar-wrap][data-open]')", timeout=timeout)
    else:
        page.wait_for_function(
            "s => document.querySelector('[data-fill-bar-wrap][data-open] [data-fill-bar]')?.dataset.fillBar === s",
            arg=state, timeout=timeout)


def words(page) -> tuple[str, str]:
    return (page.inner_text(f"{BAR} [data-bar-headline]"), page.inner_text(f"{BAR} [data-bar-detail]"))


def buttons(page) -> list[str]:
    return page.locator(f"{BAR}[data-open] [data-bar-button]").all_inner_texts()


def no_toast(page) -> None:
    assert page.locator(".toast:not(.out)").count() == 0, "a toast repeated the bar"


def height(page) -> float:
    return page.locator(BAR).bounding_box()["height"]


def bodies(h, path: str) -> list:
    return [b for m, p, b in h.sent if m == "POST" and p == path]


def pause(page) -> None:
    """The page's clock, installed before the page opened, stands from now: its timers fire only as `run_for` moves
    it. Paused a little ahead of the page's time, since a clock can't be paused in its past."""
    for ahead in (200, 2_000, 20_000):
        try:
            page.clock.pause_at((page.evaluate("Date.now()") + ahead) / 1000)
            return
        except Exception as e:
            if "past" not in str(e):
                raise
    raise AssertionError("the page's clock couldn't be paused")


def settled(page) -> None:
    """The bar's transitions have ended, its opening (220 ms) and its change of color (200 ms); the moving line's
    endless one is left alone."""
    page.wait_for_function("""sel => document.querySelector(sel).getAnimations({ subtree: true })
                                .every(a => a.playState !== 'running' || a.effect?.getComputedTiming().endTime === Infinity)""",
                           arg=BAR)


def lit_ms(frames: list[dict]) -> float:
    """How long the bar was green, in the page's own time: from the first frame it showed Recorded to the first after
    that it didn't."""
    on = next(i for i, f in enumerate(frames) if f["tr"]["green"])
    off = next(i for i in range(on, len(frames)) if not frames[i]["tr"]["green"])
    return frames[off]["t"] - frames[on]["t"]


# ------------------------------------------------------------- the bar's table, row by row

def test_opening_filled_recorded_elsewhere_and_i_didn_t_submit(harness):
    h = make(harness)
    extension(h, delay=1500)
    h.page.clock.install()
    page = opened(h, "fill-greenhouse")
    h.sent = writes(page)
    assert page.inner_text(".rail [data-extension]") == "Extension 1.8 is here"
    assert bar(page) is None and height(page) == 0
    pause(page)                                                              # the extension answers when run_for says
    page.click(HEAD)                                                         # Fill the form, with the extension here
    wait_bar(page, "opening")
    assert page.locator(f"{BAR} [data-tone=work]").count() == 1                # blue: Proof works
    assert words(page) == ("Opening the form in a new tab and filling it", "Up to 30 seconds.")
    assert page.locator(f"{BAR} [role=progressbar]").count() == 1 and buttons(page) == []
    assert page.locator(HEAD).inner_text() == "Filling" and page.locator(HEAD).is_disabled()
    settled(page)                                                            # it has opened, 220 ms
    assert bar(page) == "opening"
    opening = height(page)
    assert page.evaluate("__ext.heard") == [{"jobagent": "fill", "application": 302,
                                             "url": "https://job-boards.greenhouse.io/larkspurhealth/jobs/4410021"}]
    page.clock.run_for(1_499)
    assert bar(page) == "opening"
    page.clock.run_for(1)
    wait_bar(page, "filled")                                                 # the reply, the fill's final result
    settled(page)                                                            # its color, 200 ms
    assert page.locator(f"{BAR} [data-tone=yours]").count() == 1               # amber: the user's turn
    assert words(page) == ("Filled. Now it is yours.", PANEL)
    assert buttons(page) == ["Fill again", "I didn't submit"]
    assert page.locator(HEAD).inner_text() == "Record as sent"
    assert abs(height(page) - opening) < 0.5                                 # one height: Opening and Filled
    no_toast(page)

    h.answer("POST", BROWSER, {"ok": True})                                  # I didn't submit: the route B8, `ended`
    page.click(f"{BAR} [data-bar-button=ended]")
    wait_bar(page, None)
    assert bodies(h, "/api/applications/302/browser") == [{"event": "ended"}]

    page.click(HEAD)                                                         # Fill again, and then recorded elsewhere
    wait_bar(page, "opening")
    page.wait_for_function("__ext.heard.length === 2")                       # heard, so its reply's timer is set
    page.clock.run_for(1_500)
    wait_bar(page, "filled")
    before = h.asked("GET", ROUTE)
    h.answer("GET", ROUTE, fixture="fill-sent")                              # the extension's panel recorded it

    def recorded():
        motion.until(page, GREEN, ms=6000)                                   # read again within 3 s, green
        assert h.asked("GET", ROUTE) > before
        assert page.locator(f"{BAR} [data-tone=done]").count() == 1
        assert words(page)[0] == "Recorded as sent." and buttons(page) == []
        no_toast(page)

    frames = motion.record(page, recorded, 1_500, {"green": GREEN, "bar": BAR})
    lit = lit_ms(frames)                                                     # 1.2 s of green, then it collapses
    assert GREEN_MS - motion.FRAME_MS <= lit <= GREEN_MS + 2 * motion.FRAME_MS, f"green for {lit:.0f} ms"
    assert frames[-1]["tr"]["bar"]["h"] == 0
    no_toast(page)
    assert page.locator(HEAD).inner_text() == "Next: Meridian Rail"
    assert page.inner_text("[data-head] .pill.go") == "Sent Nov 20"


def test_another_site_a_refusal_and_an_old_or_newer_extension(harness):
    h = make(harness)
    extension(h, line=CLICK_HERE, delay=100)
    page = opened(h, "fill-other", "form")
    h.sent = writes(page)
    page.click("[data-where] [data-fill-form]")                              # Where the form is: the user's chosen link
    wait_bar(page, "another")
    assert words(page) == ("Opened in a new tab. This site needs your click.",
                           "Open the Jobigent extension there and click Fill this form, or press Alt+Shift+F.")
    assert buttons(page) == ["I didn't submit"]
    assert page.evaluate("__ext.heard[0].url") == "https://careers.larkspur.example.com/apply/1202"
    assert page.locator(HEAD).inner_text() == "Record as sent"
    page.click(f"{BAR} [data-bar-button=ended]")                           # only opened, no session: it just closes
    wait_bar(page, None)
    assert [p for m, p, _ in h.sent if p.endswith("/browser")] == []
    no_toast(page)


def test_a_refusal_no_answer_in_30_s_and_the_update_sentence(harness):
    h = make(harness)
    extension(h, line="No form showed on the page.", delay=100)
    h.page.clock.install()                                                   # time flows; run_for jumps it
    page = opened(h, "fill-greenhouse")
    h.sent = writes(page)
    page.evaluate("() => { __ext.ok = false; }")
    page.click(HEAD)
    wait_bar(page, "refused")                                                # a refusal: its line, Try again, Close
    assert words(page) == ("The extension couldn't fill it.", "No form showed on the page.")
    assert buttons(page) == ["Try again", "Close"]
    assert page.locator(HEAD).inner_text() == "Fill the form"
    page.click(f"{BAR} [data-bar-button=close]")
    wait_bar(page, None)

    page.evaluate("() => { __ext.silent = true; }")                          # no answer: the 30 s limit
    h.answer("POST", BROWSER, {"ok": True})
    pause(page)                                                              # the limit counts only what run_for moves
    page.click(HEAD)
    wait_bar(page, "opening")
    page.clock.run_for(29_000)
    assert bar(page) == "opening" and bodies(h, "/api/applications/302/browser") == []
    page.clock.run_for(1_500)
    wait_bar(page, "no_answer")
    assert words(page) == ("The extension didn't answer.", "Reload this page and try again.")
    assert buttons(page) == ["Try again", "Close"]
    page.wait_for_function("() => true")
    assert bodies(h, "/api/applications/302/browser") == [{"event": "aborted", "reason": "no_answer"}]
    page.evaluate("() => { __ext.silent = false; __ext.ok = true; __ext.delay = 50; }")
    page.click(f"{BAR} [data-bar-button=try_again]")                         # Try again posts fill once more
    page.clock.run_for(200)
    wait_bar(page, "filled")
    assert len(page.evaluate("__ext.heard")) == 3

    page.evaluate("() => { document.documentElement.dataset.jobagentFiller = '1.7'; }")   # an older extension
    page.click(f"{BAR} [data-bar-button=fill_again]")
    wait_bar(page, "version")
    assert words(page) == ("This page works with extension 1.8, and this browser has 1.7.",
                           "Pull ~/jobagent on your Mac, then click Reload on Chrome's Extensions page and reload this page.")
    assert buttons(page) == ["Close"] and len(page.evaluate("__ext.heard")) == 3   # nothing posted to it
    page.click(f"{BAR} [data-bar-button=close]")
    wait_bar(page, None)


def test_filled_from_the_read_record_next_and_tab_closed_with_no_confirmation(harness):
    h = make(harness)
    extension(h)
    page = opened(h, "fill-filled")
    h.sent = writes(page)
    wait_bar(page, "filled")                                                 # the read's submit.browser filled
    assert words(page) == ("Filled 18 of 22. Now it is yours.",
                           "Left for you: The code Greenhouse emails you; The consent to its privacy notice.")
    h.answer("POST", "/api/applications/{application_id}/sent", {})
    h.answer("GET", ROUTE, fixture="fill-sent")
    page.click(HEAD)                                                         # Record as sent, in the header
    page.wait_for_selector("dialog[data-k=record-ask]")
    still(page)   # its 200 ms entrance clears toasts as it ends
    page.click("dialog[data-k=record-ask] [data-go]")                        # asked first (issue 1011)
    wait_bar(page, "recorded")
    assert [p for m, p, _ in h.sent] == ["/api/applications/302/sent"]
    page.wait_for_selector(f"{HEAD}:has-text('Next: Meridian Rail')")
    page.click(HEAD)                                                         # Next: the next in Tonight's order
    page.wait_for_url("**#/page/309/review")

    h.answer("GET", ROUTE, fixture="went-through")                           # the form's tab closed, no confirmation
    page.evaluate("location.hash = '#/page/305/review'")
    page.wait_for_selector("[data-workspace='305'][data-settled]")
    wait_bar(page, "asked", timeout=12000)
    assert words(page) == ("Did it go through?", "The form's tab closed with no confirmation. "
                           "Check the site or your email for its confirmation.")
    assert buttons(page) == ["It wasn't", "It was sent"]
    h.answer("POST", "/api/applications/{application_id}/submitted", {})
    h.answer("GET", ROUTE, fixture="fill-greenhouse")
    page.click(f"{BAR} [data-bar-button=went_no]")
    wait_bar(page, None)
    assert h.sent[-1] == ("POST", "/api/applications/302/submitted", {"sent": False})


def test_drop_with_why_a_note_and_undo(harness):
    h = make(harness)
    page = opened(h, "fill-greenhouse", "history")
    sent = writes(page)
    page.click("[data-drop]")
    page.click("dialog[data-k=drop] [data-go]")                              # no reason chosen for the user
    page.wait_for_function("() => document.querySelector('dialog[data-k=drop]').textContent.includes('Choose a reason first.')")
    page.select_option("dialog[data-k=drop] select", "page")
    page.fill("dialog[data-k=drop] textarea", "The summary reads thin.")
    h.answer("PUT", "/api/applications/{application_id}/call", {})
    page.click("dialog[data-k=drop] [data-go]")
    toast(page, "Dropped Larkspur Health.")
    assert sent[-1] == ("PUT", "/api/applications/302/call",
                        {"call": "dropped", "reason": "page", "note": "The summary reads thin."})
    h.answer("PATCH", "/api/postings/{posting_id}", {})
    page.click(".toast button:has-text('Undo')")
    toast(page, "Restored Larkspur Health. It is back where it was.")
    assert sent[-1] == ("PATCH", "/api/postings/1202", {"state": "triaged"})


# ------------------------------------------------------------- where the form is

def test_the_form_link_kept_and_its_refusal_with_the_extension(harness):
    h = make(harness)
    extension(h)
    page = opened(h, "fill-greenhouse", "form")
    sent = writes(page)
    where = page.locator("[data-where=extension]")
    assert where.locator("[data-form-link] a").get_attribute("href") == "https://job-boards.greenhouse.io/larkspurhealth/jobs/4410021"
    assert not where.locator("[data-link-box]").is_visible()                 # folded under Use a different link
    where.locator("summary:has-text('Use a different link')").click()
    page.fill("[data-link-box] input", "not a link")
    h.answer("PUT", "/api/applications/{application_id}/form-link", {"detail": "That is not a web link."}, status=422)
    page.click("[data-use-link]")
    page.wait_for_selector("[data-link-box] .error:has-text('That is not a web link.')")
    assert sent[-1] == ("PUT", "/api/applications/302/form-link", {"url": "not a link"})
    page.fill("[data-link-box] input", "https://careers.larkspur.example.com/apply/1202")
    assert page.locator("[data-link-box] .error").count() == 0               # the next key clears it
    h.answer("PUT", "/api/applications/{application_id}/form-link",
             {"link": {"url": "https://careers.larkspur.example.com/apply/1202", "at": "2026-11-29T18:00:00Z"},
              "form_page": {"url": "https://careers.larkspur.example.com/apply/1202", "site": "other"}})
    h.answer("GET", ROUTE, fixture="fill-other")
    page.click("[data-use-link]")
    toast(page, "Kept. Fill the form opens this link.")
    page.wait_for_selector("[data-where] [data-form-link] a[href='https://careers.larkspur.example.com/apply/1202']")
    assert page.locator("details[open] [data-link-box]").count() == 1        # the refresh kept the fold open

    h.answer("GET", ROUTE, fixture="")                                       # no page to open: why, and the box open
    page.evaluate("location.hash = '#/page/303/form'")
    page.wait_for_selector("[data-workspace='303'][data-settled] [data-where]")
    assert "This posting has no link to open." in page.inner_text("[data-where]")
    assert page.locator("[data-where] [data-fill-form]").is_disabled()
    assert page.locator("[data-where] [data-link-box]").is_visible()


def test_a_link_he_keeps_replaces_the_form_the_search_found(harness):
    h = make(harness)
    extension(h, delay=100)
    h.answer("POST", "/api/postings/{posting_id}/application-link",
             {"found": True, "url": "https://job-boards.greenhouse.io/larkspurhealth/jobs/4410021", "source": "search",
              "form": "Greenhouse form: Senior Software Engineer at Larkspur Health", "line": None})
    page = opened(h, "fill-search", "form")
    page.wait_for_selector("[data-where] [data-form-link] a[href='https://job-boards.greenhouse.io/larkspurhealth/jobs/4410021']")
    page.locator("[data-where] summary:has-text('Use a different link')").click()
    page.fill("[data-link-box] input", "https://careers.larkspur.example.com/apply/1202")
    h.answer("PUT", "/api/applications/{application_id}/form-link",
             {"link": {"url": "https://careers.larkspur.example.com/apply/1202", "at": "2026-11-29T18:00:00Z"},
              "form_page": {"url": "https://careers.larkspur.example.com/apply/1202", "site": "other"}})
    h.answer("GET", ROUTE, fixture="fill-other")                             # the read: the user's link is the form
    page.click("[data-use-link]")
    toast(page, "Kept. Fill the form opens this link.")
    page.wait_for_selector("[data-where] [data-form-link] a[href='https://careers.larkspur.example.com/apply/1202']")
    page.click("[data-where] [data-fill-form]")
    wait_bar(page, "another")
    assert page.evaluate("__ext.heard[0].url") == "https://careers.larkspur.example.com/apply/1202"


def test_without_the_extension_the_greenhouse_search_its_line_and_the_paste_box(harness):
    h = make(harness)
    h.page.clock.install()                                                   # time flows; run_for jumps it
    h.answer("POST", "/api/postings/{posting_id}/application-link",
             {"found": False, "url": None, "source": None, "form": None,
              "line": "No Greenhouse form found for this posting. Paste its application link, or send it yourself and record it."})
    page = opened(h, "fill-search", "form")
    page.wait_for_selector("[data-where=server]")
    page.wait_for_selector("[data-where] [data-form-found-line]")
    assert page.inner_text(".rail [data-extension]").startswith("No extension here")
    assert "No Greenhouse form found" in page.inner_text("[data-where]")
    assert page.locator("[data-where] [data-fill-form]").is_disabled()       # disabled until a form is found
    assert h.asked("POST", "/api/postings/{posting_id}/application-link") == 1
    page.fill("[data-link-box] input", "https://job-boards.greenhouse.io/larkspurhealth/jobs/4410021")
    h.answer("POST", "/api/postings/{posting_id}/application-link",
             {"found": True, "url": "https://job-boards.greenhouse.io/larkspurhealth/jobs/4410021", "source": "pasted",
              "form": "Greenhouse form: Senior Software Engineer at Larkspur Health", "line": None})
    page.click("[data-use-link]")
    page.wait_for_selector("[data-where] [data-found] a:has-text('Greenhouse form: Senior Software Engineer at Larkspur Health')")
    assert page.locator("[data-where] [data-fill-form]").is_enabled()
    page.clock.run_for(3_200)                                                # a refresh asks no second search
    page.wait_for_timeout(200)
    assert h.asked("POST", "/api/postings/{posting_id}/application-link") == 2

    page.click(".rail [data-get-extension]")                                 # No extension here: Get it says how
    page.wait_for_selector("dialog.get-extension")
    how = page.inner_text("dialog.get-extension")
    assert "Load unpacked" in how and "~/jobagent/extension" in how and "http://proof.test" in how


def test_read_only_after_sending(harness):
    h = make(harness)
    extension(h)
    page = opened(h, "fill-sent", "form")
    where = page.locator("[data-where=sent]")
    assert where.locator("a").get_attribute("href") == "https://job-boards.greenhouse.io/larkspurhealth/jobs/4410021"
    assert where.locator("button, input, textarea, summary").count() == 0
    assert bar(page) is None
    page.click("[role=tab]:has-text('History')")
    page.wait_for_selector("[data-read-only]")
    assert page.locator("[data-drop]").count() == 0
    page.click("[role=tab]:has-text('Revise')")
    page.wait_for_timeout(200)
    assert page.locator("[data-tab-body=revise] textarea").count() == 0
    assert page.locator(HEAD).inner_text() == "Next: Meridian Rail"


# ------------------------------------------------------------- motion check 6 and widths

@pytest.mark.parametrize("width,theme,reduced", CONFIGS, ids=IDS)
def test_motion_check_6_the_fill_bar(harness, width, theme, reduced):
    h = make(harness, width, theme, reduced=reduced)
    extension(h, delay=700)
    page = opened(h, "fill-greenhouse")
    track = {"bar": BAR}
    frames = motion.record(page, lambda: page.click(HEAD), 600, track)       # opens by expanding, 220 ms
    said = motion.no_jump(frames, "bar", reduced=reduced, prop="h")
    assert frames[0]["tr"]["bar"]["h"] == 0, said
    opening = height(page)
    assert opening > 40
    wait_bar(page, "filled")
    frames = motion.record(page, lambda: None, 300, track)
    if width >= 1100:
        assert {round(f["tr"]["bar"]["h"], 1) for f in frames} == {round(opening, 1)}   # 0.0 px between Opening and Filled
    no_toast(page)
    h.answer("GET", ROUTE, fixture="fill-sent")
    frames = motion.record(page, lambda: motion.until(page, GREEN, ms=6000), 1700, track)   # green 1.2 s, then it collapses
    hs = [f["tr"]["bar"]["h"] for f in frames]
    assert hs[0] > 40 and hs[-1] == 0
    if not reduced:
        motion.no_jump(frames, "bar", reduced=False, prop="h")
    no_toast(page)
    motion.no_lost_focus(page)

