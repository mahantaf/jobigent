"""
Issue 474: filling on the server, Submit and the live view in a browser (docs/architecture.md §6, Proof, the new
interface: The workspace, The fill bar, The live view; docs/console/workspace.md), on the harness's fixtures
(tests/ui/harness.py) in Chromium at 1440 px and in WebKit at 390 px, one browser a module. The server's fill through
the Ask with its price and its rows in the bar (Filling on the server with no Cancel, Filled on the server with See the
form); Submit's question with its exact text on a machine with no screen, the window on the user's Mac with one, and Open the
filled form with the extension; and every row of the plan's §17.4: the panel at most 1,280 px of page wide, Submit sent
with its page area as the viewport, Send, the keys, a tap scaled to the page, a scroll of four fifths of its height, a
new picture only when the counter moves, queued, filling and live said, the confirmation with Record as sent, Done while
queued and while filling, "Did it go through?", a submit that stopped another way and one parked `no_display`, and a
submit's line with Live view in the bar; the phone's "Fill and watch here"; the page's scans in tests/ui/test_scans.py (issue 1227); nothing sideways; and a
refresh that moves no typed text. Marked slow: they need the build and a browser.
"""

import json
import struct
import zlib

import pytest

from tests.ui.harness import SAMPLE, browsers, harness, still  # noqa: F401 (fixtures)
from tests.ui.test_fill_bar_472 import BAR, HEAD, FAKE, bar, buttons, wait_bar, words
from tests.ui.test_workspace import ROUTE, make, sideways, toast, writes

pytestmark = pytest.mark.slow

LIVE = "/api/applications/{application_id}/live"
PANEL = "[data-live-view]"
LIVE_ASK = ("Fills the form on the server and shows it here, live. Check it, type the code Greenhouse emails, and tap "
            "Submit in it. It stays open for up to 20 minutes, and other jobs wait until you finish.")
LEFT = ["Security code from your email", "I agree to the privacy policy"]


def png(width: int = 64, height: int = 45) -> bytes:
    """An invented picture of the form: a plain grey PNG."""
    raw = b"".join(b"\x00" + b"\xc8\xc8\xc8" * width for _ in range(height))
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


PNG = png()


def live(variant: str = "") -> dict:
    name = f"applications.{{application_id}}.live{'@' + variant if variant else ''}.json"
    return json.loads((SAMPLE / name).read_text(encoding="utf-8"))


def server(harness, width: int = 1440, theme: str = "light", engine: str = "chromium"):
    """A harness whose live view's pictures and the confirmation's are answered, each ask counted."""
    h = make(harness, width, theme, engine=engine)
    h.page.clock.install()                                                   # runs on as ever; passes() moves it ahead
    h.frames, h.shots = [], []

    def frame(route):
        h.frames.append(route.request.url.split("proof.test")[1])
        route.fulfill(status=200, body=PNG, headers={"Content-Type": "image/png", "Cache-Control": "no-store"})

    def shot(route):
        h.shots.append(route.request.url.split("proof.test")[1])
        route.fulfill(status=200, body=PNG, headers={"Content-Type": "image/png"})

    h.page.route("**/api/applications/*/live/frame*", frame)
    h.page.route("**/api/applications/*/screenshot*", shot)
    return h


def opened(h, variant: str, tab: str = "review"):
    h.answer("GET", ROUTE, fixture=variant)
    page = h.open(f"#/page/302/{tab}", wait="[data-workspace][data-settled]")
    still(page)
    h.sent = writes(page)
    return page


def passes(page, ms: int) -> None:
    """`ms` of the page's own clock pass, a quarter second at a time, each timer firing and each answer it asked for
    arriving, with no real wait of that length (issue 1597)."""
    for left in range(ms, 0, -250):
        page.clock.run_for(min(left, 250))
        page.wait_for_timeout(20)


def posts(h, path: str) -> list:
    return [b for m, p, b in h.sent if m == "POST" and p == path]


def shown(page, kind: str, timeout: int = 6000) -> None:
    page.wait_for_function("k => document.querySelector('[data-live-view]')?.dataset.liveView === k", arg=kind,
                           timeout=timeout)


