"""
The frame and Proof's ground in a browser (docs/architecture.md §6, Proof, the new interface: The routes, Sample data,
The harness, The frame; issues 330 and 460, gathered here by issue 1109), one browser an engine a module. On the
harness's fixtures (tests/ui/harness.py): each address of the plan's links opens its page and loads its page's chunk
only when it opens; `#/` opens Tonight; an unknown address says "No such page." with a link to Tonight; the
extension's `/#posting=12` becomes `#/postings/12`; a reload keeps the address and Back and Forward move between
addresses; sample mode holds only with `?sample`, and without it no fixture is read; the tokens and fonts reach the
page; the frame's scans are in tests/ui/test_scans.py (issue 1227); and the harness answers what a test sets and fails on a request it didn't expect and on an axe violation. On
create_app over a scratch database, through Playwright's page.route at an origin of its own: /next/ shows its one line
above the page and makes no request off its own origin, in Chromium and in WebKit, and "A new version is ready." with
its Reload once GET /api/meta answers another build. When the page asks GET /api/meta and what turns the line on is
checked in jsdom, ui/test/frame.test.ts. Marked slow: they need the build and a browser.
"""

import json
import shutil

import pytest
from fastapi.testclient import TestClient

from jobagent import api as api_module
from tests.conftest import CLIENT_OPTIONS
from tests.ui.harness import ORIGIN, Harness, browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

LINE = "Proof is being built. Until then, use your console."
READY = "A new version is ready."

# the workspace is headed by its job title (issue 1460)
WORKSPACE = "Platform Engineer, Developer Experience and Internal Tooling for the Clinical Data Group"
ADDRESSES = [("#/tonight", "Tonight", "tonight"), ("#/postings", "Postings", "postings"),
             ("#/postings/12", "Postings", "postings"), ("#/applications", "Applications", "applications"),
             ("#/page/7/form", WORKSPACE, "workspace"), ("#/insights/funnel", "Insights", "insights"),
             ("#/activity", "Activity", "activity"), ("#/notifications", "Notifications", "notifications"),
             ("#/you", "You", "you"), ("#/settings", "Settings", "settings")]


def go(page, address: str, heading: str) -> None:
    page.evaluate("address => { window.location.hash = address; }", address)
    page.wait_for_function("heading => document.querySelector('main h1')?.textContent === heading", arg=heading)


def heading(page) -> str:
    return page.inner_text("main h1")


def test_each_address_opens_its_placeholder_and_its_chunk_loads_when_it_opens(harness):
    h = harness()
    h.answer("GET", "/api/applications/{application_id}/resume", {"detail": "No page."}, status=404)   # the workspace's PDF
    page = h.open("")
    assert heading(page) == "Tonight" and page.url.endswith("/next/#/tonight")          # no address: Tonight
    assert [name.split("-")[1] for name in h.assets("page-")] == ["tonight"]            # no other page's chunk
    for address, title, folder in ADDRESSES:
        go(page, address, title)
        assert page.url.endswith(address) and page.title() == "Proof"
        assert any(name.startswith(f"page-{folder}-") for name in h.assets("page-")), (address, h.assets("page-"))
    go(page, "#/", "Tonight")
    assert page.url.endswith("#/tonight")
    go(page, "#/nowhere/at/all", "No such page.")
    link = page.locator("main a")
    assert link.inner_text() == "Open Tonight" and link.get_attribute("href") == "#/tonight"
    link.click()
    page.wait_for_function("document.querySelector('main h1')?.textContent === 'Tonight'")
    assert page.inner_text("header .building") == "Proof is being built. Until then, use your console."
    assert not h.asked("GET", "/api/meta") and not h.assets("sample-")                  # a page asks nothing as it loads


def test_the_extensions_link_a_reload_and_back_and_forward(harness):
    h = harness()
    page = h.open("#posting=12")
    assert heading(page) == "Postings" and page.url.endswith("/next/#/postings/12")
    go(page, "#/activity", "Activity")
    page.reload()
    page.wait_for_selector("main h1")
    assert heading(page) == "Activity" and page.url.endswith("#/activity")
    page.go_back()
    page.wait_for_function("document.querySelector('main h1')?.textContent === 'Postings'")
    assert page.url.endswith("#/postings/12")
    page.go_forward()
    page.wait_for_function("document.querySelector('main h1')?.textContent === 'Activity'")
    assert page.url.endswith("#/activity")


def test_sample_mode_holds_only_with_sample(harness):
    live = harness(clock=True)
    page = live.open("#/tonight")
    assert page.get_attribute("html", "data-sample") is None
    with page.expect_response(f"{ORIGIN}/api/meta"):                    # the minute's ask, its answer waited for
        page.clock.run_for(60_000)
    assert live.asked("GET", "/api/meta") == 1 and live.assets("sample-") == []          # the API, never a fixture

    sample = harness(clock=True)
    page = sample.open("#/tonight", query="?sample")
    assert page.get_attribute("html", "data-sample") == ""
    with page.expect_response(lambda r: "/next/assets/sample-meta-" in r.url):           # its fixture, as a chunk
        page.clock.run_for(60_000)
    assert sample.asked("GET", "/api/meta") == 0 and sample.assets("sample-meta-")      # its fixture, nothing sent
    assert all(not path.startswith("/api/") for _, path in sample.requests)


def test_the_tokens_and_fonts_reach_the_page(harness):
    h = harness(theme="dark")
    page = h.open("#/tonight")
    ground = page.evaluate("getComputedStyle(document.body).backgroundColor")
    assert ground == "rgb(15, 20, 28)"                                                  # --ground in dark
    page.evaluate("document.documentElement.dataset.theme = 'light'")
    assert page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(227, 232, 239)"
    assert page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--m').trim()") == "1"
    page.emulate_media(reduced_motion="reduce")
    assert page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--m').trim()") == "0"
    page.evaluate("document.fonts.ready")
    assert page.evaluate("document.fonts.check('15px \"Instrument Sans\"')")
    assert h.assets("InstrumentSans-latin-")


