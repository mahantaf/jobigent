"""
Issue 461: the new console's frame in a browser (docs/architecture.md §6, Proof, the new interface: The frame), on the
harness's fixtures (tests/ui/harness.py) in Chromium, one browser a module, and drawn in WebKit. The frame at 1440,
1024 and 390 px with nothing scrolling sideways; the spend meter's three forms from a fixture, nothing drawn before the
read lands and the client's sentence when it fails; the reset's words; what runs now; the theme kept across a reload
and the system's followed until the user picks; focus on the heading after a page change; Back's scroll and focus; the
keys list; the skip link; More; motion checks 1 and 14 (tests/ui/motion.py) at 1440 px light, 390 px dark and 1024 px
light with reduced motion; and the page's scans in tests/ui/test_scans.py (issue 1227). Marked slow: they need the build and a browser.
"""

import pytest

from tests.ui import load_retry, motion
from tests.ui.harness import browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

BROKE = "Something broke while loading this. Try again; it is noted."
TALL = "#view { min-height: 3200px; }"                    # a page tall enough to scroll, for the scroll checks
CONFIGS = [(1440, "light", False), (390, "dark", False), (1024, "light", True)]


def at(h, width: int):
    """The harness's page at `width`: 1440 and 390 are the harness's own; 1024 is set on its page."""
    if width == 1024:
        h.page.set_viewport_size({"width": 1024, "height": 768})


def make(harness, width: int = 1440, theme: str = "light", *, reduced: bool = False, engine: str = "chromium"):
    h = harness(engine, width=390 if width == 390 else 1440, theme=theme)
    at(h, width)
    if reduced:
        h.page.emulate_media(reduced_motion="reduce")
    return h


def settled(page, heading: str) -> None:
    """The page `heading` is on screen and its change is over."""
    page.wait_for_function(
        "h => document.querySelector('#view h1')?.textContent === h && document.getElementById('view').dataset.phase === 'showing'",
        arg=heading)


def visible(page, selector: str) -> bool:
    return page.locator(selector).first.is_visible()


def sideways(page) -> int:
    return page.evaluate("document.documentElement.scrollWidth - window.innerWidth")


# ------------------------------------------------------------- the frame at each width


def test_the_frame_at_each_width_with_nothing_sideways(harness):
    h = make(harness)
    page = h.open("#/postings")
    page.wait_for_selector("[data-spend=card] .figure")
    assert visible(page, ".rail") and not visible(page, ".tabbar") and not visible(page, ".topbar")
    assert page.evaluate("document.querySelector('.rail').getBoundingClientRect().width") == 236
    nav = page.locator(".nav a")
    assert nav.all_inner_texts() == ["Tonight", "Postings", "Applications", "Insights", "Activity", "You", "Settings"]
    assert page.locator(".nav a[aria-current=page]").all_inner_texts() == ["Postings"]
    assert visible(page, "[data-spend=card]") and not visible(page, "[data-spend=ring]")
    assert page.inner_text("[data-working]") == "Tailor: Northwind Labs, and 2 in a batch"
    assert page.get_attribute("[data-working] .dot", "class") == "dot busy"
    assert page.locator(".sample-flag").count() == 0                     # not in sample mode
    assert page.inner_text("header .building") == "Proof is being built. Until then, use your console."
    assert sideways(page) <= 0

    page.set_viewport_size({"width": 1024, "height": 768})
    assert page.evaluate("document.querySelector('.rail').getBoundingClientRect().width") == 68
    assert visible(page, "[data-spend=ring]") and not visible(page, "[data-spend=card]")
    assert page.locator(".nav a[aria-current=page]").get_attribute("aria-label") is None
    assert page.locator(".nav a").nth(1).evaluate("a => a.textContent") == "Postings"   # named, though drawn as an icon
    assert sideways(page) <= 0

    page.set_viewport_size({"width": 390, "height": 844})
    assert not visible(page, ".rail") and visible(page, ".tabbar") and visible(page, ".topbar")
    assert page.locator(".tabbar a, .tabbar button").all_inner_texts() == ["Tonight", "Postings", "Applications",
                                                                            "Insights", "More"]
    assert page.locator(".tabbar [aria-current=page]").all_inner_texts() == ["Postings"]
    assert visible(page, "[data-spend=pill]") and page.inner_text("[data-spend=pill]") == "$3.27"
    heading_top = page.evaluate("document.querySelector('#view h1').getBoundingClientRect().top")
    assert heading_top >= 52                                                  # under the top bar, never behind it
    assert sideways(page) <= 0
    for target in page.locator(".tabbar a, .tabbar button, .topbar a").all():
        box = target.bounding_box()
        assert box["height"] >= 40, (target.inner_text(), box)                # targets 40 px at least on a phone