def gone(page) -> None:
    page.wait_for_function("() => !document.querySelector('[data-live-view]')", timeout=4000)


def open_live(page, h) -> dict:
    """Submit in the live view, its question, and Open the live view: the panel, and the body Submit was sent with."""
    h.answer("POST", "/api/applications/{application_id}/submit", {"job_id": 8802})
    page.click(HEAD)
    page.wait_for_selector("dialog[data-k=submit] [data-go]")
    page.click("dialog[data-k=submit] [data-go]")
    page.wait_for_selector(PANEL)
    page.wait_for_function("() => document.querySelector('[data-live-stage]')")
    still(page)
    sent = posts(h, "/api/applications/302/submit")
    assert len(sent) == 1, sent
    return sent[0]


# ------------------------------------------------------------- the server's fill, through the Ask

def test_the_server_s_fill_its_question_and_its_rows(harness):
    h = server(harness)
    page = opened(h, "fill-greenhouse")
    assert page.inner_text(".rail [data-extension]").startswith("No extension here")
    assert page.inner_text(HEAD) == "Fill and watch here"                    # no extension: the server's fill
    page.click(HEAD)
    ask = page.wait_for_selector("dialog[data-k=server-fill]")
    page.wait_for_selector("dialog[data-k=server-fill] [data-figure]")         # its price, before anything is sent
    text = ask.inner_text()
    assert "Fill the form for Platform Engineer" in text and "at Larkspur Health?" in text
    assert "It can't be cancelled once it starts." in text and "Then you open the live view" in text
    assert posts(h, "/api/applications/302/fill") == []
    h.answer("POST", "/api/applications/{application_id}/fill", {"job_id": 8801})
    h.answer("GET", ROUTE, fixture="server-filling")
    page.click("dialog[data-k=server-fill] [data-go]")
    wait_bar(page, "server_filling")                                         # blue: the server works, no Cancel
    sent = posts(h, "/api/applications/302/fill")
    assert len(sent) == 1 and "quoted" in sent[0]
    assert page.locator(f"{BAR} [data-tone=work]").count() == 1
    assert words(page) == ("Filling the form on the server. It can't be cancelled once it starts.",
                           "It stops before Submit. Nothing is sent until you tap Submit yourself.")
    assert buttons(page) == [] and page.get_by_role("button", name="Cancel").count() == 0
    assert page.get_attribute(f"{BAR} [role=progressbar]", "aria-valuenow") is None   # no count off a submit (issue 491)
    assert page.inner_text(HEAD) == "Filling" and page.locator(HEAD).is_disabled()
    assert page.locator(".toast:not(.out)").count() == 0                     # no toast repeats the bar

    before = h.asked("GET", ROUTE)
    h.answer("GET", ROUTE, fixture="server-filled")                          # asked again every 3 s while it runs
    passes(page, 3000)
    wait_bar(page, "server_filled", timeout=6000)
    assert h.asked("GET", ROUTE) > before
    assert page.locator(f"{BAR} [data-tone=yours]").count() == 1               # amber: the user's turn
    assert words(page) == ("Filled on the server. Now it is yours.",
                           "Left for you: Security code from your email; I agree to the privacy policy.")
    assert buttons(page) == ["See the form"]
    assert page.inner_text(HEAD) == "Submit in the live view"
    passes(page, 3500)                                              # nothing moves by itself: no timer
    page.wait_for_timeout(200)
    settled = h.asked("GET", ROUTE)
    passes(page, 3500)
    page.wait_for_timeout(200)
    assert h.asked("GET", ROUTE) == settled
    page.click(f"{BAR} [data-bar-button=see_form]")
    page.wait_for_url("**#/page/302/form")

    h.answer("GET", ROUTE, fixture="fill-greenhouse")                       # Where the form is: the same fill
    page.evaluate("location.hash = '#/page/303/form'")
    page.wait_for_selector("[data-workspace='303'][data-settled] [data-where=server] [data-fill-form]")
    assert page.inner_text("[data-where] [data-fill-form]") == "Fill and watch here"
    page.click("[data-where] [data-fill-form]")
    page.wait_for_selector("dialog[data-k=server-fill]")
    page.keyboard.press("Escape")
    h.check()


