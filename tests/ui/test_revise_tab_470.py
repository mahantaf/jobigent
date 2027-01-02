"""
Issue 470: the workspace's Revise tab in a browser (docs/architecture.md §6, Proof, the new interface: The workspace,
Revise; docs/console/workspace.md), on the harness's fixtures (tests/ui/harness.py) in Chromium, one browser a module.
The ticks and their defaults, and the user's words, kept across a refresh; Ask for fixes, its question and the 3 s rereads of
the fixes until they land; a structural revise free, and its question saying it replaces the revised page waiting; a
change the tailor refused and a refused send, each above the box with the user's words kept and Tailor again where that is
the way out; the page's scans in tests/ui/test_scans.py (issue 1227); and nothing sideways at 1440, 1024 or 390 px. Marked slow: they need the build and a
browser.
"""

import json

import pytest

from tests.ui.harness import SAMPLE, browsers, harness, still  # noqa: F401 (fixtures)
from tests.ui.test_workspace import read_again

pytestmark = pytest.mark.slow

ROUTE = "/api/applications/{application_id}"
FIXES = "/api/applications/{application_id}/fixes"
REVISE = "[data-workspace][data-settled] [data-tab-body=revise]"


def fixture(name: str) -> dict:
    return json.loads((SAMPLE / f"applications.{{application_id}}@{name}.json").read_text(encoding="utf-8"))


def opened(harness, name: str, theme: str = "light", clock: bool = False):
    h = harness(width=1440, theme=theme, clock=clock)
    h.page.route("**/api/applications/*/resume", lambda route: route.fulfill(status=404, body="{}",
                                                                              content_type="application/json"))
    h.answer("GET", ROUTE, fixture=name)
    page = h.open("#/page/302/revise", wait=REVISE)
    still(page)   # the tab has faded in
    return h, page


def show(h, page, name: str, at: int) -> None:
    h.answer("GET", ROUTE, fixture=name)
    page.evaluate(f"location.hash = '#/page/{at}/revise'")
    page.wait_for_selector(f"[data-workspace='{at}'][data-settled] [data-tab-body=revise]")
    still(page)


def ticks(page) -> list[bool]:
    return page.eval_on_selector_all(f"{REVISE} [data-tick]",
                                     "ts => ts.sort((a, b) => a.dataset.tick - b.dataset.tick).map(t => t.checked)")


def posts(page) -> list:
    sent = []
    page.on("request", lambda r: sent.append((r.url.split("proof.test")[1], r.post_data_json)) if r.method == "POST" else None)
    return sent


def test_ticks_defaults_and_words_kept_across_a_refresh_and_nothing_to_send(harness):
    h, page = opened(harness, "revise-fixes")
    body = page.locator(REVISE)
    assert ticks(page) == [True, True, False, True, True]                     # the reply's defaults
    assert body.locator("[data-row=send] [data-fix-row]").count() == 4
    assert "Why you might want it:" in body.locator("[data-row=other]").inner_text()
    assert body.locator("[data-projected-score]").inner_text() == "page 84.8 projected"
    rewrite = body.locator("[data-fix-row='4'] details")
    rewrite.locator("summary").click()
    assert "Before:" in rewrite.inner_text() and "After:" in rewrite.inner_text()

    body.locator("[data-tick='0']").uncheck()
    body.locator("[data-tick='2']").check()
    area = body.locator("[data-change] textarea")
    area.fill("Lead with the deploy tool.")
    area.focus()
    pane = page.locator("[data-pane]")
    pane.evaluate("p => { p.scrollTop = 120; }")
    top = pane.evaluate("p => p.scrollTop")
    read_again(h, page)                                                     # a refresh: the tab shown again
    assert ticks(page) == [False, True, True, True, True]
    assert area.input_value() == "Lead with the deploy tool."
    assert rewrite.evaluate("d => d.open") and pane.evaluate("p => p.scrollTop") == top
    assert page.evaluate("document.activeElement.tagName") == "TEXTAREA"

    page.get_by_role("tab", name="Review", exact=True).click()             # another tab and back
    page.get_by_role("tab", name="Revise", exact=True).click()
    page.wait_for_selector(REVISE)
    assert ticks(page) == [False, True, True, True, True]
    assert page.locator(f"{REVISE} [data-change] textarea").input_value() == "Lead with the deploy tool."

    for at in range(5):
        page.locator(f"{REVISE} [data-tick='{at}']").uncheck()
    page.locator(f"{REVISE} [data-change] textarea").fill("")
    page.locator(f"{REVISE} [data-send-revise]").click()
    assert page.locator(f"{REVISE} [data-nothing-sent]").inner_text() == "Write your change or tick a fix"
    assert page.locator("dialog[data-k=ask][open]").count() == 0
    h.close()