def test_more_holds_the_other_pages_the_theme_and_the_keys(harness):
    h = make(harness, 390)
    page = h.open("#/tonight")
    settled(page, "Tonight")
    page.click(".tabbar [data-to=more]")
    page.wait_for_selector("dialog.more[open]")
    assert page.locator("dialog.more nav a").all_inner_texts() == ["Activity", "You", "Settings", "Notifications"]
    assert page.locator("dialog.more button.more-item").all_inner_texts() == ["Switch to dark theme", "Keyboard shortcuts",
                                                                          "Reload"]
    assert page.inner_text("dialog.more .more-working") == "Tailor: Northwind Labs, and 2 in a batch"
    page.click("dialog.more a[data-to=settings]")
    settled(page, "Settings")
    assert page.locator("dialog.more[open]").count() == 0
    assert motion.no_lost_focus(page, "H1")
    assert page.get_attribute(".tabbar [data-to=more]", "aria-current") == "page"    # Settings is under More
    page.click(".tabbar [data-to=more]")
    page.click("dialog.more button:has-text('Keyboard shortcuts')")
    page.wait_for_selector("dialog.keys-list[open]")
    assert page.locator("dialog.more[open]").count() == 0


def test_the_sample_badge_sits_beside_the_wordmark_in_sample_mode(harness):
    h = make(harness)
    page = h.open("#/tonight", query="?sample")
    page.wait_for_selector("[data-spend=card] .figure")
    badge = page.locator(".rail-brand .sample-flag")
    assert badge.inner_text() == "Sample data" and badge.is_visible()
    assert page.inner_text("[data-spend=card] .amount") == "$3.27 of $10.00"           # from the fixture, nothing sent
    assert all(not path.startswith("/api/") for _, path in h.requests)
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.locator(".topbar .sample-flag").is_visible()


# ------------------------------------------------------------- the spend meter


def test_the_meter_shows_nothing_before_its_read_lands_then_its_three_forms(harness):
    h = make(harness)
    held = []
    h.page.route("**/api/activity", lambda route: held.append(route))            # over the harness's own answer
    page = h.open("#/tonight")
    page.wait_for_function("document.querySelector('[data-spend=card]') !== null")
    page.wait_for_timeout(300)
    assert held, "the frame never asked GET /api/activity"
    for form in ("card", "ring", "pill"):
        said = page.evaluate(f"document.querySelector('[data-spend={form}]').textContent")
        assert said == "", (form, said)                                           # no number, never a 0 first
    assert page.locator(".figure").count() == 0 and page.inner_text("[data-working]") == ""
    assert page.get_attribute("[data-spend=card]", "aria-busy") == "true"
    held[0].fallback()                                                            # the read lands
    page.wait_for_selector("[data-spend=card] .figure")
    card = page.locator("[data-spend=card]")
    assert card.get_attribute("href") == "#/activity"
    assert page.inner_text("[data-spend=card] .amount") == "$3.27 of $10.00"
    assert page.get_attribute("[data-spend=card] .meter", "class") == "meter"
    assert page.evaluate("getComputedStyle(document.querySelector('[data-spend=card] .meter > i')).width") == "33%" \
        or page.evaluate("document.querySelector('[data-spend=card] .meter > i').style.getPropertyValue('--v')") == "33%"
    local = page.evaluate("new Date('2026-11-24T00:00:00Z').toLocaleTimeString('en-US', {hour: 'numeric', minute: '2-digit'})")
    reset = f"The day starts at 00:00 UTC, which is {local} for you."
    assert page.inner_text("[data-spend=reset]") == reset                         # the hour worked out in the browser
    assert page.locator("[data-spend=overdraft]").count() == 0                    # no overdraft today
    page.set_viewport_size({"width": 1024, "height": 768})
    ring = page.locator("[data-spend=ring]")
    assert ring.inner_text() == "$3.27" and ring.get_attribute("aria-label") == f"Spent today: $3.27 of $10.00. {reset}"
    assert ring.get_attribute("style") == "--v: 33;"
    page.set_viewport_size({"width": 390, "height": 844})
    pill = page.locator("[data-spend=pill]")
    assert pill.inner_text() == "$3.27" and pill.get_attribute("aria-label") == f"Spent today: $3.27 of $10.00. {reset}"


