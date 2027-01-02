"""
Issue 479: the posting drawer and Stopped by rules, in a browser (docs/architecture.md §6, Proof, the new interface:
Postings; docs/console/postings.md), on the harness's fixtures (tests/ui/harness.py) in Chromium, one browser a
module. The drawer's parts for a triaged, a skipped, an archived, a not-read and a rule-stopped posting; Split; the
requirement table open on a skip; a reload reopening it; focus trapped in it and returned to its row; a refresh that
keeps its open fold and its scroll; Stopped by rules' groups with their totals, Show more and Send to the model's
question; the page's scans in tests/ui/test_scans.py (issue 1227). Marked slow: they need the build and a
browser.
"""

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.ui.harness import SAMPLE, browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

ROWS = "#view [data-row]"
DRAWER = "[data-k=posting-drawer]"
BODY = f"{DRAWER} [data-drawer-body]"
PANEL = json.loads((SAMPLE / "gate-1.json").read_text(encoding="utf-8"))


def opened(harness, address="#/postings", *, width=1440, theme="light", tab="poller", now=None):
    h = harness(width=width, theme=theme)
    if now is not None:
        h.page.clock.set_fixed_time(now)                 # the page's date alone: its timers run as ever
    h.page.add_init_script(f"localStorage.setItem('proof.postings.list', '{tab}')")
    wait = ROWS if tab != "rules" else "[data-tab-body=rules] [data-group]"
    return h, h.open(address, wait=wait)


def text(page, selector: str) -> str:
    return " ".join(page.inner_text(selector).split())


def toast(page, words: str) -> str:
    page.wait_for_function("w => document.querySelector('.toast')?.textContent.includes(w)", arg=words)
    return page.inner_text(".toast")


def sideways(page) -> int:
    return page.evaluate("document.documentElement.scrollWidth - window.innerWidth")


def lists(h) -> list[str]:
    return [p for m, p in h.requests if m == "GET" and p.split("?")[0] == "/api/postings"]


def open_from_row(page, posting_id: int = 1401):
    page.click(f"[data-row='{posting_id}'] [data-open-posting]")
    page.wait_for_selector(BODY)


def close(page):
    page.keyboard.press("Escape")
    page.wait_for_selector(DRAWER, state="detached")


def test_a_triaged_postings_drawer_split_a_reload_and_focus_back_on_its_row(harness):
    h, page = opened(harness)
    asked = len(lists(h))
    open_from_row(page)
    assert page.evaluate("location.hash") == "#/postings/1401"
    assert len(lists(h)) == asked                                    # opened from its row: the tab stays as it is
    assert text(page, f"{DRAWER} h2") == "Backend Engineer, Payments Platform"
    assert text(page, f"{DRAWER} .drawer-sub") == "Lattice Works"
    body = text(page, BODY)
    assert "wave" not in body.lower()
    assert text(page, "[data-meta]") == "The poller found this posting."
    assert text(page, "[data-locations]") == "Remote, US"
    assert page.get_attribute("[data-job-page]", "href") == "https://job-boards.greenhouse.io/lattice/jobs/4001401"
    assert text(page, "[data-part=verdict]").startswith("Apply") and "82%" in text(page, "[data-part=verdict]")
    assert text(page, "[data-version]") == "Version B"
    assert page.locator(f"{DRAWER} .track.full").count() == 1                      # the track, every step named
    assert "Builds and runs the backend services" in text(page, "[data-part=role]")
    lost = text(page, "[data-part=lost]")
    assert lost.startswith("Where the fit lost points")
    assert "Experience with event streaming (Kafka or similar), weight 3: missing" in lost
    assert "asks for 5+ years" in text(page, "[data-part=flags]")
    assert page.locator("[data-review-first]").count() == 0                        # none to review first: no such line
    fold = page.locator("[data-req-fold]")
    assert text(page, "[data-req-fold] summary") == "Requirements: 6 (3 met, 1 partial, 2 missing)"
    assert not fold.evaluate("d => d.open")                                       # closed on an apply
    jd = page.locator("[data-jd]")
    assert "Newsreader" in jd.evaluate("e => getComputedStyle(e).fontFamily")      # quoted: the serif face
    assert text(page, "[data-part=cost] h3") == "Cost so far: $0.03"
    assert "Triage" in text(page, "[data-part=cost]") and "$0.02 to $0.04" in text(page, "[data-part=cost]")
    # focus stays inside it
    for _ in range(40):
        page.keyboard.press("Tab")
        assert page.evaluate(f"document.querySelector('{DRAWER}').contains(document.activeElement)")
    # Also posted at, with Split; the read after it keeps the open fold and the drawer's scroll
    assert "New York, NY" in text(page, "[data-also]")
    fold.locator("summary").click()
    # each row's evidence and why: a step 5f reply's from its parts, a reply from before's from the row itself
    apis = page.locator("[data-req='3'] [data-evidence]")
    assert text(page, "[data-req='3'] [data-evidence]") == ("northwind: designed the REST API the partner apps were built "
                                                            "on Designed the partner REST API.")
    assert apis.locator("li").get_attribute("title") == "LM7"                       # the fact's id on hover
    several = text(page, "[data-req='1'] [data-part-evidence='1']")
    assert several == "Python: Driftwood: ran the Python services behind a freight API that partner depots called Python services."
    assert text(page, "[data-req='1'] [data-part-evidence='2']") == "Go: No Go in the facts."
    assert text(page, "[data-req='2'] [data-evidence]").startswith("northwind: moved the consignments data to PostgreSQL")
    page.locator(".drawer-body").evaluate("e => { e.scrollTop = 240; }")
    scrolled = page.locator(".drawer-body").evaluate("e => e.scrollTop")
    h.answer("POST", "/api/postings/1451/split", {"posting_id": 1451, "lead": 1401, "posting": {}})
    before = h.asked("GET", "/api/postings/{posting_id}")
    page.locator("[data-split='1451']").evaluate("b => b.click()")             # pressed where it is, with no scroll
    assert toast(page, "Split") == "Split: it waits untriaged as a row of its own."
    for _ in range(100):
        if h.asked("GET", "/api/postings/{posting_id}") > before:
            break
        page.wait_for_timeout(15)
    assert h.asked("GET", "/api/postings/{posting_id}") > before                  # read again after the action
    page.wait_for_timeout(100)
    assert fold.evaluate("d => d.open")
    assert page.locator(".drawer-body").evaluate("e => e.scrollTop") == scrolled
    # a reload reopens it
    page.reload()
    page.wait_for_selector(BODY)
    assert text(page, f"{DRAWER} h2") == "Backend Engineer, Payments Platform"
    close(page)
    assert page.evaluate("location.hash") == "#/postings"
    # opened from its row, closed: focus goes back to the row
    open_from_row(page)
    close(page)
    page.wait_for_function("document.activeElement?.closest('[data-row]')?.dataset.row === '1401'")
    # and from the row's title (the menu's The posting went with issue 1091), the list's scroll kept under it
    page.locator("[data-row='1411'] .ps-title").scroll_into_view_if_needed()
    scrolled = page.evaluate("window.scrollY")
    page.locator("[data-row='1411'] .ps-title").focus()
    page.keyboard.press("Enter")
    page.wait_for_selector(BODY)
    assert page.evaluate("location.hash") == "#/postings/1411"
    assert page.evaluate("window.scrollY") == scrolled
    close(page)
    page.wait_for_function("document.activeElement?.closest('[data-row]')?.dataset.row === '1411'")
    assert page.evaluate("window.scrollY") == scrolled


