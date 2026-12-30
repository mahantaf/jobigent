"""
Issue 2376: a button beside a long title keeps its size (docs/architecture.md §6, Proof, the new interface: The kit;
docs/console/kit.md), on the harness's fixtures (tests/ui/harness.py) in Chromium at 1440 and 390 px, every title and
company 150 letters long, as many job boards write them: Close is 40 px square in the posting's drawer, in the
application's and in a dialog, the title wrapped beside it, no button over it and nothing past the header's edge; and
every icon button on Tonight's rows, Postings' rows and cards and the workspace's header keeps the kit's size, 36 px,
or 40 px on a phone. Marked slow: they need the build and a browser.
"""

import json

import pytest

from tests.ui.applications_page import PAGE, paged
from tests.ui.harness import SAMPLE, browsers, harness, still  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

TITLE = ("Senior Software Engineer, Applications Platform and Developer Experience for the Clinical Data, Scheduling and "
         "Patient Messaging Group in North America")[:150].ljust(150, "n")
WIDTHS = (1440, 390)
# Close's size, the room between the heading and the nearest button, the heading's lines, and what overflows
HEAD = """root => { const head = document.querySelector(`${root} .dlg-head`), h2 = head.querySelector('h2');
    const close = head.querySelector('[aria-label=Close]').getBoundingClientRect(), box = h2.getBoundingClientRect();
    return { close: [close.width, close.height], text: h2.textContent,
             left: Math.min(...[...head.querySelectorAll('.btn')].map(b => b.getBoundingClientRect().left)) - box.right,
             lines: Math.round(box.height / parseFloat(getComputedStyle(h2).lineHeight)),
             past: Math.max(head.scrollWidth - head.clientWidth, h2.scrollWidth - h2.clientWidth) }; }"""
ICONS = """root => [...document.querySelectorAll(`${root} .btn.icon`)].filter(e => e.getClientRects().length)
    .map(e => { const r = e.getBoundingClientRect(); return [r.width, r.height]; })"""


def longer(value):
    """A reply with every title and company 150 letters long."""
    if isinstance(value, list):
        return [longer(v) for v in value]
    if isinstance(value, dict):
        return {k: TITLE if k in ("title", "company") and isinstance(v, str) else longer(v) for k, v in value.items()}
    return value


def read(name: str):
    return longer(json.loads((SAMPLE / f"{name}.json").read_text(encoding="utf-8")))


def head_holds(page, root: str) -> None:
    still(page)
    head = page.evaluate(HEAD, root)
    assert TITLE in head["text"]
    assert head["close"] == pytest.approx([40, 40], abs=0.1)
    assert head["lines"] >= 2 and head["left"] >= 0 and head["past"] <= 0, head


def icons_hold(page, root: str, size: int) -> None:
    still(page)
    sizes = page.evaluate(ICONS, root)
    assert sizes, f"no icon button in {root}"
    for found in sizes:
        assert found == pytest.approx([size, size], abs=0.1), (root, sizes)


@pytest.mark.parametrize("width", WIDTHS)
def test_close_is_40_px_in_the_postings_drawer_and_a_dialog(harness, width):
    h = harness(width=width)
    h.answer("GET", "/api/postings", read("postings"))
    h.answer("GET", "/api/postings/{posting_id}", {**read("postings.{posting_id}"), "page_application_id": 302})
    page = h.open("#/postings", wait=".ps-row [data-k=row-menu]")
    icons_hold(page, ".ps-row", 36 if width == 1440 else 40)
    page.locator(".ps-row [data-k=row-menu]").first.click()
    page.get_by_role("menuitem", name="Set its state").click()
    page.wait_for_selector("[data-k=set-state]")
    head_holds(page, "[data-k=set-state]")
    page.click("[data-k=set-state] [aria-label=Close]")
    page.wait_for_selector("[data-k=set-state]", state="detached")
    page.goto(f"{page.url.split('#')[0]}#/postings/1401")
    page.wait_for_selector("[data-k=posting-drawer] [data-drawer-body]")
    assert page.locator("[data-head-acts] .btn").count() == 2               # Open full page and Go to job posting
    head_holds(page, "[data-k=posting-drawer]")


@pytest.mark.parametrize("width", WIDTHS)
def test_close_is_40_px_in_the_applications_drawer(harness, width):
    h = harness(width=width)
    rows = read("applications")
    sent = next(r for r in rows if r["submitted_at"])
    h.answer("GET", PAGE, paged(rows))
    page = h.open(f"#/applications?open={sent['id']}", wait=f".drawer [data-detail='{sent['id']}']")
    head_holds(page, "[data-k=application]")


@pytest.mark.parametrize("width", WIDTHS)
def test_a_row_s_and_the_workspace_s_menu_keep_their_size(harness, width):
    size = 36 if width == 1440 else 40
    h = harness(width=width)
    h.answer("GET", "/api/tonight", read("tonight"))
    page = h.open("#/tonight", wait="#view .tn-item [data-k=row-menu]")
    icons_hold(page, ".tn-item", size)
    h.answer("GET", "/api/applications/{application_id}", read("applications.{application_id}"))
    h.page.route("**/api/applications/*/resume", lambda route: route.fulfill(status=404, body="{}"))
    page.goto(f"{page.url.split('#')[0]}#/page/302/review")
    page.wait_for_selector("[data-workspace][data-settled] [data-head] [data-k=ws-menu]")
    icons_hold(page, "[data-head]", size)