def test_the_meter_near_its_limit_its_overdraft_and_a_paused_worker(harness):
    h = make(harness)
    h.answer("GET", "/api/activity", fixture="limit")
    page = h.open("#/tonight")
    page.wait_for_selector("[data-spend=card] .figure")
    assert page.inner_text("[data-spend=card] .amount") == "$8.62 of $10.00"
    assert page.get_attribute("[data-spend=card] .meter", "class") == "meter warn"
    assert page.inner_text("[data-spend=overdraft]") == "Plus $3.00 for what you start yourself."
    paused = page.evaluate("'Paused until ' + new Date('2026-11-24T05:00:00Z').toLocaleTimeString('en-US', {hour: 'numeric', minute: '2-digit'}) + '.'")
    assert page.inner_text("[data-working]") == paused
    assert page.get_attribute("[data-working] .dot", "class") == "dot off"
    page.set_viewport_size({"width": 1024, "height": 768})
    assert "warn" in page.get_attribute("[data-spend=ring]", "class")
    assert "Plus $3.00 for what you start yourself." in page.get_attribute("[data-spend=ring]", "aria-label")


def test_a_read_that_fails_says_so_in_the_meters_place_and_the_worker_line_says_why_nothing_runs(harness):
    h = make(harness)
    h.answer("GET", "/api/activity", fixture="error")
    page = h.open("#/tonight")
    page.wait_for_function("document.querySelector('[data-spend=card]')?.textContent !== ''")
    assert page.inner_text("[data-spend=card]") == BROKE
    assert page.locator(".figure").count() == 0
    h.answer("GET", "/api/activity", fixture="stopped")
    page.evaluate("window.dispatchEvent(new Event('visibilitychange'))")         # the next ask: the tab shown again
    page.wait_for_selector("[data-spend=card] .figure")
    assert page.inner_text("[data-working]") == "Nothing runs: the worker is stopped."
    h.answer("GET", "/api/activity", fixture="empty")
    page.evaluate("window.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_function("document.querySelector('[data-working]').textContent === 'Nothing is running.'")
    assert page.inner_text("[data-spend=card] .amount") == "$0.00 of $10.00"
    flashed = page.evaluate("document.querySelector('[data-spend=card] .figure').className")
    assert flashed == "figure fl"                                                 # a figure that changed flashes once
    assert h.asked("GET", "/api/activity") == 3


# ------------------------------------------------------------- the theme


def test_the_theme_follows_the_system_until_he_picks_and_is_kept_across_a_reload(harness):
    h = make(harness, theme="dark")
    page = h.open("#/tonight")
    ground = "getComputedStyle(document.body).backgroundColor"
    assert page.evaluate(ground) == "rgb(15, 20, 28)"
    page.emulate_media(color_scheme="light")                                     # the system changes: so does Proof
    page.wait_for_function(f"{ground} === 'rgb(227, 232, 239)'")
    page.wait_for_function("document.querySelector('[data-theme-switch]').ariaLabel === 'Switch to dark theme'")
    page.click("[data-theme-switch]")
    page.wait_for_function(f"{ground} === 'rgb(15, 20, 28)'")
    assert page.get_attribute("html", "data-theme") == "dark"
    assert page.evaluate("localStorage.getItem('proof-theme')") == "dark"
    assert page.get_attribute("[data-theme-switch]", "aria-label") == "Switch to light theme"
    page.reload()
    page.wait_for_selector("main h1")
    assert page.get_attribute("html", "data-theme") == "dark" and page.evaluate(ground) == "rgb(15, 20, 28)"
    page.emulate_media(color_scheme="light")                                     # the user's pick holds over the system's
    page.wait_for_timeout(100)
    assert page.evaluate(ground) == "rgb(15, 20, 28)"


def test_a_browser_that_refuses_storage_still_switches_the_theme(harness):
    h = make(harness)
    h.page.add_init_script("Object.defineProperty(window, 'localStorage', { get() { throw new Error('denied'); } });")
    page = h.open("#/tonight")
    page.click("[data-theme-switch]")
    page.wait_for_function("document.documentElement.dataset.theme === 'dark'")


# ------------------------------------------------------------- page changes, Back, the keys, the skip link


def test_a_page_change_focuses_the_heading_and_back_restores_scroll_and_focus(harness):
    h = make(harness)
    page = h.open("#/nowhere")
    page.add_style_tag(content=TALL)
    settled(page, "No such page.")
    page.evaluate("""() => { window.__flashed = []; const animate = HTMLElement.prototype.animate;
        HTMLElement.prototype.animate = function (...a) { window.__flashed.push(this.textContent); return animate.apply(this, a); }; }""")
    link = page.locator("main a", has_text="Open Tonight")
    link.focus()                                                                  # then scrolled: focus scrolls
    page.evaluate("window.scrollTo(0, 600)")
    page.keyboard.press("Enter")
    settled(page, "Tonight")
    assert page.evaluate("scrollY") == 0 and motion.focused(page) == "H1:Tonight"
    page.go_back()                                                                # the browser's Back
    settled(page, "No such page.")
    assert page.url.endswith("#/nowhere")
    motion.no_lost_scroll(600, page.evaluate("scrollY"))
    assert motion.focused(page) == "A:Open Tonight"                               # the control the user left from
    assert "Open Tonight" in page.evaluate("window.__flashed")                    # flashed once
    page.go_forward()
    settled(page, "Tonight")
    assert motion.focused(page) == "H1:Tonight"

    page.evaluate("window.scrollTo(0, 500)")                                      # left from the rail
    page.click(".rail a[data-to=postings]")
    settled(page, "Postings")
    assert page.evaluate("scrollY") == 0 and motion.focused(page) == "H1:Postings"
    page.go_back()
    settled(page, "Tonight")
    motion.no_lost_scroll(500, page.evaluate("scrollY"))
    assert motion.focused(page) == "A:Postings"

    page.click(".rail a[data-to=tonight]")                                       # its own page: to the top, no change
    page.wait_for_timeout(150)
    assert page.evaluate("scrollY") == 0 and motion.focused(page) == "H1:Tonight"
    page.reload()                                                                 # a reload reopens the same address
    settled(page, "Tonight")
    assert page.url.endswith("#/tonight")


def test_the_skip_link_and_the_keys_list(harness):
    h = make(harness)
    page = h.open("#/applications")
    settled(page, "Applications")
    page.keyboard.press("Tab")
    skip = page.locator("a.skip")
    assert motion.focused(page) == "A:Skip to the page" and skip.bounding_box()["width"] > 40   # shown when focused
    page.keyboard.press("Enter")
    assert motion.focused(page) == "H1:Applications"
    page.keyboard.press("?")
    page.wait_for_selector("dialog.keys-list[open]")
    keys = page.locator("dialog.keys-list .keys > div").all_inner_texts()
    assert keys[0].split() == ["?", "This", "list"]
    said = page.inner_text("dialog.keys-list")
    assert "Single keys are off while you type in a field." in said
    assert "Text set in the serif face is quoted from a document" in said           # the serif rule, said once
    assert "Newsreader" in page.evaluate("getComputedStyle(document.querySelector('dialog.keys-list .quote')).fontFamily")
    page.keyboard.press("Escape")
    page.wait_for_selector("dialog.keys-list:not([open])", state="attached")
    assert motion.focused(page) == "H1:Applications"                               # back to where the user was
    page.evaluate("""() => { const i = document.createElement('input'); i.id = 'typed'; i.setAttribute('aria-label', 'typed');
        document.querySelector('main').append(i); i.focus(); }""")
    page.keyboard.type("?")
    page.wait_for_timeout(100)
    assert page.locator("dialog.keys-list[open]").count() == 0 and page.input_value("#typed") == "?"
    page.click("[aria-label='Keyboard shortcuts']")
    page.wait_for_selector("dialog.keys-list[open]")
    page.click("dialog.keys-list button:has-text('Close')")
    page.wait_for_selector("dialog.keys-list:not([open])", state="attached")


# ------------------------------------------------------------- the motion checks: moments 1 and 14


@pytest.mark.parametrize(("width", "theme", "reduced"), CONFIGS, ids=["1440-light", "390-dark", "1024-light-reduced"])
@load_retry.read                                                                  # the frames are wall-clock readings (issue 695)
def test_motion_checks_1_and_14(harness, width, theme, reduced):
    h = make(harness, width, theme, reduced=reduced)
    page = h.open("#/tonight")
    motion.install(page)
    page.add_style_tag(content=TALL)
    settled(page, "Tonight")
    assert page.evaluate("matchMedia('(prefers-reduced-motion: reduce)').matches") == reduced

    # 1. page to page, from a scrolled position
    page.evaluate("window.scrollTo(0, 500)")
    page.wait_for_timeout(100)
    bar = ".tabbar" if width <= 760 else ".rail"
    frames = motion.record(page, lambda: page.click(f"{bar} a[data-to=postings]"), 520)
    load_retry.no_ghost(frames, "Postings", reduced=reduced)
    motion.no_lost_focus(page, "H1:Postings")
    assert page.evaluate("scrollY") == 0
    page.go_back()
    settled(page, "Tonight")
    motion.no_lost_scroll(500, page.evaluate("scrollY"))
    motion.no_lost_focus(page, "A:Postings")

    # 14. the theme: a cross-fade, and nothing changes place
    track = {"h1": "#view h1", "bar": bar}
    if width <= 760:
        page.click(".tabbar [data-to=more]")
        page.wait_for_selector("dialog.more[open]")
        switch = "dialog.more button.more-item >> nth=0"
    else:
        switch = "[data-theme-switch]"
    before = page.evaluate("getComputedStyle(document.body).backgroundColor")
    box = page.evaluate("JSON.stringify(document.querySelector('#view h1').getBoundingClientRect())")
    frames = motion.record(page, lambda: page.click(switch), 350, track)
    motion.still(frames, "h1")
    motion.still(frames, "bar")
    assert page.evaluate("JSON.stringify(document.querySelector('#view h1').getBoundingClientRect())") == box
    assert page.evaluate("getComputedStyle(document.body).backgroundColor") != before
    motion.no_lost_focus(page, "BUTTON")


# ------------------------------------------------------------- WebKit


@pytest.mark.parametrize("width", [1440, 390])
def test_the_frame_draws_in_webkit(harness, width):
    h = make(harness, width, engine="webkit")
    page = h.open("#/tonight")
    page.wait_for_selector("[data-spend=card] .figure" if width > 760 else "[data-spend=pill] .figure")
    assert visible(page, ".rail") == (width > 760) and visible(page, ".tabbar") == (width <= 760)
    assert sideways(page) <= 0
    bar = ".tabbar" if width <= 760 else ".rail"
    page.click(f"{bar} a[data-to=applications]")
    settled(page, "Applications")
    assert motion.focused(page) == "H1:Applications"
    page.go_back()
    settled(page, "Tonight")
    assert motion.focused(page) == "A:Applications"                               # WebKit doesn't focus a clicked link