def test_a_skip_opens_its_table_and_an_archived_a_not_read_and_a_stopped_postings_drawer(harness):
    h, page = opened(harness, now="2026-11-25T20:00:00Z")   # the archiving's year, so its date is said without one
    # a model's skip: its requirement table open by default, the level's deduction said
    h.answer("GET", "/api/postings/{posting_id}", fixture="skip")
    open_from_row(page)
    assert text(page, f"{DRAWER} h2") == "Senior Backend Engineer, Ledger"
    assert page.locator("[data-req-fold]").evaluate("d => d.open")
    assert text(page, "[data-req-fold] summary") == "Requirements: 4 (2 met, 1 partial, 1 missing)"
    assert page.locator("[data-req]").count() == 4
    assert text(page, "[data-req='3'] [data-evidence]").startswith("northwind: moved the consignments data to PostgreSQL")
    assert "not scored" in text(page, "[data-req='4']")
    assert "-15: above your target level" in text(page, "[data-part=lost]")
    assert text(page, "[data-why]") == "Skip: fit 48% is under 55%."
    assert "Misleading title: the work is a different kind of job than the title says." in text(page, "[data-part=role]")
    assert text(page, "[data-review-first]") == "Review first: verdict and fit disagree"
    assert text(page, "[data-part=flags] li") == "asks for 5+ years"                 # the rest, each once
    # Archive from the drawer: free, and said
    h.answer("POST", "/api/postings/1413/archive", {"dismissed": 0, "posting": {}})
    page.click(f"{DRAWER} [data-act=archive]")
    assert toast(page, "Archived") == "Archived. Archived lists it."
    close(page)
    # an archived one: "Archived <time> ..." and Unarchive
    h.answer("GET", "/api/postings/{posting_id}", fixture="archived")
    open_from_row(page, 1402)
    archived = text(page, "[data-archived]")
    assert archived.startswith("Archived Nov 17 at ") and archived.endswith(": triaged with the old bank and prompt.")
    assert page.locator(f"{DRAWER} [data-act=unarchive]").count() == 1
    assert page.locator(f"{DRAWER} [data-act=archive]").count() == 0
    close(page)
    # one no model has read: no fit, no table, nothing spent, Triage and Tailor at its foot
    h.answer("GET", "/api/postings/{posting_id}", fixture="unread")
    h.answer("GET", "/api/postings/{posting_id}/cost", fixture="unread")
    open_from_row(page, 1403)
    assert text(page, "[data-decided]") == "Not read yet."
    assert page.locator("[data-part=requirements]").count() == 0 and page.locator("[data-part=lost]").count() == 0
    assert text(page, "[data-part=cost] h3") == "Cost so far: nothing yet"
    assert page.locator(f"{DRAWER} [data-act=triage]").count() == 1
    assert page.locator(f"{DRAWER} [data-act=tailor]").count() == 1
    close(page)
    # one a rule stopped: no model read it, and Send to the model at its foot; once sent, "Sent to the model."
    h.answer("GET", "/api/postings/{posting_id}", fixture="stopped")
    h.answer("GET", "/api/postings/{posting_id}/cost", fixture="stopped")
    open_from_row(page, 1404)
    assert text(page, "[data-decided]") == "Decided by a rule: no model read it."
    assert "outside the US" in text(page, "[data-part=verdict]")
    assert page.locator(f"{DRAWER} [data-act=send]").count() == 1
    close(page)
    h.answer("GET", "/api/postings/{posting_id}", fixture="sent-on")
    open_from_row(page, 1405)
    assert text(page, "[data-decided]") == "Sent to the model."
    assert page.locator(f"{DRAWER} [data-act=send]").count() == 0


