"""
Loading the user can see, in a browser (docs/architecture.md §6, Proof, the new interface: The frame, Progress and loading;
docs/console/progress.md; issue 670, gathered here by issue 1109), on the harness (tests/ui/harness.py) with every /api/
reply and every page's code held until the test lets it go. The top bar is seen within 300 ms of the app opening and of
a move to Postings and to Tonight, on a page's code load and on its first read, with no gap between them:
`data-busy="on"`, opacity 1, 3 px, its box inside the viewport, nothing in the frame over it (`elementFromPoint` at its
centre is the bar), and its moving part at least 3:1 against what is under it. While Tonight's grey blocks show, the
spinner and "Loading" stand right of its heading, `role="status"`, 20 px or the stepping dots under reduced motion, and
go when the page lands; every grey block stands at least 1.3:1 from what is under it, at the faintest point of its
pulse. Three configurations that between them hold both themes, all three widths, both engines and reduced motion
(issue 1109): Chromium at 1440 px light, Chromium at 390 px dark with reduced motion, and WebKit at 984 px dark; its scan is in tests/ui/test_scans.py (issue 1227). When the bar starts and how it runs on from a page's code to its first read is checked in jsdom,
ui/test/loading-670.test.ts. Marked slow: they need the build and a browser.
"""

import time

import pytest

from tests.ui import load_retry
from tests.ui.harness import ORIGIN, browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

BAR = ".topprog"
WITHIN_MS = 300
BAR_CONTRAST = 3.0
BLOCK_CONTRAST = 1.3
HEIGHTS = {390: 844, 984: 800, 1440: 900}

CONFIGS = [("chromium", 1440, "light", False), ("chromium", 390, "dark", True), ("webkit", 984, "dark", False)]
IDS = [f"{e}-{w}-{t}{'-reduced' if r else ''}" for e, w, t, r in CONFIGS]

# Every change of the bar's state, with the page's clock, and when the frame first drew; installed before the app runs.
WATCH = """
(() => {
  window.__busy = []; window.__drawn = null; window.__went = null;
  const seen = () => {
    const root = document.getElementById('root');
    if (window.__drawn === null && root && root.children.length) window.__drawn = performance.now();
    const bar = document.querySelector('.topprog');
    const now = bar ? bar.dataset.busy : null;
    const last = window.__busy.length ? window.__busy[window.__busy.length - 1].s : null;
    if (now && now !== last) window.__busy.push({ s: now, t: performance.now() });
  };
  new MutationObserver(seen).observe(document, { subtree: true, childList: true, attributes: true });
  document.addEventListener('click', () => { window.__went = performance.now(); }, true);
})();
"""

# A CSS color as [r, g, b, a] in 0-255, through a canvas, so color-mix and color() read as any other color.
RGBA = """
window.__rgba = (css) => {
  const c = document.createElement('canvas'); c.width = c.height = 1;
  const x = c.getContext('2d'); x.clearRect(0, 0, 1, 1); x.fillStyle = '#000'; x.fillStyle = css; x.fillRect(0, 0, 1, 1);
  const d = x.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3]];
};
window.__under = (el) => {
  for (let e = el; e; e = e.parentElement) {
    const c = __rgba(getComputedStyle(e).backgroundColor);
    if (c[3] > 250) return c;
  }
  return __rgba(getComputedStyle(document.body).backgroundColor);
};
window.__ratio = (a, b) => {
  const lum = (c) => { const v = c.slice(0, 3).map(x => { x /= 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; });
                       return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]; };
  const [p, q] = [lum(a), lum(b)].sort((m, n) => n - m); return (p + 0.05) / (q + 0.05);
};
window.__over = (top, opacity, under) => top.slice(0, 3).map((v, i) => v * opacity + under[i] * (1 - opacity));
"""

SEEN = """() => {
  const bar = document.querySelector('.topprog'); const piece = bar.querySelector('i');
  const r = bar.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2;
  const kept = [bar.style.pointerEvents, piece.style.pointerEvents];
  bar.style.pointerEvents = 'auto'; piece.style.pointerEvents = 'auto';
  const hit = document.elementFromPoint(x, y);
  bar.style.pointerEvents = kept[0]; piece.style.pointerEvents = kept[1];
  bar.style.visibility = 'hidden';
  const below = document.elementFromPoint(x, y);
  bar.style.visibility = '';
  const under = __under(below);
  const color = __rgba(getComputedStyle(piece).backgroundColor);
  const shown = __over(color, (color[3] / 255) * +getComputedStyle(piece).opacity, under);
  return { busy: bar.dataset.busy, opacity: +getComputedStyle(bar).opacity, top: r.top, bottom: r.bottom, left: r.left,
           right: r.right, height: r.height, vw: innerWidth, vh: innerHeight, hit: hit === bar || bar.contains(hit),
           hitWas: hit ? hit.tagName + '.' + hit.className : null, ratio: __ratio(shown, under) };
}"""