def test_ask_for_fixes_and_the_three_second_rereads(harness):
    h, page = opened(harness, "revise-ask-send", clock=True)                  # its 3 s pass as run_for moves the clock
    sent = posts(page)
    body = page.locator(REVISE)
    assert "it didn't ask for them" in body.locator("[data-ask-fixes=send]").inner_text()
    body.locator("[data-ask-for-fixes]").click()
    page.wait_for_selector("dialog[data-k=ask-fixes][open]")
    dialog = page.locator("dialog[data-k=ask-fixes]")
    assert "Ask for the fixes of Larkspur Health?" in dialog.inner_text()
    page.wait_for_selector("dialog[data-k=ask-fixes] [data-figure]")
    h.answer("POST", "/api/review", {"job_id": 91})
    h.answer("GET", FIXES, fixture="asking")
    h.answer("GET", ROUTE, fixture="revise-asking")
    before = h.asked("GET", FIXES)
    page.click("dialog[data-k=ask-fixes] [data-go]")
    page.wait_for_selector(f"{REVISE} [data-asking-fixes]")
    assert sent[-1][0] == "/api/review" and sent[-1][1]["fixes_only"] is True and "quoted" in sent[-1][1]
    for ms in (3_000, 3_000, 600):                                           # two more rereads, 3 s apart
        page.clock.run_for(ms)
        page.wait_for_timeout(200)                                           # a moment for a read's reply to land
    rereads = h.asked("GET", FIXES) - before
    assert 2 <= rereads <= 4, rereads
    h.answer("GET", FIXES, fixture="asked")                                  # the fixes land
    h.answer("GET", ROUTE, fixture="revise-fixes")
    page.clock.run_for(3_000)
    page.wait_for_selector(f"{REVISE} [data-row=send] [data-fix-row]", timeout=8_000)
    assert page.locator(f"{REVISE} [data-asking-fixes]").count() == 0
    settled = h.asked("GET", FIXES)
    page.clock.run_for(3_500)
    page.wait_for_timeout(200)
    assert h.asked("GET", FIXES) == settled                                  # no reread once they landed

    show(h, page, "revise-ask-not-send", 303)                                # its second form
    assert "Not at send yet" in page.locator(f"{REVISE} [data-ask-fixes=not-send]").inner_text()
    h.close()


