"""
Issue 477: notifications in the new console (docs/architecture.md §6, Proof, the new interface: Notifications;
docs/console/notifications.md), in a browser on the harness's fixtures (tests/ui/harness.py), Chromium, one browser a
module: the bell in the rail and the top bar with its count; its menu's six newest, their dots, and its keys (focus in,
arrows and Tab inside, Escape and a click outside back to the bell), opened by a click, N and Search; choosing a row
opens it on the page and marks it read; the page's list, Open, and Mark all as read; two browser contexts agreeing on the
count after one marks a row read; motion checks 17 and 18 at 1440 px light, 390 px dark and 1024 px light with reduced
motion; nothing sideways and the page's scans in tests/ui/test_scans.py (issue 1227). Issue 1084 took the page's tabs and motion check 19 away with every kind
but Needs you; tests/ui/test_notifications_1084.py checks its pages. Marked slow: they need the
build and a browser.
"""

import json

import pytest

from tests.ui import motion
from tests.ui.harness import SAMPLE, browsers, harness, still  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

CONFIGS = [(1440, "light", False), (390, "dark", False), (1024, "light", True)]
IDS = ["1440-light", "390-dark", "1024-light-reduced"]
ROUTE = "/api/notifications"
READ = "/api/notifications/read"
MENU = "[data-k=bell]"
ROWS = f"{MENU} [role=menuitem]"


def sample(variant: str = "") -> dict:
    name = "notifications" + (f"@{variant}" if variant else "")
    return json.loads((SAMPLE / f"{name}.json").read_text(encoding="utf-8"))


def make(harness, width: int = 1440, theme: str = "light", *, reduced: bool = False, clock: bool = False):
    h = harness("chromium", width=390 if width == 390 else 1440, theme=theme, clock=clock)
    if width == 1024:
        h.page.set_viewport_size({"width": 1024, "height": 768})
    if reduced:
        h.page.emulate_media(reduced_motion="reduce")
    return h


def opened(h, address: str = "#/tonight"):
    page = h.open(address)
    page.wait_for_function("document.getElementById('view')?.dataset.phase === 'showing'")
    page.evaluate("document.fonts.ready")
    return page


def bell(width: int) -> str:
    return "[data-bell=rail]" if width > 760 else "[data-bell=top]"


def count(page, width: int = 1440) -> str:
    return page.eval_on_selector(f"{bell(width)} .bell-n", "e => e.textContent")


def named(page, selector: str) -> str:
    """A bell's name: the top bar's label, or the rail's words and count as read out."""
    return page.eval_on_selector(selector, "e => e.getAttribute('aria-label') ?? e.textContent")


def menu_open(page):
    page.wait_for_selector(f"{MENU}:not(.out)")
    still(page)   # its 140 ms in


def menu_gone(page):
    page.wait_for_function("!document.querySelector('[data-k=bell]')")


def inside(page) -> bool:
    return page.evaluate("!!document.activeElement?.closest('[data-k=bell]')")


def focus_on(page) -> str:
    return page.evaluate("document.activeElement?.dataset.bell ?? document.activeElement?.dataset.note ?? "
                         "document.activeElement?.textContent")


def refreshed(page) -> None:
    """The tab shown again: the query client asks every read whose entry says so, the notifications' included."""
    page.evaluate("document.dispatchEvent(new Event('visibilitychange', { bubbles: true }))")


# ------------------------------------------------------------- the bell and its menu


