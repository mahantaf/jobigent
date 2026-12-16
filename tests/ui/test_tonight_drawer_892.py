"""
Issue 892: on Tonight a row opens the posting's drawer in place, with Open full page at its top (docs/architecture.md
§6, Proof, the new interface: Tonight's row opens the posting drawer; docs/console/tonight.md, postings.md), on the
harness's fixtures (tests/ui/harness.py). A click on a row and Enter on a focused row (and, until issue 1091, the row menu's The posting) open
the drawer over Tonight at #/tonight/posting/<id>, Tonight still drawn behind it; Back closes it, focus goes back to the
row and the scroll stays; a reload reopens it and Close then leaves #/tonight. Open full page goes to the workspace's
Review tab for a posting with a page, in the Postings drawer too, and isn't shown for one without. At phone width a tap
on a card opens the drawer the whole width. the drawer's scan is in tests/ui/test_scans.py (issue 1227). Marked slow: they need the build
and a browser.
"""

import json

import pytest

from tests.ui.harness import ENGINES, browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

DRAWER = "[data-k=posting-drawer]"
BODY = f"{DRAWER} [data-drawer-body]"
FULL = f"{DRAWER} [data-full-page]"
TONIGHT = "#view [data-page]"
DETAIL = "/api/postings/{posting_id}"


def paged(h, application: int | None) -> None:
    """The posting's detail with its page's application, or with none."""
    body = json.loads(h.fixtures[DETAIL][""].read_text(encoding="utf-8"))
    h.answer("GET", DETAIL, {**body, "page_application_id": application})


def tonight(harness, engine="chromium", *, width=1440, theme="light", address="#/tonight", wait=TONIGHT):
    h = harness(engine, width=width, theme=theme)
    h.answer("GET", "/api/tonight", fixture="actions")
    h.answer("GET", "/api/applications/{application_id}/resume", {"detail": "No page."}, status=404)
    paged(h, None)
    return h, h.open(address, wait=wait)


def row(page, id_: int):
    return page.locator(f"#view [data-k=row-{id_}]")


def still_tonight(page) -> None:
    assert page.locator(TONIGHT).is_visible()
    assert page.locator("#view h1").inner_text() == "Tonight"
    assert page.locator("#view [data-section=ready]").count() == 1


@pytest.mark.parametrize("engine", ENGINES)
def test_a_click_opens_the_drawer_over_tonight_and_back_closes_it_to_the_row(harness, engine):
    h, page = tonight(harness, engine)
    page.set_viewport_size({"width": 1440, "height": 600})
    row(page, 1311).scroll_into_view_if_needed()
    scrolled = page.evaluate("window.scrollY")
    row(page, 1311).locator(".tn-reason").click()
    page.wait_for_selector(BODY)
    assert page.evaluate("location.hash") == "#/tonight/posting/1311"
    still_tonight(page)
    assert page.locator(FULL).count() == 0                     # no page: no Open full page
    page.go_back()
    page.wait_for_selector(DRAWER, state="detached")
    assert page.evaluate("location.hash") == "#/tonight"
    page.wait_for_function("document.activeElement?.dataset?.k === 'row-1311'")
    assert page.evaluate("window.scrollY") == scrolled
    still_tonight(page)


def test_enter_and_the_menus_the_posting_open_the_drawer_and_close_returns_focus(harness):
    h, page = tonight(harness)
    row(page, 1202).focus()
    page.keyboard.press("Enter")
    page.wait_for_selector(BODY)
    assert page.evaluate("location.hash") == "#/tonight/posting/1202"
    still_tonight(page)
    page.click(f"{DRAWER} button[aria-label=Close]")
    page.wait_for_selector(DRAWER, state="detached")
    assert page.evaluate("location.hash") == "#/tonight"
    page.wait_for_function("document.activeElement?.dataset?.k === 'row-1202'")
    # a click on the row's title (the menu's The posting went with issue 1091: the row opens it)
    row(page, 1203).locator(".tn-ti").click()
    page.wait_for_selector(BODY)
    assert page.evaluate("location.hash") == "#/tonight/posting/1203"
    still_tonight(page)
    page.keyboard.press("Escape")
    page.wait_for_selector(DRAWER, state="detached")
    assert page.evaluate("location.hash") == "#/tonight"
    page.wait_for_function("document.activeElement?.dataset?.k === 'row-1203'")


def test_the_rows_own_button_still_goes_where_it_went(harness):
    h, page = tonight(harness)
    row(page, 1210).locator("[data-step]").click()             # Almost ready: its button opens a workspace tab
    page.wait_for_function("location.hash.startsWith('#/page/310/')")
    assert page.locator(DRAWER).count() == 0


@pytest.mark.parametrize("engine", ENGINES)
def test_open_full_page_goes_to_the_workspace_for_a_posting_with_a_page(harness, engine):
    h, page = tonight(harness, engine)
    paged(h, 302)
    row(page, 1202).locator(".tn-co").click()
    page.wait_for_selector(FULL)
    assert page.locator(FULL).inner_text() == "Open full page"
    page.click(FULL)
    page.wait_for_function("location.hash === '#/page/302/review'")
    page.wait_for_selector(DRAWER, state="detached")


def test_a_reload_reopens_the_drawer_and_close_then_leaves_tonight_in_its_place(harness):
    h, page = tonight(harness, address="#/tonight/posting/1311", wait=BODY)
    still_tonight(page)
    page.reload()
    page.wait_for_selector(BODY)
    assert page.evaluate("location.hash") == "#/tonight/posting/1311"
    length = page.evaluate("history.length")
    page.keyboard.press("Escape")
    page.wait_for_selector(DRAWER, state="detached")
    assert page.evaluate("location.hash") == "#/tonight"
    assert page.evaluate("history.length") == length                 # replaced, not pushed
    still_tonight(page)


@pytest.mark.parametrize("engine", ENGINES)
def test_a_tap_on_a_card_at_phone_width_opens_the_drawer_the_whole_width(harness, engine):
    h, page = tonight(harness, engine, width=390, theme="dark")
    row(page, 1311).locator(".tn-reason").click()
    page.wait_for_selector(BODY)
    assert page.evaluate("location.hash") == "#/tonight/posting/1311"
    width = page.locator(DRAWER).bounding_box()["width"]
    assert width >= page.evaluate("window.innerWidth") - 1


def test_the_postings_drawer_has_open_full_page_for_a_posting_with_a_page(harness):
    h = harness("chromium")
    paged(h, 302)
    h.answer("GET", "/api/applications/{application_id}/resume", {"detail": "No page."}, status=404)
    page = h.open("#/postings/1401", wait=FULL)
    page.click(FULL)
    page.wait_for_function("location.hash === '#/page/302/review'")
    h2 = harness("chromium")
    paged(h2, None)
    other = h2.open("#/postings/1401", wait=BODY)
    assert other.locator(FULL).count() == 0
