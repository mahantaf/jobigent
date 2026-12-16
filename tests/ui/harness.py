"""
The harness every page issue's browser tests run on (docs/architecture.md §6, Proof, the new interface: The harness;
issue 460).

The session's build (`ui_dist`, tests/ui/conftest.py) opens in Chromium or WebKit at an origin of its own, its files
served straight from the build's folder through Playwright's `page.route`, and every `/api/` request answered from the
fixtures under ui/sample/: a GET whose route has a fixture gets it, `<route>.json`, or the variant `answer` names. A
test sets what any route answers, before and after an action, with `answer`; a request nobody set and no fixture
answers, a request off the origin, or a write the test didn't set, fails the test at teardown (or at `check`), naming
its method and path. A tab the app opens, a posting's job page or its form, gets a blank page from the context, never
the board's (issue 1227). `axe` runs axe-core on the page with one call and fails on any violation. The engine, the width
(1440 or 390 px) and the theme (light or dark, the system's as Playwright emulates it) are one parameter each.

    def test_tonight(harness):
        h = harness("chromium", width=390, theme="dark")
        h.answer("GET", "/api/tonight", fixture="empty")
        h.open("#/tonight")
        h.axe()

The browser is launched once a module and shared by its tests. Fixture names: a route's path past /api/, each / a dot,
as `applications.{application_id}.cost.json`, and a variant after an @, as `activity@empty.json`; a fixture holding
`{"$refusal": {"status": ..., "body": ...}}` answers that refusal.
"""

import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from tests.ui.conftest import UI

ORIGIN = "http://proof.test"
SAMPLE = UI / "sample"
AXE = UI / "node_modules" / "axe-core" / "axe.min.js"
REFUSAL = "$refusal"
ENGINES = ("chromium", "webkit")
WIDTHS = (1440, 390)
THEMES = ("light", "dark")
HEIGHT = {1440: 900, 390: 844}
TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json",
         ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2",
         ".webmanifest": "application/manifest+json"}
NO_WEBKIT = ("WebKit isn't installed on this machine: run step 5 of scripts/server-setup.sh, which installs it for each "
             "checkout's venv (docs/server.md).")


def route_of(name: str) -> str:
    """A fixture's route from its file name: `applications.{application_id}.cost@empty` is
    /api/applications/{application_id}/cost."""
    return "/api/" + name.split("@", 1)[0].replace(".", "/")


def variant_of(name: str) -> str:
    return name.split("@", 1)[1] if "@" in name else ""


def fixtures(folder: Path = SAMPLE) -> dict[str, dict[str, Path]]:
    """Every fixture by its route, then by its variant ("" for the route's own)."""
    found: dict[str, dict[str, Path]] = {}
    for path in sorted(folder.glob("*.json")):
        found.setdefault(route_of(path.stem), {})[variant_of(path.stem)] = path
    return found


def matches(template: str, path: str) -> bool:
    """A concrete path, as /api/applications/12/cost, against a route, as /api/applications/{application_id}/cost."""
    pattern = "".join("[^/]+" if part.startswith("{") else re.escape(part) for part in re.split(r"(\{[a-z_]+\})", template))
    return re.fullmatch(pattern, path) is not None