class Held:
    """Every /api/ reply and every page's code held until `release` lets its kind go."""

    def __init__(self, page):
        self.page, self.held, self.blocked = page, [], {"api", "code"}
        page.route("**/*", self._hold)

    @staticmethod
    def kind(url: str) -> str | None:
        if "/api/" in url:
            return "api"
        if "/next/assets/page-" in url and url.endswith(".js"):
            return "code"
        return None

    def _hold(self, route):
        kind = self.kind(route.request.url)
        if kind in self.blocked:
            self.held.append((kind, route))
        else:
            route.fallback()

    def block(self, *kinds: str) -> None:
        self.blocked.update(kinds)

    def release(self, *kinds: str) -> None:
        self.blocked.difference_update(kinds)
        going = [r for k, r in self.held if k in kinds]
        self.held = [(k, r) for k, r in self.held if k not in kinds]
        for route in going:
            route.fallback()

    def waiting(self, kind: str, part: str = "") -> bool:
        return any(k == kind and part in r.request.url for k, r in self.held)


def make(harness, engine, width, theme, reduced):
    """A harness on the page's own clock, paused, so "within 300 ms" is 300 ms of the app's timers on any machine."""
    h = harness(engine, width=390 if width == 390 else 1440, theme=theme, clock=True)
    if width == 984:
        h.page.set_viewport_size({"width": width, "height": HEIGHTS[width]})
    if reduced:
        h.page.emulate_media(reduced_motion="reduce")
    h.page.add_init_script(WATCH)
    h.page.add_init_script(RGBA)
    h.page.clock.pause_at(time.time() + 60)
    return h, Held(h.page)


