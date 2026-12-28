"""
Issue 671: a listed company marked by its Priority tag, not its row's color (docs/architecture.md §6, Proof, the new
interface: Postings; docs/console/postings.md and the rule in docs/console/README.md), on the harness's fixtures
(tests/ui/harness.py) in Chromium. On Postings, a listed company's row (a card at 390 px) has the same background and
no inset bar as any other and carries its "Priority N" tag in the priority color, which tokens.css defines once for
both themes; its scan is in tests/ui/test_scans.py (issue 1227). Marked slow: they need the build and a browser.
"""

import pytest

from tests.ui.harness import browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

ROWS = "#view [data-row]"
LISTED, OTHER = 1406, 1407                    # postings.json: Brightline at Priority 2, and Corvid with none
STYLE = "e => [getComputedStyle(e).backgroundColor, getComputedStyle(e).boxShadow]"
COLORS = {"light": "rgb(109, 40, 217)", "dark": "rgb(196, 181, 253)"}   # --priority in tokens.css


def opened(harness, *, width: int, theme: str):
    h = harness(width=width, theme=theme)
    h.page.add_init_script("localStorage.setItem('proof.postings.list', 'poller')")
    page = h.open("#/postings", wait=ROWS)
    page.mouse.move(0, 0)
    return h, page


@pytest.mark.parametrize("width", [390, 1440])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_a_listed_companys_row_is_marked_only_by_its_priority_tag(harness, theme, width):
    h, page = opened(harness, width=width, theme=theme)
    listed, other = page.locator(f"[data-row='{LISTED}']"), page.locator(f"[data-row='{OTHER}']")
    assert listed.evaluate(STYLE) == other.evaluate(STYLE)
    assert listed.evaluate(STYLE)[1] == "none"
    assert "prio" not in (listed.get_attribute("class") or "").split()
    assert page.locator("#view .prio:not(.tag)").count() == 0
    tag = listed.locator(".tag.prio")
    assert tag.count() == 1 and tag.inner_text() == "Priority 2"
    assert tag.evaluate("e => getComputedStyle(e).color") == COLORS[theme]
    assert other.locator(".tag.prio").count() == 0
    for other_tag in listed.locator(".tag:not(.prio)").all():            # the rule's tag keeps the kit's color
        assert other_tag.evaluate("e => getComputedStyle(e).color") != COLORS[theme]
