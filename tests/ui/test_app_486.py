"""
Issue 486: the new console as an app on the user's phone (docs/architecture.md §6, Proof, the new interface: The installable
app; docs/console/app.md; the plan's §10.1 and §12.8). Without a build: the manifest parses and names what the plan
says, every icon it names exists at the size it claims; index.html holds each tag, the launch screen first in its body
with inline CSS, and no service worker anywhere; create_app serves the manifest and the icons with their types; the
build id covers ui/public/. In a browser, on the harness's fixtures, one browser a module (marked slow): at 390 by 844
with insets of 47 and 34 px no control overlaps an inset and the tabs are 44 px tall, in Chromium and WebKit, and in
landscape no control sits under a side inset; the launch screen in the phone's theme, gone within 400 ms of Tonight
drawing, and giving way to Tonight's loading state when its data is slower, or to the frame and its top bar while
Tonight's code loads (issue 670), never to a blank page; launched cold it opens on Tonight and each
shortcut opens its page; "Can't reach the server. Is Tailscale on?" with Retry; Reload under More; the theme's pick
setting the status bar's color; a link to another site opening in a browsing context of its own; pulling down doing
nothing; and the Install on your phone card, with the page's scans in tests/ui/test_scans.py (issue 1227).
"""

import json
import re
import shutil
import struct
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jobagent import api as api_module
from tests.conftest import CLIENT_OPTIONS
from tests.ui import conftest as building
from tests.ui import load_retry
from tests.ui.conftest import UI
from tests.ui.harness import browsers, harness  # noqa: F401 (fixtures)

PUBLIC = UI / "public"
MANIFEST = PUBLIC / "manifest.webmanifest"
INDEX = UI / "index.html"
NO_SERVER = "Can't reach the server. Is Tailscale on?"
LIGHT_GROUND, DARK_GROUND = "#E3E8EF", "#0F141C"
BAR = {"light": "#F6F8FA", "dark": "#171D28"}


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR", f"{path.name} is no PNG"
    return struct.unpack(">II", data[16:24])


def token(name: str, theme: str = "light") -> str:
    """A color of ui/src/tokens.css: the first block is light, the `data-theme="dark"` block dark."""
    css = (UI / "src" / "tokens.css").read_text(encoding="utf-8")
    block = css if theme == "light" else css[css.index(':root[data-theme="dark"]'):]
    return re.search(rf"{name}:\s*(#[0-9A-Fa-f]{{6}})", block).group(1).upper()


class Tags(HTMLParser):
    """index.html's tags in order, each with its attributes, and the text of each inline <style> and <script>."""

    def __init__(self):
        super().__init__()
        self.tags: list[tuple[str, dict]] = []
        self.inline: dict[str, str] = {"style": "", "script": ""}
        self._in: str | None = None

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        self._in = tag if tag in self.inline else None

    def handle_endtag(self, tag):
        self._in = None

    def handle_data(self, data):
        if self._in:
            self.inline[self._in] += data


def index_tags() -> Tags:
    parsed = Tags()
    parsed.feed(INDEX.read_text(encoding="utf-8"))
    return parsed


def meta(tags: Tags, name: str) -> list[dict]:
    return [a for t, a in tags.tags if t == "meta" and a.get("name") == name]


def link(tags: Tags, rel: str) -> list[dict]:
    return [a for t, a in tags.tags if t == "link" and a.get("rel") == rel]


# ------------------------------------------------------------- the files, no build