def test_stopped_by_rules_groups_show_more_and_send_to_the_model(harness):
    h, page = opened(harness, tab="rules")
    bodies = []
    page.on("request", lambda r: bodies.append((urlsplit(r.url).path, r.post_data_json)) if r.method == "POST" else None)
    summaries = [" ".join(t.split()) for t in page.locator("[data-group-summary]").all_inner_texts()]
    assert summaries == ["Hard stops 2", "Requires citizenship 1", "Outside the US 212", "Short-term or contract 2",
                         "Title off target 3", "Outside your field 1"]
    assert page.locator("[data-group][open]").count() == 0                            # folded
    group = page.locator("[data-group=outside_us]")
    group.locator("summary").click()
    assert group.locator("[data-rule-row]").count() == 50
    assert "Showing 50 of 212." in text(page, "[data-group=outside_us]")
    assert text(page, "[data-rule-row='2003'] [data-sent]") == "Sent to the model"       # sent already: no button
    assert page.locator("[data-rule-row='2003'] [data-act=send]").count() == 0
    h.answer("GET", "/api/gate-1", fixture="more")
    page.click("[data-more=outside_us]")
    page.wait_for_function("document.querySelectorAll('[data-group=outside_us] [data-rule-row]').length === 100")
    more = [p for m, p in h.requests if m == "GET" and p.startswith("/api/gate-1?")][-1]
    query = parse_qs(urlsplit(more).query)
    last = PANEL["outside_us"][-1]
    assert query == {"group": ["outside_us"], "after": [f"{last['triage_at']}|{last['id']}"]}
    h.answer("GET", "/api/gate-1", PANEL)
    # Send to the model: asked first, with the triage's price, and no quote sent with it
    blocks = page.locator("[data-group=blocks]")
    blocks.locator("summary").click()
    page.click("[data-rule-row='1901'] [data-act=send]")
    ask = page.locator("[data-k=ask]")
    ask.wait_for()
    assert text(page, "[data-k=ask] h2") == "Send Arclight Defense, Software Engineer, Mission Systems to the model?"
    assert 'A rule stopped it: hard stop: U.S. Person ("must be a U.S. Person").' in text(page, "[data-k=ask]")
    page.wait_for_selector("[data-k=ask] [data-figure]")
    assert "$" in text(page, "[data-k=ask] [data-figure]")
    h.answer("POST", "/api/postings/1901/override", {"job_id": 77})
    asked = h.asked("GET", "/api/gate-1")
    page.click("[data-k=ask] [data-go]")
    assert toast(page, "Sent") == "Sent to the model. Its triage is queued."
    assert bodies[-1] == ("/api/postings/1901/override", {})
    for _ in range(100):
        if h.asked("GET", "/api/gate-1") > asked:
            break
        page.wait_for_timeout(15)
    assert h.asked("GET", "/api/gate-1") > asked                                      # read again after the action
    page.wait_for_timeout(100)
    # the refresh kept both open folds and the rows Show more brought
    assert group.evaluate("d => d.open") and blocks.evaluate("d => d.open")
    assert group.locator("[data-rule-row]").count() == 100
    # a row's title opens its drawer, and the tab stays Stopped by rules
    h.answer("GET", "/api/postings/{posting_id}", fixture="stopped")
    h.answer("GET", "/api/postings/{posting_id}/cost", fixture="stopped")
    page.click("[data-rule-row='2001'] [data-open-posting]")
    page.wait_for_selector(BODY)
    close(page)
    assert page.locator("[role=tab]").nth(3).get_attribute("aria-selected") == "true"
    page.wait_for_function("document.activeElement?.dataset.openPosting === '2001'")


def test_no_rule_stopped_anything(harness):
    h = harness()
    h.answer("GET", "/api/gate-1", fixture="empty")
    h.page.add_init_script("localStorage.setItem('proof.postings.list', 'rules')")
    page = h.open("#/postings", wait="[data-rules-lede]")
    assert text(page, "[data-rules-lede]") == "No rule has stopped a posting."
    assert page.locator("[data-group]").count() == 6