# ------------------------------------------------------------- Submit, and the live view's rows (the plan's §17.4)

def test_submit_s_question_and_the_live_view_from_queued_to_the_confirmation(harness):
    h = server(harness)
    page = opened(h, "server-filled")
    h.answer("GET", LIVE, live("queued"))
    page.click(HEAD)                                                         # Submit's question, with no screen
    page.wait_for_selector("dialog[data-k=submit] [data-figure]")
    assert page.inner_text("dialog[data-k=submit] [data-submit-ask]") == LIVE_ASK
    assert page.locator("dialog[data-k=submit] [data-left] li").all_inner_texts() == LEFT
    assert page.inner_text("dialog[data-k=submit] [data-go]") == "Open the live view"
    page.keyboard.press("Escape")
    page.wait_for_selector("dialog[data-k=submit]", state="detached")
    body = open_live(page, h)

    stage = page.locator("[data-live-stage]").bounding_box()                 # Submit sent with the page area
    assert body == {"viewport": {"width": int(stage["width"]), "height": int(stage["height"])}}
    panel = page.locator(".live-panel").bounding_box()
    assert panel["width"] <= 1282 and body["viewport"]["width"] <= 1280
    shown(page, "waiting")
    assert page.inner_text("[data-live-say]") == "Waiting for the worker to finish its current job."
    h.answer("GET", LIVE, live("filling"))
    page.wait_for_function("() => document.querySelector('[data-live-say]')?.textContent === 'Filling the form on the server.'")

    h.answer("GET", LIVE, live())                                            # live: the picture, frame 12
    shown(page, "live")
    page.wait_for_selector("[data-live-img]")
    page.wait_for_function("() => document.querySelector('[data-live-img]').complete")
    asks = h.asked("GET", LIVE)
    passes(page, 1600)                                              # every half second, one picture
    assert h.asked("GET", LIVE) >= asks + 2
    assert h.frames == ["/api/applications/302/live/frame?n=12"]
    assert page.inner_text("[data-live-ends]").startswith("Open until ")
    h.answer("GET", LIVE, {**live(), "frame": 13})                           # the counter moves: a new picture
    page.wait_for_function("() => document.querySelector('[data-live-img]').src.endsWith('n=13')")
    passes(page, 700)
    page.wait_for_timeout(200)
    assert h.frames == ["/api/applications/302/live/frame?n=12", "/api/applications/302/live/frame?n=13"]

    h.answer("POST", "/api/applications/{application_id}/live/input", live())
    img = page.locator("[data-live-img]").bounding_box()                     # a tap, scaled to the page's pixels
    page.mouse.click(img["x"] + img["width"] / 2, img["y"] + img["height"] / 4)
    page.fill("[data-live-text]", "418 266")                                 # Send types into the field last tapped
    passes(page, 1100)                                              # refreshes move no typed text
    page.wait_for_timeout(200)
    assert page.input_value("[data-live-text]") == "418 266"
    page.click("[data-live-send]")
    page.click("[data-live-key=Tab]")
    page.click("[data-live-scroll='1']")                                     # four fifths of the page's 900 px
    page.click("[data-live-scroll='-1']")
    page.wait_for_timeout(300)
    events = posts(h, "/api/applications/302/live/input")
    tap = events[0]
    assert tap["type"] == "tap" and abs(tap["x"] - 640) <= 2 and abs(tap["y"] - 225) <= 2, tap
    assert events[1:] == [{"type": "text", "text": "418 266"}, {"type": "key", "key": "Tab"},
                          {"type": "scroll", "dy": 720}, {"type": "scroll", "dy": -720}]
    assert page.input_value("[data-live-text]") == ""

    h.answer("GET", LIVE, live("confirmed"))                                 # the user tapped Submit: the confirmation
    gone(page)
    page.wait_for_selector("dialog[data-k=confirmed] [data-confirmation]")
    assert h.shots == ["/api/applications/302/screenshot?kind=confirmation"]
    assert page.inner_text("dialog[data-k=confirmed] h2") == "Submitted: Larkspur Health"
    h.answer("POST", "/api/applications/{application_id}/sent", {})
    page.click("dialog[data-k=confirmed] [data-record]")                     # it offers Record as sent
    toast(page, "Recorded as sent.")
    assert set(posts(h, "/api/applications/302/sent")[0]) == {"date"}
    h.check()