def test_the_manifest_parses_and_every_icon_it_names_exists_at_its_size():
    m = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert m["name"] == "Proof for JobAgent" and m["short_name"] == "Proof"
    assert (m["display"], m["orientation"], m["scope"], m["start_url"]) == ("standalone", "portrait", "/", "/next/")
    assert m["background_color"].upper() == token("--ground") == LIGHT_GROUND          # the ground, Android's splash
    assert m["theme_color"].upper() == token("--raised") == BAR["light"]               # the top bar's color
    assert [(s["name"], s["url"]) for s in m["shortcuts"]] == [("Add a posting", "/next/#/tonight?add=posting"),
                                                                ("Notifications", "/next/#/notifications")]
    assert all(s["url"].startswith(m["scope"]) for s in m["shortcuts"]) and m["start_url"].startswith(m["scope"])
    sizes = {}
    for icon in m["icons"]:
        path = MANIFEST.parent / icon["src"]
        assert path.is_file(), icon["src"]
        if icon["type"] == "image/png":
            w, h = png_size(path)
            assert icon["sizes"] == f"{w}x{h}", icon["src"]
            sizes[(w, icon.get("purpose", "any"))] = icon["src"]
        else:
            assert icon["type"] == "image/svg+xml" and icon["sizes"] == "any"
            assert ET.parse(path).getroot().tag.endswith("svg")
    assert {(192, "any"), (512, "any"), (512, "maskable")} <= set(sizes)