class Harness:
    """One page of the session's build in one browser context, its /api/ answered from fixtures."""

    def __init__(self, browser, dist: Path, *, width: int = 1440, theme: str = "light", folder: Path = SAMPLE,
                 clock: bool = False):
        if width not in WIDTHS or theme not in THEMES:
            raise ValueError(f"width is one of {WIDTHS} and theme one of {THEMES}")
        self.dist, self.folder = Path(dist), folder
        self.fixtures = fixtures(folder)
        self.answers: dict[tuple[str, str], tuple[int, bytes]] = {}
        self.requests: list[tuple[str, str]] = []           # every request: (method, path with its query)
        self.unexpected: list[str] = []
        self.context = browser.new_context(viewport={"width": width, "height": HEIGHT[width]}, color_scheme=theme)
        self.page = self.context.new_page()
        if clock:
            self.page.clock.install()
        self.page.route("**/*", self._handle)
        # A tab the app opens (a posting's job page, a form) is answered with a blank page, never from the board
        # (issue 1227): the page's own route above answers the app first.
        self.context.route("**/*", lambda route: route.fulfill(status=200, content_type="text/html",
                                                                body="<p>a page off the app</p>"))

    # ------------------------------------------------------------- what the API answers

    def answer(self, method: str, path: str, body=None, *, status: int = 200, fixture: str | None = None) -> None:
        """What `method path` answers from now on: `body` as JSON with `status`, or the named variant of the route's
        fixture. `path` is a route (with {name} parts) or one concrete path."""
        if fixture is not None:
            data = json.loads(self.fixtures[path][fixture].read_text(encoding="utf-8"))
            status, body = self._refusal(data) if isinstance(data, dict) and REFUSAL in data else (200, data)
        self.answers[(method.upper(), path)] = (status, json.dumps(body).encode())

    @staticmethod
    def _refusal(data: dict) -> tuple[int, object]:
        return data[REFUSAL]["status"], data[REFUSAL]["body"]

    def _api(self, method: str, path: str) -> tuple[int, bytes] | None:
        for (m, template), answered in reversed(list(self.answers.items())):
            if m == method and (template == path or matches(template, path)):
                return answered
        if method != "GET":
            return None
        for template, variants in self.fixtures.items():
            if matches(template, path) and "" in variants:
                data = json.loads(variants[""].read_text(encoding="utf-8"))
                status, body = self._refusal(data) if isinstance(data, dict) and REFUSAL in data else (200, data)
                return status, json.dumps(body).encode()
        return None

    def _handle(self, route) -> None:
        request = route.request
        url = urlsplit(request.url)
        method = request.method.upper()
        self.requests.append((method, url.path + (f"?{url.query}" if url.query else "")))
        if f"{url.scheme}://{url.netloc}" != ORIGIN:
            self.unexpected.append(f"{method} {request.url} (off the origin)")
            return route.abort()
        if url.path.startswith("/api/"):
            answered = self._api(method, url.path)
            if answered is None:
                self.unexpected.append(f"{method} {url.path}")
                return route.fulfill(status=599, content_type="application/json", body="{}")
            status, body = answered
            return route.fulfill(status=status, content_type="application/json", body=body)
        if url.path == "/next/" or url.path.startswith("/next/"):
            relative = url.path[len("/next/"):] or "index.html"
            file = (self.dist / relative).resolve()
            if file.is_file() and file.is_relative_to(self.dist.resolve()):
                return route.fulfill(status=200, content_type=TYPES.get(file.suffix, "application/octet-stream"),
                                     body=file.read_bytes())
            return route.fulfill(status=404, body="")
        self.unexpected.append(f"{method} {url.path}")
        return route.fulfill(status=404, body="")

    # ------------------------------------------------------------- the page

    def open(self, address: str = "#/tonight", *, query: str = "", wait: str = "main h1"):
        """The build at /next/, with an optional query (`?sample`) and a hash address, once `wait` shows."""
        self.page.goto(f"{ORIGIN}/next/{query}{address}")
        if wait:
            self.page.wait_for_selector(wait)
        return self.page

    def asked(self, method: str, path: str) -> int:
        """How many times the page asked for `method path` (a route or a concrete path, its query ignored)."""
        return sum(m == method and (p.split("?")[0] == path or matches(path, p.split("?")[0])) for m, p in self.requests)

    def assets(self, prefix: str) -> list[str]:
        """The files under assets/ the page loaded whose names start with `prefix`."""
        return sorted({p.rsplit("/", 1)[-1] for _, p in self.requests
                       if p.startswith("/next/assets/") and p.rsplit("/", 1)[-1].startswith(prefix)})

    def check(self) -> None:
        """Fails naming every request the test didn't expect."""
        if self.unexpected:
            raise AssertionError("requests the test didn't expect: " + "; ".join(self.unexpected))

    def axe(self, context: str = "document") -> None:
        """axe-core on the page, every rule it runs by default; fails on any violation, naming its rule and nodes."""
        # a dialog's fade in ends first: axe reads contrast mid-fade as a fault (a spinner's endless one is left alone).
        # Each is finished, put at the end its own timing declares, rather than waited for on a clock a loaded machine
        # slows (issue 863); the wait then only catches one an ending started.
        self.page.evaluate("""() => { for (const a of document.getAnimations())
            if (a.playState === 'running' && Number.isFinite(a.effect?.getComputedTiming().endTime)) a.finish(); }""")
        self.page.wait_for_function("""document.getAnimations().every(a => a.playState !== 'running'
                                       || a.effect?.getComputedTiming().endTime === Infinity)""")
        if not self.page.evaluate("typeof window.axe !== 'undefined'"):
            self.page.add_script_tag(content=AXE.read_text(encoding="utf-8"))
        result = self.page.evaluate("ctx => window.axe.run(ctx === 'document' ? document : ctx)", context)
        found = [f"{v['id']} ({v['impact']}): {v['help']} at {', '.join(str(n['target']) for n in v['nodes'][:5])}"
                 for v in result["violations"]]
        assert not found, "axe found:\n" + "\n".join(found)

    def close(self) -> None:
        try:
            self.context.close()
        finally:
            self.check()


FRAMES = "n => new Promise(done => { const next = k => k ? requestAnimationFrame(() => next(k - 1)) : done(); next(n); })"


def drawn(page, frames: int = 2) -> None:
    """Waits until the page has drawn `frames` frames: what an event just handled changed is on the page by then. A
    state to wait on, the page's next frames, in place of a sleep on the clock (issue 1109)."""
    page.evaluate(FRAMES, frames)


def open_needs(page) -> None:
    """Tonight's Needs you opened, as his Show does: it starts closed (issue 1085). Nothing when it isn't drawn or is
    open already."""
    toggle = page.locator("[data-section=needs] [data-needs-toggle][aria-expanded=false]")
    if toggle.count():
        toggle.click()
        page.wait_for_selector("[data-section=needs] [data-needs-toggle][aria-expanded=true]")


@pytest.fixture(scope="module")
def browsers():
    """The browsers of one test module, each launched the first time a test asks for it, closed after the module."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        launched = {}

        def launch(kind: str):
            if kind not in launched:
                engine = getattr(p, kind)
                if kind == "webkit" and not Path(engine.executable_path).exists():
                    pytest.skip(NO_WEBKIT)
                launched[kind] = engine.launch()
            return launched[kind]

        yield launch
        for browser in launched.values():
            browser.close()


@pytest.fixture
def harness(browsers, ui_dist):
    """`harness(engine="chromium", width=1440, theme="light", clock=False)`: a Harness on the session's build, closed
    after the test, which then fails on any request it didn't expect."""
    made: list[Harness] = []

    def make(engine: str = "chromium", *, width: int = 1440, theme: str = "light", clock: bool = False) -> Harness:
        h = Harness(browsers(engine), ui_dist, width=width, theme=theme, clock=clock)
        made.append(h)
        return h

    yield make
    failures = []
    for h in made:
        try:
            h.close()
        except AssertionError as e:
            failures.append(str(e))
    if failures:
        pytest.fail("\n".join(failures), pytrace=False)