def test_done_the_question_and_the_other_endings(harness):
    h = server(harness)
    page = opened(h, "server-filled")
    h.answer("GET", LIVE, live("queued"))
    open_live(page, h)
    shown(page, "waiting")                                                   # Done while queued cancels the submit
    h.answer("POST", "/api/applications/{application_id}/live/end", live("cancelled"))
    page.click("[data-live-done]")
    gone(page)
    toast(page, "Submit cancelled: it never started.")

    h.sent.clear()
    h.answer("GET", LIVE, live("filling"))                                   # Done while filling: nothing was sent
    open_live(page, h)
    page.wait_for_function("() => document.querySelector('[data-live-say]')?.textContent === 'Filling the form on the server.'")
    h.answer("POST", "/api/applications/{application_id}/live/end", live("closed"))
    page.click("[data-live-done]")
    gone(page)
    toast(page, "Ended before the form was shown. Nothing was sent.")
    assert page.locator("[data-layer=dialog]").count() == 0                  # no question

    h.sent.clear()
    h.answer("GET", LIVE, live())                                            # timed out once the user could see it: asked
    open_live(page, h)
    shown(page, "live")
    h.answer("GET", LIVE, live("asked"))
    shown(page, "ask")
    assert page.locator("[data-live-bar], [data-live-done]").count() == 0
    assert "Did it go through?" in page.inner_text(PANEL)
    h.answer("POST", "/api/applications/{application_id}/submitted", {})
    page.click("[data-live-went-no]")
    toast(page, "Kept as filled, not submitted.")
    gone(page)
    assert posts(h, "/api/applications/302/submitted") == [{"sent": False}]

    for variant, line in (("stopped", "The submit stopped before the live view: it is waiting in Needs you."),
                          ("no-display", "Filled on the server before the live view existed. Dismiss this, then submit it again.")):
        h.sent.clear()
        h.answer("GET", LIVE, live(variant))
        open_live(page, h)
        shown(page, "stopped")
        assert page.inner_text("[data-live-say]") == line
        page.click("[data-live-close]")
        gone(page)

    h.answer("GET", ROUTE, fixture="submit-queued")                          # a submit queued: its line, Live view
    page.evaluate("location.hash = '#/page/310/review'")
    page.wait_for_selector("[data-workspace='310'][data-settled]")
    wait_bar(page, "submitting")
    assert words(page) == ("Submit queued", "Live view shows the form as the server has it. You tap Submit in it.")
    assert buttons(page) == ["Live view"]
    h.sent.clear()
    h.answer("GET", LIVE, live("queued"))
    page.click(f"{BAR} [data-bar-button=live_view]")                         # opens the panel again: no second Submit
    shown(page, "waiting")
    page.keyboard.press("Escape")                                            # Esc only closes the panel
    gone(page)
    assert posts(h, "/api/applications/302/submit") == [] and posts(h, "/api/applications/302/live/end") == []

    h.answer("GET", ROUTE, fixture="submit-live")                            # running: the user's turn, still Live view
    page.evaluate("location.hash = '#/page/311/review'")
    page.wait_for_selector("[data-workspace='311'][data-settled]")
    wait_bar(page, "submitting")
    assert page.locator(f"{BAR} [data-tone=yours]").count() == 1
    assert words(page)[0].startswith("The form is open in the live view.") and buttons(page) == ["Live view"]
    assert words(page)[1].startswith("20 of 22 fields filled. ")             # the submit's count (issue 491)
    assert page.get_attribute(f"{BAR} [role=progressbar]", "aria-valuenow") == "20"

    h.answer("GET", ROUTE, fixture="submit-parked")                          # parked: it waits in Needs you
    page.evaluate("location.hash = '#/page/312/review'")
    page.wait_for_selector("[data-workspace='312'][data-settled]")
    wait_bar(page, "submit_parked")
    assert words(page) == ("Submit is waiting in Needs you", "Settle it in Needs you, on Tonight.")
    page.click(f"{BAR} [data-bar-button=close]")
    wait_bar(page, None)
    h.check()