def test_the_bell_its_count_the_menus_six_and_its_keys(harness):
    h = make(harness)
    page = opened(h)
    data = sample()
    assert data["unread"] == 4
    order = page.evaluate("""[...document.querySelector('.rail').querySelectorAll('[data-slot]')]
                             .map(s => s.dataset.slot)""")
    assert order == ["add", "search", "bell"], f"the rail's tools: {order}"
    assert named(page, "[data-bell=rail]") == "Notifications, 4 new"
    assert count(page) == "4"
    assert named(page, "[data-bell=top]") == "Notifications, 4 new"   # one read, both bells

    page.click("[data-bell=rail]")
    menu_open(page)
    assert page.get_attribute("[data-bell=rail]", "aria-expanded") == "true"
    rows = page.locator(ROWS).evaluate_all("els => els.map(e => e.dataset.note)")
    assert rows == [n["id"] for n in data["notifications"][:6]], rows
    dots = page.locator(ROWS).evaluate_all("els => els.map(e => !!e.querySelector('.note-dot'))")
    assert dots == [not n["read"] for n in data["notifications"][:6]]
    first = data["notifications"][0]
    assert page.locator(ROWS).first.inner_text().startswith(first["title_said"])
    assert first["body_said"] in page.locator(ROWS).first.inner_text()
    assert page.locator(f"{MENU} .bell-new").inner_text() == "4 new"
    assert page.locator(f"{MENU} [data-all]").inner_text() == "See all notifications"
    assert focus_on(page) == rows[0], "focus didn't go to the first row"
    page.keyboard.press("ArrowDown")
    assert focus_on(page) == rows[1]
    page.keyboard.press("End")
    assert focus_on(page) == "See all notifications"
    page.keyboard.press("ArrowDown")
    assert focus_on(page) == rows[0], "the arrows don't wrap"
    page.keyboard.press("ArrowUp")
    assert focus_on(page) == "See all notifications"
    for _ in range(12):
        page.keyboard.press("Tab")
        assert inside(page), "Tab left the menu"
    for _ in range(3):
        page.keyboard.press("Shift+Tab")
        assert inside(page), "Shift Tab left the menu"
    page.keyboard.press("Escape")
    menu_gone(page)
    assert focus_on(page) == "rail", "Escape didn't give focus back to the bell"

    page.keyboard.press("n")                                     # N opens it from anywhere but a field
    menu_open(page)
    assert focus_on(page) == rows[0]
    page.click("main h1")                                        # a click outside closes it, focus on the bell
    menu_gone(page)
    assert focus_on(page) == "rail"
    page.keyboard.press("N")
    menu_open(page)
    page.keyboard.press("N")                                     # N again closes it
    menu_gone(page)

    page.keyboard.press("?")                                     # the keys list names N
    page.wait_for_selector("dialog.keys-list[open]")
    assert "Notifications: the newest, from the bell" in page.locator("dialog.keys-list").inner_text()
    page.keyboard.press("Escape")
    page.wait_for_selector("dialog.keys-list", state="hidden")

    page.keyboard.press("Control+k")                             # Search's entry opens the menu
    page.wait_for_selector("[data-k=search] input")
    page.fill("[data-k=search] input", "notif")
    page.wait_for_timeout(50)
    options = page.locator("[data-k=search] [role=option]").evaluate_all("els => els.map(e => e.dataset.option)")
    assert "Notifications" in options and "See the newest notifications" in options
    page.click("[data-k=search] [role=option][data-option='See the newest notifications']")
    menu_open(page)
    page.click(f"{MENU} [data-all]")                             # See all opens the page
    menu_gone(page)
    page.wait_for_function("location.hash === '#/notifications'")
    page.wait_for_function("document.querySelector('#view h1')?.textContent === 'Notifications'")
    assert h.asked("POST", READ) == 0, "opening the menu or the page marked something read"