def test_a_structural_revise_is_free_and_its_question_says_it_replaces_the_waiting_page(harness):
    h, page = opened(harness, "revise-waiting")
    sent = posts(page)
    body = page.locator(REVISE)
    assert "page 84.0 projected. Revise here replaces it." in body.locator("[data-waiting]").inner_text()
    assert "Free" in body.locator("[data-free]").inner_text()
    body.locator("[data-send-revise]").click()
    page.wait_for_selector("dialog[data-k=ask][open]")
    dialog = page.locator("dialog[data-k=ask]")
    assert dialog.locator("[data-figure]").inner_text() == "Free"
    words = dialog.inner_text()
    assert "Revise Larkspur Health?" in words and "It sends 2 fixes." in words
    assert "Revising again replaces it, and that page is discarded." in words
    assert "no model call and no review" in words
    h.answer("POST", "/api/revise", {"job_id": 96})
    page.click("dialog[data-k=ask] [data-go]")
    page.wait_for_function("() => document.querySelector('.toast:not(.out)')?.textContent.includes('Revise queued.')")
    url, sent_body = sent[-1]
    assert url == "/api/revise" and sent_body["replace_waiting"] == 13 and sent_body["change"] is None
    assert "quoted" not in sent_body and [f["action"] for f in sent_body["fixes"]] == ["swap", "move"]

    body.locator("[data-change] textarea").fill("Lead with the deploy tool.")   # words: the model, and its range
    assert body.locator("[data-free]").count() == 0
    h.close()


def test_a_refusal_above_the_box_with_his_words_kept(harness):
    h, page = opened(harness, "revise-refused")
    body = page.locator(REVISE)
    said = body.locator("[data-not-made]")
    assert "Your change was not made" in said.inner_text() and "the bank doesn't hold" in said.inner_text()
    area = body.locator("[data-change] textarea")
    assert area.input_value() == "Lead with the deploy tool and say it runs on Kubernetes."
    assert said.bounding_box()["y"] < area.bounding_box()["y"]
    assert body.locator("[data-remembered]").count() == 1

    area.fill("Drop the linter and say J7 comes first.")
    sent = posts(page)
    body.locator("[data-send-revise]").click()                               # Not now: nothing sent, the user's words kept
    page.wait_for_selector("dialog[data-k=ask][open] [data-figure]")
    page.click("dialog[data-k=ask][open] .btn.quiet")
    page.wait_for_timeout(250)
    assert sent == [] and area.input_value() == "Drop the linter and say J7 comes first."
    body.locator("[data-send-revise]").click()                               # a send the route refuses
    page.wait_for_selector("dialog[data-k=ask][open] [data-figure]")
    line = "Your change would leave the page breaking a rule. Change your words and send it again."
    h.answer("POST", "/api/revise", {"detail": {"message": line, "way_out": "tailor_again"}}, status=409)
    page.click("dialog[data-k=ask] [data-go]")
    page.wait_for_function("t => document.querySelector('[data-not-made] [data-reason]')?.textContent === t", arg=line)
    page.wait_for_timeout(200)
    assert page.locator("dialog[data-k=ask][open]").count() == 0           # the question closed, the sentence in the tab
    assert sent[-1][0] == "/api/revise" and sent[-1][1]["change"] == "Drop the linter and say J7 comes first."
    assert body.locator("[data-not-made] [data-reason]").inner_text() == line
    assert area.input_value() == "Drop the linter and say J7 comes first."
    body.locator("[data-not-made] [data-tailor-again]").click()
    page.wait_for_selector("dialog[data-k=ask][open]")
    assert "Tailor a page for Larkspur Health?" in page.inner_text("dialog[data-k=ask][open]")
    page.click("dialog[data-k=ask][open] .btn.quiet")

    show(h, page, "revise-closed", 303)                                      # no Revise at all: why, and Tailor again
    assert page.locator(f"{REVISE} [data-cant-run]").inner_text().startswith("Revise can't run: this page was written from facts")
    assert page.locator(f"{REVISE} [data-cant-run] [data-tailor-again]").count() == 1
    show(h, page, "revise-nothing", 304)
    assert page.locator(f"{REVISE} [data-nothing-to-tick]").inner_text().endswith("Your change can still go.")
    show(h, page, "revise-running", 305)
    assert page.locator(f"{REVISE} [data-revising] .job-words").inner_text() == "A revise for this page is running."
    show(h, page, "sent", 306)
    assert page.locator(f"{REVISE} [data-read-only]").inner_text() == "Sent, so this page is read only."
    h.close()