def test_with_a_screen_the_window_on_his_mac_and_with_the_extension_open_the_filled_form(harness):
    h = server(harness)
    page = opened(h, "server-filled-screen")
    assert page.inner_text(HEAD) == "Submit"
    page.click(HEAD)
    page.wait_for_selector("dialog[data-k=submit] [data-figure]")
    assert page.inner_text("dialog[data-k=submit] [data-submit-ask]").startswith("The form opens in a window on your Mac")
    h.answer("POST", "/api/applications/{application_id}/submit", {"job_id": 8802})
    h.answer("GET", ROUTE, fixture="submit-window")
    page.click("dialog[data-k=submit] [data-go]")
    toast(page, "Opening the form on your Mac.")
    assert posts(h, "/api/applications/302/submit") == [{}]
    assert page.locator(PANEL).count() == 0
    wait_bar(page, "window", timeout=6000)
    assert words(page)[0] == "Window open on your Mac" and buttons(page) == []

    h2 = server(harness)                                                     # the extension here: Open the filled form
    h2.page.add_init_script(FAKE % (json.dumps("1.8"), json.dumps(None), 100) + """
        window.addEventListener('message', (event) => {
          const m = event.data;
          if (event.source !== window || !m || m.jobagent !== 'start') return;
          __ext.heard.push(m);
          setTimeout(() => window.postMessage({ jobagent: 'started', application: m.application, ok: true }, location.origin), 100);
        });""")
    page = opened(h2, "server-filled")
    assert page.inner_text(HEAD) == "Open the filled form"
    page.click(HEAD)
    page.wait_for_selector("dialog[data-k=submit] [data-go]")
    assert page.inner_text("dialog[data-k=submit] [data-submit-ask]").startswith("Opens the form in a new tab and fills it there.")
    assert page.locator("dialog[data-k=submit] [data-left] li").all_inner_texts() == LEFT
    assert page.locator("dialog[data-k=submit] [data-figure]").count() == 0   # no model is called there
    page.click("dialog[data-k=submit] [data-go]")
    toast(page, "Opening the form in a new tab.")
    assert page.evaluate("__ext.heard") == [{"jobagent": "start", "application": 302}]
    h.check()
    h2.check()


# ------------------------------------------------------------- the phone, in WebKit at 390 px

def test_on_a_phone_fill_and_watch_here_and_the_live_view_in_webkit(harness):
    h = server(harness, 390, engine="webkit")
    page = opened(h, "fill-greenhouse")
    assert page.inner_text(HEAD) == "Fill and watch here"
    page.click(HEAD)
    page.wait_for_selector("dialog[data-k=server-fill] [data-figure]")
    page.keyboard.press("Escape")
    page.wait_for_selector("dialog[data-k=server-fill]", state="detached")

    h.answer("GET", ROUTE, fixture="server-filled")
    page.evaluate("location.hash = '#/page/320/page'")
    page.wait_for_selector("[data-workspace='320'][data-settled]")
    wait_bar(page, "server_filled")
    h.answer("GET", LIVE, live())
    body = open_live(page, h)
    shown(page, "live")
    page.wait_for_selector("[data-live-img]")
    panel = page.locator(".live-panel").bounding_box()                       # full screen on a phone
    assert panel["x"] == 0 and panel["width"] == 390 and abs(panel["height"] - 844) <= 1
    assert body["viewport"]["width"] <= 390
    assert sideways(page) <= 0
    h.answer("POST", "/api/applications/{application_id}/live/input", live())
    img = page.locator("[data-live-img]").bounding_box()
    page.mouse.click(img["x"] + 10, img["y"] + 10)
    page.fill("[data-live-text]", "ok")
    page.click("[data-live-send]")
    page.wait_for_timeout(300)
    events = posts(h, "/api/applications/302/live/input")
    assert events[0]["type"] == "tap" and events[1] == {"type": "text", "text": "ok"}
    h.answer("GET", LIVE, live("confirmed"))
    gone(page)
    page.wait_for_selector("dialog[data-k=confirmed]")
    h.check()