def test_choosing_a_row_opens_it_on_the_page_and_marks_only_it_read(harness):
    h = make(harness)
    page = opened(h)
    data = sample()
    row = next(n for n in data["notifications"][:6] if not n["read"] and n["link"] == "#/tonight")
    after = {"notifications": [{**n, "read": n["read"] or n["id"] == row["id"]} for n in data["notifications"]],
             "total": data["total"], "unread": data["unread"] - 1}
    h.answer("POST", READ, {"read": [row["id"]], "unread": data["unread"] - 1})
    h.answer("GET", ROUTE, after)
    page.click("[data-bell=rail]")
    menu_open(page)
    with page.expect_request(lambda r: r.method == "POST" and r.url.endswith(READ)) as sent:
        page.click(f"{ROWS}[data-note={json.dumps(row['id'])}]")
    assert sent.value.post_data_json == {"ids": [row["id"]]}
    menu_gone(page)
    page.wait_for_function("a => location.hash === a", arg=f"#/notifications?at={row['id']}")
    page.wait_for_selector(f"[data-note={json.dumps(row['id'])}] [data-opened]")
    page.wait_for_function("document.querySelector('[data-bell=rail]').textContent === 'Notifications, 3 new'")
    assert count(page) == "3"
    assert page.locator("[data-toast]").count() == 0, "reading one showed a toast"

    page.click("[data-bell=rail]")                               # its dot is gone; a read row marks nothing again
    menu_open(page)
    assert not page.locator(f"{ROWS}[data-note={json.dumps(row['id'])}] .note-dot").count()
    posts = h.asked("POST", READ)
    read_row = next(n for n in data["notifications"][:6] if n["read"])
    page.click(f"{ROWS}[data-note={json.dumps(read_row['id'])}]")
    menu_gone(page)
    page.wait_for_function("a => location.hash === a", arg=f"#/notifications?at={read_row['id']}")
    page.wait_for_selector(f"[data-note={json.dumps(read_row['id'])}] [data-opened]")
    assert h.asked("POST", READ) == posts, "a row already read was marked again"


def test_an_empty_list_and_a_failed_read(harness):
    h = make(harness, 390, "dark")
    h.answer("GET", ROUTE, fixture="empty")
    page = opened(h)
    assert named(page, "[data-bell=top]") == "Notifications"
    assert count(page, 390) == ""
    page.click("[data-bell=top]")
    menu_open(page)
    assert page.locator(f"{MENU} [data-said]").inner_text() == "Nothing needs you. What waits for your answer shows here."
    assert focus_on(page) == "See all notifications"
    box = page.eval_on_selector(MENU, "e => { const r = e.getBoundingClientRect(); return [r.left, r.right, r.top]; }")
    assert box[0] >= 0 and box[1] <= 390 and box[2] >= 52, f"the menu isn't under the top bar, inside the screen: {box}"
    page.keyboard.press("Escape")
    menu_gone(page)

    h2 = make(harness)
    h2.answer("GET", ROUTE, fixture="error")
    page2 = opened(h2)
    page2.click("[data-bell=rail]")
    menu_open(page2)
    assert page2.locator(f"{MENU} [data-said]").inner_text() == "The job log couldn't be read."
    page2.keyboard.press("Escape")
    page2.goto(page2.url.split("#")[0] + "#/notifications")
    page2.wait_for_selector("[data-page-error]")
    assert "The job log couldn't be read." in page2.locator("[data-page-error]").inner_text()


# ------------------------------------------------------------- the page


def test_the_page_its_list_open_and_mark_all_as_read(harness):
    h = make(harness)
    page = opened(h, "#/notifications")
    data = sample()
    listed = data["notifications"]
    assert page.locator(".notes-lede").inner_text().endswith("What finished, failed or ran overnight is on Activity.")
    assert page.locator("[role=tablist]").count() == 0, "the page still has tabs"
    rows = page.locator(".notes > li").evaluate_all("els => els.map(e => e.dataset.note)")
    assert rows == [n["id"] for n in listed], "not every one, newest first"
    assert page.locator(".notes > li .note-dot").count() == data["unread"]
    assert page.locator(".notes > li [data-open]").count() == len(listed)

    h.answer("POST", READ, {"read": [n["id"] for n in listed], "unread": 0})
    h.answer("GET", ROUTE, fixture="read")
    with page.expect_request(lambda r: r.method == "POST" and r.url.endswith(READ)) as sent:
        page.click("[data-mark-all]")
    assert sent.value.post_data_json == {"all": True}
    page.wait_for_selector("[data-toast]")
    assert page.locator("[data-toast]").inner_text().startswith("All marked as read.")
    page.wait_for_function("!document.querySelector('.notes .note-dot')")
    assert named(page, "[data-bell=rail]") == "Notifications"
    assert count(page) == ""
    page.wait_for_selector("[data-mark-all]:disabled")

    target = listed[-1]                                            # Open on a row opens it there (issue 2075)
    page.click(f".notes > li[data-note={json.dumps(target['id'])}] [data-open]")
    page.wait_for_function("a => location.hash === a", arg=f"#/notifications?at={target['id']}")
    page.wait_for_selector(f".notes > li[data-note={json.dumps(target['id'])}] [data-opened]")


