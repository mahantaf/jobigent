"""
A page that can't be shown, inside the frame (docs/architecture.md §6, Proof, the new interface: The frame, A page that
can't be shown; ui/src/frame/Broken.tsx and files.ts; issue 2365), on the harness's fixtures, at 1440 and 390 px. With
the connection gone a page not opened before says so with Try again, which loads it with no reload; so does the browser
coming back online. A file the server no longer has gives the newer build's line and Reload. A reply a page can't draw
gives "This page couldn't be shown.". In each the frame and the address stay, another page opens from the menu, and the
broken one is drawn again when the user comes back. Marked slow: they need the build and a browser.
"""

import re

import pytest

from tests.ui.harness import browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

NO_SERVER = "Can't reach the server. Is Tailscale on?"
READY = "A new version is ready."
BROKEN = "This page couldn't be shown."
SAID = "main [data-page-error]"
DRAWN = "main [data-page]"
STYLED = "name => [...document.styleSheets].some(s => (s.href ?? '').includes(`/${name}-`))"
WIDTHS = pytest.mark.parametrize("width", [1440, 390])
# every page, and the read an empty reply of which it can't draw
PAGES = [("#/tonight", "/api/tonight"), ("#/postings", "/api/postings"), ("#/applications", "/api/applications/page"),
         ("#/page/7/form", "/api/applications/{application_id}"), ("#/insights/funnel", "/api/funnel"),
         ("#/activity", "/api/activity"), ("#/notifications", "/api/notifications"), ("#/you", "/api/you/profile"),
         ("#/settings", "/api/settings")]


def go(page, address: str) -> None:
    page.evaluate("address => { window.location.hash = address; }", address)


def menu(page, part: str) -> None:
    page.locator(f"[data-to={part}]:visible").first.click()


def said(page) -> str:
    page.wait_for_selector(SAID)
    return page.inner_text(SAID)


def framed(page, address: str) -> None:
    """The frame stands, the page's address too, and nothing on screen is a stack trace or a file's name."""
    assert page.locator("nav:visible [data-to=tonight]").count() == 1
    assert page.url.endswith(address)
    assert not re.search(r"Unexpected|\.js|\.css|assets/| at |undefined", page.inner_text("main"))


class Files:
    """The build's files, failing as `how` says, "abort" or 404, while it is set; and the API with them for "abort"."""

    def __init__(self, page, pattern: str = r"/next/assets/"):
        self.how, self.pattern, self.failed = None, re.compile(pattern), []
        page.route("**/*", self.handle)

    def handle(self, route):
        url = route.request.url
        if self.how == "abort" and "/api/" in url:
            return route.abort()
        if self.how is not None and self.pattern.search(url):
            self.failed.append(url)
            return route.abort() if self.how == "abort" else route.fulfill(status=404, body="")
        return route.fallback()


@WIDTHS
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
@pytest.mark.parametrize("pattern", [r"applications-[^/]*\.css", r"page-applications-", r"/next/assets/"])
def test_try_again_asks_for_the_files_again_with_no_reload(harness, engine, width, pattern):
    h = harness(engine, width=width)
    page = h.open("#/tonight")
    page.evaluate("window.__kept = true")
    files = Files(page, pattern)
    files.how = "abort"
    menu(page, "applications")
    assert said(page).startswith(NO_SERVER) and files.failed
    framed(page, "#/applications")
    assert page.inner_text("main h1") == "Applications" and page.locator(".new-version").count() == 0
    h.axe()
    page.click(f"{SAID} button")                                    # still gone: it says so again
    page.wait_for_function("!document.querySelector('main [data-page-error] button[aria-busy=true]')")
    assert said(page).startswith(NO_SERVER)
    menu(page, "tonight")                                           # another page opens meanwhile
    page.wait_for_function("document.querySelector('main h1')?.textContent === 'Tonight'")
    menu(page, "applications")
    assert said(page).startswith(NO_SERVER)
    files.how = None
    page.click(f"{SAID} button")
    page.wait_for_function("!document.querySelector('main [data-page-error]')")
    page.wait_for_selector(DRAWN)
    assert page.inner_text("main h1") == "Applications" and page.evaluate("window.__kept") is True
    assert page.evaluate(STYLED, "applications")