def until(page, test, what: str, timeout: int = 5000) -> None:
    """Waits for `test`, in real time, the page's clock still."""
    for _ in range(timeout // 20):
        if test():
            return
        page.wait_for_timeout(20)
    load_retry.holds(False, f"waited {timeout} ms for {what}")      # a deadline in real time (issue 695)


def settle(page, condition: str, what: str, steps: int = 200) -> None:
    """Runs the page's clock on, 16 ms at a time, until `condition` holds."""
    for _ in range(steps):
        if page.evaluate(condition):
            return
        page.clock.run_for(16)
        page.wait_for_timeout(16)
    load_retry.holds(False, f"the page never reached {what} in {steps} steps")   # each a real 16 ms too (issue 695)


def drawn_on_a_still_clock(page) -> None:
    """The harness's `drawn` for a page whose clock is paused: two frames drawn. The page's own requestAnimationFrame is
    the clock's and never fires while it is paused; Playwright's wait polls once a frame the browser really draws."""
    page.evaluate("() => { window.__frames = 0; }")
    page.wait_for_function("() => ++window.__frames > 2", polling="raf")


def within(page, when: str) -> None:
    """The bar is still off, then on once the page's clock has run 300 ms, and seen."""
    drawn_on_a_still_clock(page)
    assert page.get_attribute(BAR, "data-busy") == "off", f"{when}: the bar was on before any time passed"
    page.clock.run_for(WITHIN_MS)
    drawn_on_a_still_clock(page)
    bar_seen(page, when)


def bar_seen(page, when: str) -> None:
    s = page.evaluate(SEEN)
    where = f"{when}: {s}"
    assert s["busy"] == "on" and s["opacity"] == 1, where
    assert s["height"] == 3, where
    assert s["top"] >= 0 and s["bottom"] <= s["vh"] and s["left"] >= 0 and s["right"] <= s["vw"] and s["right"] > s["left"], where
    assert s["hit"], f"{when}: something covers the bar at its centre: {s['hitWas']}"
    assert s["ratio"] >= BAR_CONTRAST, f"{when}: the bar's moving part is {s['ratio']:.2f}:1 against what is under it"


def states(page, since: int = 0) -> list[str]:
    """The bar's states from the `since`-th change on."""
    return page.evaluate(f"() => window.__busy.slice({since}).map(b => b.s)")


OFF = "document.querySelector('.topprog').dataset.busy === 'off'"


def blocks_seen(page, when: str) -> None:
    """Every grey block at the faintest point of its pulse, against what is under it."""
    page.evaluate("""() => document.getAnimations().forEach(a => {
        if (a.animationName === 'kit-skel') { a.pause(); a.currentTime = 600; } })""")
    ratios = page.evaluate("""() => [...document.querySelectorAll('#view [data-skeleton] .skel')].map(e => {
        const under = __under(e.parentElement); const c = __rgba(getComputedStyle(e).backgroundColor);
        return __ratio(__over(c, (c[3] / 255) * +getComputedStyle(e).opacity, under), under); })""")
    page.evaluate("() => document.getAnimations().forEach(a => { if (a.animationName === 'kit-skel') a.play(); })")
    assert ratios, f"{when}: no grey blocks"
    assert min(ratios) >= BLOCK_CONTRAST, f"{when}: a grey block stands {min(ratios):.2f}:1 from what is under it"


def spinner_seen(page, reduced: bool) -> None:
    s = page.evaluate("""() => {
        const h = document.querySelector('#view h1'); const w = document.querySelector('#view .page-head [role=status]');
        if (!w) return null;
        const spin = w.querySelector('.spin'); const a = h.getBoundingClientRect(), b = w.getBoundingClientRect();
        const sr = spin.getBoundingClientRect(); const cs = getComputedStyle(spin);
        return { text: w.textContent, left: b.left, hRight: a.right, top: b.top, bottom: b.bottom, hTop: a.top, hBottom: a.bottom,
                 width: spin.offsetWidth, height: spin.offsetHeight, anim: cs.animationName, opacity: +getComputedStyle(w).opacity,
                 statuses: document.querySelectorAll("#view [data-skeleton] [role=status]").length }; }""")
    assert s is not None, "no spinner beside the heading while the grey blocks show"
    assert s["text"] == "Loading" and s["statuses"] == 0, s
    assert s["left"] >= s["hRight"] and s["top"] < s["hBottom"] and s["bottom"] > s["hTop"], f"not right of the heading: {s}"
    if reduced:
        assert s["anim"] == "kit-stepdots" and s["height"] == 4, f"not the stepping dots under reduced motion: {s}"
    else:
        assert s["anim"] == "kit-spin" and s["width"] == 20 and s["height"] == 20, f"not the 20 px spinner: {s}"


@pytest.mark.parametrize(("engine", "width", "theme", "reduced"), CONFIGS, ids=IDS)
def test_loading_is_seen(harness, engine, width, theme, reduced):
    h, held = make(harness, engine, width, theme, reduced)
    page = h.page

    # The app opens at Postings: the frame draws at once, with no page in it, and the bar runs while the page's code loads.
    page.goto(f"{ORIGIN}/next/#/postings", wait_until="commit")
    until(page, lambda: held.waiting("code", "page-postings"), "Postings' code to be asked for")
    until(page, lambda: page.evaluate("window.__drawn !== null"), "the frame to draw")
    assert page.evaluate("matchMedia('(prefers-reduced-motion: reduce)').matches") == reduced
    assert page.locator("#view h1").count() == 0
    within(page, "the app opening on Postings, its code loading")
    held.release("code")
    settle(page, "document.querySelector('#view h1')?.textContent === 'Postings'", "Postings")
    bar_seen(page, "Postings drawn, the frame's read still out")
    held.release("api")
    settle(page, OFF, "the bar gone")
    assert states(page) == ["off", "on", "ending", "off"], f"the bar broke off while Postings loaded: {states(page)}"

    # To Tonight: its code, then its first read, the bar on throughout.
    held.block("api", "code")
    since = len(states(page))
    page.click(".tabbar a[data-to='tonight']" if width == 390 else ".rail a[data-to='tonight']")
    until(page, lambda: held.waiting("code", "page-tonight"), "Tonight's code to be asked for")
    within(page, "a move to Tonight, its code loading")
    held.release("code")
    settle(page, "document.querySelector('#view h1')?.textContent === 'Tonight' && "
                 "document.querySelector('#view [data-skeleton]') !== null && "
                 "document.getElementById('view').dataset.phase === 'showing'", "Tonight's grey blocks")
    until(page, lambda: held.waiting("api", "/api/tonight"), "Tonight's read to be asked for")
    bar_seen(page, "Tonight's first read")
    spinner_seen(page, reduced)
    blocks_seen(page, "Tonight's first read")
    heading = page.evaluate_handle("document.querySelector('#view h1')")
    held.release("api")
    settle(page, "document.querySelector('#view [data-page]') !== null", "Tonight's rows")
    assert page.locator("#view [data-skeleton]").count() == 0
    assert page.locator("#view [data-loading]").count() == 0, "the spinner stayed after the page landed"
    assert page.evaluate("h => h === document.querySelector('#view h1')", heading), "the heading was drawn anew"
    settle(page, OFF, "the bar gone")
    assert states(page, since) == ["on", "ending", "off"], \
        f"the bar broke off between Tonight's code and its read: {states(page, since)}"


@pytest.mark.parametrize(("width", "theme"), [(1440, "dark")])
def test_the_app_opening_on_tonight_shows_the_bar_then_the_spinner(harness, width, theme):
    """The first page's code and its read, with no page before it: the frame and the bar, then the heading and
    Loading, the bar unbroken from the one to the other."""
    h, held = make(harness, "chromium", width, theme, False)
    page = h.page
    page.goto(f"{ORIGIN}/next/#/tonight", wait_until="commit")
    until(page, lambda: held.waiting("code", "page-tonight"), "Tonight's code to be asked for")
    until(page, lambda: page.evaluate("window.__drawn !== null"), "the frame to draw")
    within(page, "the app opening on Tonight")
    held.release("code")
    settle(page, "document.querySelector('#view [data-skeleton]') !== null", "Tonight's grey blocks")
    spinner_seen(page, False)
    bar_seen(page, "Tonight's first read")
    held.release("api")
    settle(page, "document.querySelector('#view [data-page]') !== null", "Tonight's rows")
    settle(page, OFF, "the bar gone")
    assert states(page) == ["off", "on", "ending", "off"], f"the bar broke off: {states(page)}"
    assert page.locator("#view [data-loading]").count() == 0