def test_an_empty_page_says_so(harness):
    h = make(harness, 390, "light")
    h.answer("GET", ROUTE, fixture="empty")
    page = opened(h, "#/notifications")
    page.wait_for_selector("[data-empty]")
    assert page.locator("[data-empty] h2").inner_text() == "Nothing here"
    assert page.locator("[data-empty] p").inner_text() == (
        "Nothing needs you in the last 30 days. What waits for your answer shows here.")
    assert page.locator("[data-mark-all]").is_disabled()


def test_two_contexts_agree_on_the_count_after_one_marks_a_row_read(harness):
    """One server for both: what one marks read, the other shows at its next read, here its 30 s timer."""
    state = sample()

    def serve(route):
        request = route.request
        if request.method == "POST":
            ids = set(request.post_data_json.get("ids") or [])
            for n in state["notifications"]:
                n["read"] = n["read"] or n["id"] in ids or bool(request.post_data_json.get("all"))
            state["unread"] = sum(not n["read"] for n in state["notifications"])
            body = {"read": sorted(ids), "unread": state["unread"]}
        else:
            body = state
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    laptop = make(harness)
    phone = make(harness, 390, "dark", clock=True)
    for h in (laptop, phone):
        h.page.route("**/api/notifications**", serve)
    a = opened(laptop)
    b = opened(phone)
    assert count(a) == "4" and count(b, 390) == "4"
    row = next(n for n in state["notifications"][:6] if not n["read"] and n["link"] == "#/tonight")
    a.click("[data-bell=rail]")
    menu_open(a)
    a.click(f"{ROWS}[data-note={json.dumps(row['id'])}]")
    a.wait_for_function("document.querySelector('[data-bell=rail] .bell-n').textContent === '3'")
    assert count(b, 390) == "4"
    b.clock.run_for(31_000)                                     # the phone's next read, its 30 s timer
    b.wait_for_function("document.querySelector('[data-bell=top] .bell-n').textContent === '3'")
    b.click("[data-bell=top]")
    menu_open(b)
    assert not b.locator(f"{ROWS}[data-note={json.dumps(row['id'])}] .note-dot").count()
    assert state["unread"] == 3


# ------------------------------------------------------------- motion checks 17 and 18