def test_the_browser_back_online_asks_once_by_itself(harness):
    h = harness(width=390)
    page = h.open("#/tonight")
    files = Files(page, r"page-applications-")
    files.how = "abort"
    menu(page, "applications")
    assert said(page).startswith(NO_SERVER)
    tried = len(files.failed)
    page.evaluate("window.dispatchEvent(new Event('online'))")      # back online, the server still out of reach
    page.wait_for_function("!document.querySelector('main [data-page-error] button[aria-busy=true]')")
    assert said(page).startswith(NO_SERVER) and len(files.failed) >= tried
    files.how = None
    page.evaluate("window.dispatchEvent(new Event('online'))")
    page.wait_for_selector(DRAWN)
    assert page.locator(SAID).count() == 0 and page.inner_text("main h1") == "Applications"


@WIDTHS
@pytest.mark.parametrize("pattern", [r"applications-[^/]*\.css", r"page-applications-"])
def test_a_file_gone_from_a_server_that_answers_gives_the_newer_builds_line(harness, width, pattern):
    h = harness(width=width)
    h.answer("GET", "/api/meta", {"build": "000000000000", "screen": True})
    page = h.open("#/tonight")
    page.evaluate("window.__kept = true")
    files = Files(page, pattern)
    files.how = 404
    menu(page, "applications")
    assert said(page).split() == [*READY.split(), "Reload"]
    framed(page, "#/applications")
    assert page.locator(".new-version:visible").count() == 0        # said once, in the page's place
    h.axe()
    menu(page, "postings")
    page.wait_for_function("document.querySelector('main h1')?.textContent === 'Postings'")   # another page opens
    assert page.locator(SAID).count() == 0 and page.locator(".new-version:visible").count() == 1
    menu(page, "applications")
    page.wait_for_selector(SAID)
    files.how = None                                                # the reload brings the build that has it
    page.click(f"{SAID} button")
    page.wait_for_function("window.__kept === undefined")
    page.wait_for_selector(DRAWN)
    assert page.inner_text("main h1") == "Applications" and page.evaluate(STYLED, "applications")


def test_a_blip_opens_the_page_with_its_style(harness):
    """The connection back before the API is asked: the files are asked for once more, and the user sees no error."""
    h = harness()
    page = h.open("#/tonight")
    failed = []

    def once(route):
        if re.search(r"applications-[^/]*\.css", route.request.url) and not failed:
            failed.append(route.request.url)
            return route.abort()
        return route.fallback()

    page.route("**/*", once)
    menu(page, "applications")
    page.wait_for_function("document.querySelector('main h1')?.textContent === 'Applications'")   # DRAWN is Tonight's until then
    page.wait_for_selector(DRAWN)
    assert failed and page.locator(SAID).count() == 0 and page.evaluate(STYLED, "applications")
    assert page.locator(".new-version").count() == 0


def test_the_drawer_over_tonight_opens_once_its_files_answer(harness):
    h = harness(width=390)
    page = h.open("#/tonight")
    files = Files(page, r"PostingDrawer")
    files.how = "abort"
    go(page, "#/tonight/posting/12")
    assert said(page).startswith(NO_SERVER) and files.failed
    framed(page, "#/tonight/posting/12")
    files.how = None
    page.click(f"{SAID} button")
    page.wait_for_selector("[data-layer]")
    assert page.locator(SAID).count() == 0


@WIDTHS
@pytest.mark.parametrize("address, path", PAGES)
def test_an_empty_reply_breaks_its_page_alone(harness, width, address, path):
    h = harness(width=width)
    h.answer("GET", "/api/applications/{application_id}/resume", {"detail": "No page."}, status=404)
    other = "postings" if address == "#/tonight" else "tonight"
    page = h.open("#/kit")
    h.answer("GET", path, {})
    go(page, address)
    assert BROKEN in said(page)
    framed(page, address)
    assert page.locator("main a").get_attribute("href") == "#/tonight"
    h.axe()
    menu(page, other)
    page.wait_for_function("name => document.querySelector('main h1')?.textContent.toLowerCase() === name", arg=other)
    del h.answers[("GET", path)]                                    # the reply is whole again
    go(page, address)
    page.wait_for_function("!document.querySelector('main [data-page-error]') && document.querySelector('main h1')")


def test_try_again_draws_a_page_whose_reply_is_whole_again(harness):
    h = harness(width=390)
    h.answer("GET", "/api/applications/page", {})
    page = h.open("#/tonight")
    page.evaluate("window.__kept = true")
    menu(page, "applications")
    assert BROKEN in said(page)
    page.click(f"{SAID} button")                                    # still empty: it says so again
    page.wait_for_function("!document.querySelector('main [data-page-error] button[aria-busy=true]')")
    assert BROKEN in said(page)
    del h.answers[("GET", "/api/applications/page")]
    page.click(f"{SAID} button")
    page.wait_for_selector(DRAWN)
    assert page.locator(SAID).count() == 0 and page.evaluate("window.__kept") is True