def test_the_harness_answers_what_a_test_sets_before_and_after_an_action(harness):
    h = harness()
    page = h.open("#/tonight")
    status = "path => fetch(path).then(async r => [r.status, await r.json()])"
    assert page.evaluate(status, "/api/alarms")[1][0]["kind"] == "empty_board"           # the route's own fixture
    h.answer("GET", "/api/alarms", fixture="empty")
    assert page.evaluate(status, "/api/alarms") == [200, []]
    h.answer("POST", "/api/postings/{posting_id}/archive", {"archived": True})
    assert page.evaluate("p => fetch(p, {method: 'POST'}).then(r => r.json())", "/api/postings/4/archive") == {"archived": True}
    h.answer("GET", "/api/alarms", [{"kind": "after"}])
    assert page.evaluate(status, "/api/alarms") == [200, [{"kind": "after"}]]
    assert page.evaluate(status, "/api/activity")[0] == 200 and page.evaluate(status, "/api/tonight")[0] == 200
    h.answer("GET", "/api/tonight", {"detail": "Not Found"}, status=404)
    assert page.evaluate(status, "/api/tonight") == [404, {"detail": "Not Found"}]
    assert h.asked("POST", "/api/postings/{posting_id}/archive") == 1


def test_the_harness_fails_on_a_request_it_didnt_expect_and_on_an_axe_violation(browsers, ui_dist):
    h = Harness(browsers("chromium"), ui_dist)
    try:
        page = h.open("#/tonight")
        h.check()
        page.evaluate("""() => Promise.all([fetch('/api/postings/3/archive', {method: 'POST'}), fetch('/api/nowhere'),
                                            fetch('https://elsewhere.example/x')].map(f => f.catch(() => {})))""")
        with pytest.raises(AssertionError) as failed:
            h.check()
        said = str(failed.value)
        assert "POST /api/postings/3/archive" in said and "GET /api/nowhere" in said and "elsewhere.example" in said
        h.unexpected.clear()
        h.axe()
        page.evaluate("document.querySelector('main').append(document.createElement('button'))")
        with pytest.raises(AssertionError, match="button-name"):
            h.axe()
    finally:
        h.unexpected.clear()
        h.close()


# ------------------------------------------------------------- /next/ from create_app, and the build's line


@pytest.fixture
def proof(ui_dist, migrated, tmp_path):
    path = tmp_path / "scratch.db"
    shutil.copyfile(migrated, path)
    with TestClient(api_module.create_app(path, ui_dist=ui_dist), **CLIENT_OPTIONS) as client:
        yield client


class Site:
    """Every request the page makes: its own origin's go to the app through the TestClient, anything else is aborted
    and kept in `requests`. `meta`, when set, is GET /api/meta's answer instead of the app's."""

    def __init__(self, client):
        self.client, self.requests, self.meta = client, [], None

    def handle(self, route):
        url = route.request.url
        self.requests.append(url)
        if not url.startswith(ORIGIN + "/"):
            return route.abort()
        path = url[len(ORIGIN):]
        if path == "/api/meta" and self.meta is not None:
            return route.fulfill(status=200, content_type="application/json", body=json.dumps(self.meta))
        r = self.client.get(path, follow_redirects=False)
        headers = {k: v for k, v in r.headers.items() if k.lower() not in ("content-length", "content-encoding")}
        return route.fulfill(status=r.status_code, headers=headers, body=r.content)

    def asked_meta(self):
        return sum(url == f"{ORIGIN}/api/meta" for url in self.requests)


def open_page(engine, site):
    """The page loaded in a context of its own on the module's browser of `engine` (one browser a module, issue 1109)."""
    page = engine.new_context().new_page()
    page.route("**/*", site.handle)
    page.goto(f"{ORIGIN}/next/")
    page.wait_for_selector("main h1")
    return page


def ready(page) -> bool:
    return page.locator(".new-version").count() == 1


@pytest.mark.parametrize("kind", ["chromium", "webkit"])
def test_next_shows_the_line_and_asks_only_its_own_origin(browsers, proof, kind):
    site = Site(proof)
    page = open_page(browsers(kind), site)
    assert page.inner_text("header .building") == LINE and page.title() == "Proof"
    assert page.get_attribute(".building a", "href") == "/" and page.inner_text(".building a") == "your console"
    assert page.inner_text("main h1") == "Tonight"
    with page.expect_response(f"{ORIGIN}/api/meta"):                    # asked on focus, its answer waited for
        page.evaluate("window.dispatchEvent(new Event('focus'))")
    assert site.asked_meta() == 1 and not ready(page)
    assert site.requests and all(url.startswith(ORIGIN + "/") for url in site.requests), site.requests


def test_another_build_on_focus_shows_the_line_and_reload_reloads(browsers, proof):
    site = Site(proof)
    page = open_page(browsers("chromium"), site)
    site.meta = {"build": "000000000000", "screen": True}
    page.evaluate("window.__kept = true; window.dispatchEvent(new Event('focus'))")
    page.wait_for_selector(".new-version")
    assert page.inner_text(".new-version").startswith(READY)
    assert page.inner_text(".new-version button") == "Reload"
    page.click(".new-version button")
    page.wait_for_function("window.__kept === undefined")
    page.wait_for_selector("main h1")
    assert not ready(page)                                          # a fresh page, asking nothing yet