def test_the_maskable_icon_keeps_its_mark_inside_the_middle_80_percent():
    """The mark's pixels, those far from the ground color, all sit inside the circle a round mask keeps (radius 40%)."""
    import zlib
    data = (PUBLIC / "icons" / "icon-maskable-512.png").read_bytes()
    w, h = png_size(PUBLIC / "icons" / "icon-maskable-512.png")
    depth, kind = data[24], data[25]
    assert depth == 8 and kind in (2, 6), "an 8-bit RGB or RGBA PNG"
    channels = 3 if kind == 2 else 4
    raw, at = b"", 8
    while at < len(data):
        length, = struct.unpack(">I", data[at:at + 4])
        if data[at + 4:at + 8] == b"IDAT":
            raw += data[at + 8:at + 8 + length]
        at += 12 + length
    rows, stride = zlib.decompress(raw), w * channels
    prev, pixels = bytearray(stride), []
    for y in range(h):
        f, line = rows[y * (stride + 1)], bytearray(rows[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - channels] if i >= channels else 0
            b, c = prev[i], prev[i - channels] if i >= channels else 0
            p = [0, a, b, (a + b) // 2, 0][f] if f != 4 else \
                (a if abs(b - c) <= abs(a - c) and abs(b - c) <= abs(a + b - 2 * c) else b if abs(a - c) <= abs(a + b - 2 * c) else c)
            line[i] = (line[i] + p) & 0xFF
        pixels.append(bytes(line))
        prev = line
    ground = tuple(int(LIGHT_GROUND[i:i + 2], 16) for i in (1, 3, 5))
    far = 0
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            px = pixels[y][x * channels:x * channels + 3]
            if sum(abs(px[i] - ground[i]) for i in range(3)) > 60:
                far += 1
                assert (x - w / 2) ** 2 + (y - h / 2) ** 2 <= (0.4 * w) ** 2, f"mark at {x},{y} outside the safe zone"
    assert far > 1000                                                                   # there is a mark at all


def test_index_html_has_each_tag_and_the_launch_screen_first():
    tags = index_tags()
    assert "viewport-fit=cover" in meta(tags, "viewport")[0]["content"]
    assert [l["href"] for l in link(tags, "manifest")] == ["manifest.webmanifest"]
    colors = {a["media"]: a["content"].upper() for a in meta(tags, "theme-color")}
    assert colors == {"(prefers-color-scheme: light)": BAR["light"], "(prefers-color-scheme: dark)": BAR["dark"]}
    assert BAR["dark"] == token("--raised", "dark")
    assert [a["content"] for a in meta(tags, "apple-mobile-web-app-capable")] == ["yes"]
    assert [a["content"] for a in meta(tags, "mobile-web-app-capable")] == ["yes"]
    assert [a["content"] for a in meta(tags, "apple-mobile-web-app-title")] == ["Proof"]
    assert [a["content"] for a in meta(tags, "apple-mobile-web-app-status-bar-style")] == ["default"]
    (touch,) = link(tags, "apple-touch-icon")
    assert png_size(PUBLIC / touch["href"]) == (180, 180)
    assert (PUBLIC / link(tags, "icon")[0]["href"]).is_file()
    assert not [a for t, a in tags.tags if t == "link" and a.get("rel") == "apple-touch-startup-image"]
    body = [t for t, a in tags.tags[[t for t, _ in tags.tags].index("body") + 1:]]
    first = tags.tags[[t for t, _ in tags.tags].index("body") + 1]
    assert first == ("div", {"id": "boot", "aria-hidden": "true"}) and body[0] == "div"
    assert "#boot" in tags.inline["style"] and "180ms" in tags.inline["style"].replace(" ", "")
    assert LIGHT_GROUND in tags.inline["style"] and DARK_GROUND in tags.inline["style"]   # both themes, inline
    assert "prefers-color-scheme: dark" in tags.inline["style"]


def test_no_service_worker_anywhere():
    for path in [INDEX, *(UI / "src").rglob("*"), *PUBLIC.rglob("*")]:
        if path.is_file() and path.suffix in (".html", ".ts", ".tsx", ".js", ".webmanifest"):
            assert "serviceWorker" not in path.read_text(encoding="utf-8"), path


def test_the_build_id_covers_ui_public(tmp_path):
    ui = tmp_path / "ui"
    (ui / "src").mkdir(parents=True)
    (ui / "public" / "icons").mkdir(parents=True)
    (ui / "index.html").write_text("<!doctype html>\n")
    (ui / "package-lock.json").write_text("{}\n")
    (ui / "src" / "main.tsx").write_text("// main\n")
    (ui / "public" / "icons" / "icon.svg").write_text("<svg/>\n")
    assert building.source_files(ui) == ["index.html", "package-lock.json", "public/icons/icon.svg", "src/main.tsx"]
    before = building.build_id(ui)
    (ui / "public" / "icons" / "icon.svg").write_text("<svg></svg>\n")
    assert building.build_id(ui) != before
    vite = (UI / "vite.config.ts").read_text(encoding="utf-8")
    assert 'filesUnder(join(UI, "public"))' in vite


def test_the_api_serves_the_manifest_and_the_icons_with_their_types(migrated, tmp_path):
    dist = tmp_path / "dist"
    shutil.copytree(PUBLIC, dist)
    shutil.copy(INDEX, dist / "index.html")
    path = tmp_path / "scratch.db"
    shutil.copyfile(migrated, path)
    with TestClient(api_module.create_app(path, ui_dist=dist), **CLIENT_OPTIONS) as client:
        for name, kind in [("manifest.webmanifest", "application/manifest+json"), ("icons/icon-192.png", "image/png"),
                           ("icons/icon-180.png", "image/png"), ("icons/icon-maskable-512.png", "image/png"),
                           ("icons/icon.svg", "image/svg+xml")]:
            r = client.get(f"/next/{name}")
            assert r.status_code == 200 and r.headers["content-type"].split(";")[0] == kind, name
            assert r.headers["cache-control"] == "no-cache" and r.content == (dist / name).read_bytes()


# ------------------------------------------------------------- in a browser

CONTROLS = ('a[href], button, input, select, textarea, summary, [role=button], [role=switch], [role=tab], '
            '[tabindex]:not([tabindex="-1"])')

UNDER = """([sel, bands]) => {
  const out = [];
  for (const el of document.querySelectorAll(sel)) {
    if (el.closest('#boot')) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2 || getComputedStyle(el).visibility === 'hidden') continue;
    for (const b of bands) {
      const x0 = Math.max(r.left, b.left), x1 = Math.min(r.right, b.right);
      const y0 = Math.max(r.top, b.top), y1 = Math.min(r.bottom, b.bottom);
      if (x1 - x0 < 1 || y1 - y0 < 1) continue;
      const hit = document.elementFromPoint((x0 + x1) / 2, (y0 + y1) / 2);
      if (hit && (hit === el || el.contains(hit))) out.push(`${el.tagName} "${el.textContent.trim().slice(0, 30)}" under the ${b.name} inset`);
    }
  }
  return out;
}"""


def insets(page, top=0, right=0, bottom=0, left=0) -> None:
    """The phone's insets, through the frame's four variables, as the plan's §12.8 says a test sets them."""
    page.add_style_tag(content=f":root {{ --inset-top: {top}px !important; --inset-right: {right}px !important; "
                               f"--inset-bottom: {bottom}px !important; --inset-left: {left}px !important; }}")


def under(page, *, top=0, right=0, bottom=0, left=0) -> list[str]:
    w, h = page.evaluate("[window.innerWidth, window.innerHeight]")
    bands = [b for b in [{"name": "top", "left": 0, "right": w, "top": 0, "bottom": top},
                         {"name": "bottom", "left": 0, "right": w, "top": h - bottom, "bottom": h},
                         {"name": "left", "left": 0, "right": left, "top": 0, "bottom": h},
                         {"name": "right", "left": w - right, "right": w, "top": 0, "bottom": h}]
             if b["right"] > b["left"] and b["bottom"] > b["top"]]
    return page.evaluate(UNDER, [CONTROLS, bands])


def rect(page, selector: str) -> dict:
    return page.evaluate("s => { const r = document.querySelector(s).getBoundingClientRect(); "
                         "return {top: r.top, bottom: r.bottom, left: r.left, right: r.right, height: r.height}; }", selector)


def gone(page) -> None:
    page.wait_for_function("document.getElementById('boot') === null")


def sideways(page) -> int:
    return page.evaluate("document.documentElement.scrollWidth - window.innerWidth")


@pytest.mark.slow
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_at_390_by_844_with_insets_no_control_overlaps_an_inset_and_tabs_are_44_px(harness, engine):
    h = harness(engine, width=390)
    page = h.open("#/tonight", wait="#main [data-page]")
    gone(page)
    insets(page, top=47, bottom=34)
    assert under(page, top=47, bottom=34) == []
    top = rect(page, ".topbar")
    assert top["top"] == 0 and top["height"] == 52 + 47                     # its color behind the status bar
    tops = page.evaluate("[...document.querySelectorAll('.topbar a, .topbar button')].map(c => c.getBoundingClientRect().top)")
    assert tops and min(tops) >= 47, tops
    bar = rect(page, ".tabbar")
    assert bar["bottom"] == 844 and bar["height"] - 34 >= 56                # the bar's color under the home indicator
    tabs = page.evaluate("[...document.querySelectorAll('.tabbar a, .tabbar button')].map(t => t.getBoundingClientRect())"
                         ".map(r => [r.height, r.bottom])")
    assert len(tabs) == 5 and all(height >= 44 and bottom <= 844 - 34 for height, bottom in tabs), tabs
    assert page.evaluate("getComputedStyle(document.getElementById('view')).paddingBottom") == "120px"
    # toasts sit above the tab bar; the drawer's header and footer clear both insets
    page.evaluate("""() => {
      const t = document.createElement('div'); t.className = 'toasts'; t.id = 't486';
      t.innerHTML = '<div class="toast">Saved.</div>'; document.body.appendChild(t);
      const d = document.createElement('div'); d.className = 'drawer'; d.id = 'd486';
      d.innerHTML = '<div class="dlg-head"><h2>Posting</h2></div><div class="drawer-body"></div><div class="dlg-foot"><button>Close</button></div>';
      document.body.appendChild(d);
    }""")
    assert rect(page, "#t486")["bottom"] <= bar["top"]
    assert rect(page, "#d486 h2")["top"] >= 47 and rect(page, "#d486 .dlg-foot button")["bottom"] <= 844 - 34
    page.evaluate("document.getElementById('t486').remove(); document.getElementById('d486').remove()")
    # More, a sheet above the tab bar, clear of both insets
    page.click(".tabbar [data-to=more]")
    page.wait_for_selector("dialog.more[open]")
    more = rect(page, "dialog.more")
    assert more["top"] >= 47 and more["bottom"] <= bar["top"]
    assert under(page, top=47, bottom=34) == []
    page.keyboard.press("Escape")
    # landscape: the side insets pad the rail and the page, so nothing sits under the notch
    page.set_viewport_size({"width": 844, "height": 390})
    insets(page, top=0, right=47, bottom=21, left=47)
    page.wait_for_function("document.querySelector('.rail').getBoundingClientRect().width > 100")
    assert under(page, right=47, left=47) == []
    assert sideways(page) <= 0


@pytest.mark.slow
@load_retry.read                                                                  # the 400 ms is a wall-clock reading (issue 695)
def test_the_launch_screen_shows_in_the_phones_theme_and_is_gone_within_400_ms_of_tonight_drawing(harness):
    watch = """
      window.__launch = {};
      new MutationObserver(() => {
        const L = window.__launch, boot = document.getElementById('boot');
        if (boot && L.ground === undefined && document.body) {
          L.ground = getComputedStyle(boot).backgroundColor; L.first = document.body.firstElementChild?.id;
        }
        if (L.drawn === undefined && document.querySelector('#main [data-page]')) L.drawn = performance.now();
        if (L.skeleton === undefined && document.querySelector('#main [data-skeleton]')) L.skeleton = performance.now();
        if (L.frame === undefined && document.querySelector('.frame[data-starting]')) L.frame = performance.now();
        if (L.fading === undefined && boot && boot.classList.contains('gone')) {
          L.fading = performance.now();
          L.fadingOver = document.querySelector('#main [data-page]') ? 'page'
                       : document.querySelector('#main [data-skeleton]') ? 'loading'
                       : document.querySelector('.frame[data-starting]') ? 'frame' : 'blank';   // the frame: issue 670
        }
        if (L.gone === undefined && L.ground !== undefined && !boot) L.gone = performance.now();
      }).observe(document, {childList: true, subtree: true, attributes: true, attributeFilter: ['class']});
    """
    for theme, ground in [("light", "rgb(227, 232, 239)"), ("dark", "rgb(15, 20, 28)")]:
        h = harness(width=390, theme=theme)
        h.page.add_init_script(watch)
        page = h.open("#/tonight", wait="#main [data-page]")
        gone(page)
        L = page.evaluate("window.__launch")
        assert L["first"] == "boot" and L["ground"] == ground, (theme, L)
        load_retry.within(L["gone"] - L["drawn"], high=400, said=f"the launch screen gone after Tonight drew, ms, {L}")
        # on a loaded machine the fixture may land after the 250 ms wait: then it fades over the loading state; and while
        # Tonight's code loads it fades over the frame the router draws, its top bar running (issue 670); never a blank page
        assert L["fadingOver"] == "page" or L["skeleton"] <= L["fading"] or \
            (L["fadingOver"] == "frame" and L["frame"] <= L["fading"]), L
    # Tonight's data slower than the script: the launch screen gives way to its loading state, never a blank page
    h = harness(width=390)
    h.page.add_init_script(watch)
    held = []
    h.page.route("**/api/tonight", lambda route: held.append(route))
    page = h.open("#/tonight", wait="#main [data-skeleton]")
    gone(page)
    L = page.evaluate("window.__launch")
    assert L["fadingOver"] in ("loading", "frame") and "drawn" not in L, L
    assert L[{"loading": "skeleton", "frame": "frame"}[L["fadingOver"]]] <= L["fading"], L
    h.page.unroute("**/api/tonight")
    for route in held:
        route.fallback()
    page.wait_for_selector("#main [data-page]")


@pytest.mark.slow
def test_cold_it_opens_on_tonight_and_each_shortcut_opens_its_page(harness):
    h = harness(width=390)
    page = h.open("", wait="#main h1")                                       # start_url, /next/
    assert page.inner_text("#main h1") == "Tonight" and page.url.endswith("/next/#/tonight")
    page.goto("http://proof.test/next/#/notifications")
    page.wait_for_function("document.querySelector('#main h1')?.textContent === 'Notifications'")
    page.goto("http://proof.test/next/#/tonight?add=posting")
    page.wait_for_function("document.querySelector('#main h1')?.textContent === 'Tonight'")


@pytest.mark.slow
def test_the_server_out_of_reach_says_is_tailscale_on_with_retry(harness):
    h = harness(width=390)
    h.page.route("**/api/tonight", lambda route: route.abort("internetdisconnected"))
    page = h.open("#/tonight", wait="#main [data-page-error]")
    said = page.locator("[data-page-error]")
    assert said.inner_text().startswith(NO_SERVER)
    assert said.locator("button").inner_text() == "Retry"
    assert page.locator(".tabbar").is_visible()                              # the frame still draws
    h.page.unroute("**/api/tonight")
    said.locator("button").click()
    page.wait_for_selector("#main [data-page]")


@pytest.mark.slow
def test_reload_under_more_the_theme_sets_the_status_bar_links_elsewhere_and_no_pull_to_reload(harness):
    h = harness(width=390)
    page = h.open("#/tonight", wait="#main [data-page]")
    gone(page)
    colors = "[...document.querySelectorAll('meta[name=theme-color]')].map(m => m.content.toUpperCase())"
    assert page.evaluate(colors) == [BAR["light"], BAR["dark"]]
    assert page.evaluate("[getComputedStyle(document.documentElement).overscrollBehaviorY, "
                         "getComputedStyle(document.body).overscrollBehaviorY]") == ["none", "none"]
    page.click(".tabbar [data-to=more]")
    page.click("dialog.more button:has-text('Switch to dark theme')")
    page.wait_for_function("document.documentElement.dataset.theme === 'dark'")
    assert page.evaluate(colors) == [BAR["dark"], BAR["dark"]]                 # the user's pick holds over the system's
    page.wait_for_selector("dialog.more[open]")                              # More stays open after the switch
    page.evaluate("window.__before = 1")
    with page.expect_navigation():
        page.click("dialog.more button:has-text('Reload')")
    page.wait_for_selector("#main [data-page]")
    assert page.evaluate("window.__before") is None and page.url.endswith("#/tonight")
    assert page.evaluate(colors) == [BAR["dark"], BAR["dark"]]                 # set before the first paint
    # a link to another site opens in a browsing context of its own; one of Proof's own does not
    page.evaluate("""() => {
      window.__opened = []; window.open = (url, target, features) => { window.__opened.push([url, target, features]); return null; };
      const a = document.createElement('a'); a.href = 'https://jobs.example.com/12'; a.textContent = 'Job page'; a.id = 'away';
      const b = document.createElement('a'); b.href = '#/settings'; b.textContent = 'Settings'; b.id = 'home';
      document.getElementById('view').prepend(a, b);
    }""")
    page.click("#away")
    assert page.evaluate("window.__opened") == [["https://jobs.example.com/12", "_blank", "noopener"]]
    assert page.url.endswith("#/tonight")
    page.click("#home")
    page.wait_for_function("document.querySelector('#main h1')?.textContent === 'Settings'")
    assert page.evaluate("window.__opened.length") == 1


@pytest.mark.slow
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_settings_has_the_install_card_with_the_icon_and_three_steps(harness, theme):
    h = harness(width=390, theme=theme)
    page = h.open("#/settings", wait="[data-install]")
    gone(page)
    card = page.locator("[data-install]")
    assert card.locator("h2").inner_text() == "Install on your phone"
    assert card.locator("ol li").all_inner_texts() == ["On your iPhone, with Tailscale on, open Proof in Safari.",
                                                       "Tap Share.", "Tap Add to Home Screen."]
    page.wait_for_function("document.querySelector('[data-install] img').naturalWidth === 180")
    assert sideways(page) <= 0
    for width in (1024, 1440):
        page.set_viewport_size({"width": width, "height": 800})
        assert sideways(page) <= 0