@pytest.mark.parametrize(("width", "theme", "reduced"), CONFIGS, ids=IDS)
def test_motion_check_17_the_menu_opens_and_closes(harness, width, theme, reduced):
    h = make(harness, width, theme, reduced=reduced)
    page = opened(h)
    motion.install(page)
    heading = page.eval_on_selector("#view h1", "e => [e.textContent, e.getBoundingClientRect().top]")
    track = {"menu": MENU, "heading": "#view h1", "bell": bell(width)}
    frames = motion.record(page, lambda: page.click(bell(width)), 220, track)
    seen = [f["tr"]["menu"]["op"] for f in frames if f["tr"].get("menu")]
    assert seen and seen[-1] > 0.99, "the menu didn't end opaque"
    assert min(seen) < 0.9, f"the menu didn't fade in: {seen[:4]}"
    assert motion.still(frames, "heading") and motion.still(frames, "bell")
    assert {f["sy"] for f in frames} == {frames[0]["sy"]}, "the page scrolled"
    tops = {round(f["tr"]["menu"]["top"], 1) for f in frames if f["tr"].get("menu")}
    assert len(tops) == 1, f"the menu moved as it opened: {sorted(tops)}"
    bell_box = page.eval_on_selector(bell(width), "e => e.getBoundingClientRect().toJSON()")
    menu_box = page.eval_on_selector(MENU, "e => e.getBoundingClientRect().toJSON()")
    if width > 760:
        assert abs(menu_box["left"] - bell_box["right"] - 8) < 1, "the menu isn't beside the rail's bell"
    else:
        assert abs(menu_box["top"] - bell_box["bottom"] - 8) < 1, "the menu isn't under the top bar's bell"
    assert 0 <= menu_box["left"] and menu_box["right"] <= page.viewport_size["width"]
    for _ in range(12):
        page.keyboard.press("Tab")
        assert inside(page), "Tab left the menu"
    frames = motion.record(page, lambda: page.keyboard.press("Escape"), 160, track)
    assert motion.still(frames, "heading")
    assert frames[-1]["tr"]["menu"] is None, "the menu didn't close"
    assert focus_on(page) == ("rail" if width > 760 else "top")
    assert motion.no_lost_focus(page, "BUTTON")
    assert page.eval_on_selector("#view h1", "e => [e.textContent, e.getBoundingClientRect().top]") == heading
    assert {f["sy"] for f in frames} == {frames[0]["sy"]}


@pytest.mark.parametrize(("width", "theme", "reduced"), CONFIGS, ids=IDS)
def test_motion_check_18_a_new_one_arriving_moves_nothing_and_shows_no_toast(harness, width, theme, reduced):
    h = make(harness, width, theme, reduced=reduced)
    page = opened(h)
    motion.install(page)
    control = ".rail .rail-search" if width > 760 else ".topbar [data-slot=search] button"
    page.focus(control)
    page.evaluate("window.scrollTo(0, 120)")
    where = motion.focused(page)
    h.answer("GET", ROUTE, fixture="arrived")
    track = {"heading": "#view h1", "view": "#view", "bell": bell(width), "search": control}

    def arrive():
        refreshed(page)
        motion.until(page, f"{bell(width)} .bell-n b.fl")

    frames = motion.record(page, arrive, 300, track)
    assert count(page, width) == "5", "the count didn't change"
    assert named(page, bell(width)) == "Notifications, 5 new"
    flashes = page.eval_on_selector(f"{bell(width)} .bell-n b", """e => e.getAnimations().map(a =>
        a.effect.getComputedTiming().iterations)""")
    assert flashes in ([], [1]), f"the count's flash isn't once: {flashes}"
    for key in ("heading", "view", "bell", "search"):
        motion.still(frames, key)
    assert {f["sy"] for f in frames} == {frames[0]["sy"]}, "the page scrolled"
    assert motion.focused(page) == where, "focus moved"
    assert page.locator("[data-toast]").count() == 0, "a toast showed"
    assert page.locator(MENU).count() == 0, "the menu opened by itself"


# ------------------------------------------------------------- widths


def test_nothing_scrolls_sideways_and_the_menu_stays_on_screen(harness):
    for theme in ("light", "dark"):
        h = make(harness, 1440, theme)
        page = opened(h, "#/notifications")
        page.wait_for_selector("[data-list]")
        for width, height in ((1440, 900), (1024, 768), (390, 844)):
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_timeout(150)
            wide = page.evaluate("[document.documentElement.scrollWidth, innerWidth]")
            assert wide[0] <= wide[1], f"the page scrolls sideways at {width} px: {wide}"
            page.click(bell(width))
            menu_open(page)
            box = page.eval_on_selector(MENU, "e => [e.getBoundingClientRect().left, e.getBoundingClientRect().right]")
            assert box[0] >= 0 and box[1] <= width, f"the menu leaves the screen at {width} px: {box}"
            wide = page.evaluate("[document.documentElement.scrollWidth, innerWidth]")
            assert wide[0] <= wide[1], f"the page scrolls sideways at {width} px with the menu open: {wide}"
            page.keyboard.press("Escape")
            menu_gone(page)
