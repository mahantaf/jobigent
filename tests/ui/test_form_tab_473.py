"""
Issue 473: the Form tab's questions and Tonight's answers card in a browser (docs/architecture.md §6, Proof, the new
interface: The workspace, Form; Tonight, Needs you's cards; docs/console/workspace.md and docs/console/tonight.md), on
the harness's fixtures (tests/ui/harness.py) in Chromium, one browser a module, each test checking as much as it can in
one page load. Every section and row of the tab; a draft's live count against its limit; the user's edit saved, the request
carrying the user's text as typed, and shown after a refresh that moves no typed text, open fold or focus; Redraft through the
Ask with replace_edit, Use the earlier draft, and both waiting while a form job runs and gone once the posting closed;
a close wording used only on the user's click; the parked fill's card on Tonight, its questions, the posting's part, the live
count, Use it here too and Save answers through the Ask; a sent application read only; the page's scans in tests/ui/test_scans.py (issue 1227); and nothing
sideways at 1440, 1024 or 390 px. Marked slow: they need the build and a browser.
"""

import json

import pytest

from tests.ui.harness import SAMPLE, browsers, drawn, harness, open_needs, still  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

ROUTE = "/api/applications/{application_id}"
FORM = "[data-workspace][data-settled] [data-tab-body=form]"
FULL = json.loads((SAMPLE / "applications.{application_id}@form-full.json").read_text(encoding="utf-8"))
COVER = "I keep it short: I build the tools engineers ship with, and I want to build yours."


def opened(harness, fixture: str, width: int = 1440, theme: str = "light"):
    h = harness("chromium", width=390 if width == 390 else 1440, theme=theme)
    if width not in (390, 1440):
        h.page.set_viewport_size({"width": width, "height": 768})
    h.page.route("**/api/applications/*/resume", lambda route: route.fulfill(status=404, body="{}",
                                                                              content_type="application/json"))
    h.answer("GET", ROUTE, fixture=fixture)
    page = h.open("#/page/302/form", wait=FORM)
    still(page)   # the tab has faded in
    return h, page


def writes(page) -> list:
    sent = []
    page.on("request", lambda r: sent.append((r.method, r.url.split("proof.test")[1], r.post_data_json))
            if r.method in ("POST", "PUT", "PATCH", "DELETE") else None)
    return sent


def toast(page, text: str) -> None:
    page.wait_for_function("t => document.querySelector('.toast:not(.out)')?.textContent.includes(t)", arg=text)


def landed(h, page) -> None:
    """Waits until every read of the application already asked has landed: a tab shown again while the read after a
    write is still on its way asks nothing new, since the one on its way answers it."""
    page.evaluate("performance.setResourceTimingBufferSize(10000)")
    done = """() => performance.getEntriesByType('resource')
                      .filter(e => /^\\/api\\/applications\\/\\d+$/.test(new URL(e.name).pathname)).length"""
    for _ in range(100):
        if page.evaluate(done) >= h.asked("GET", ROUTE):
            break
        page.wait_for_timeout(20)
    page.wait_for_timeout(50)                                                # its reply read by the query client


def refresh(h, page) -> None:
    landed(h, page)
    asked = h.asked("GET", ROUTE)
    page.evaluate("window.dispatchEvent(new Event('visibilitychange'))")      # the tab shown again: the read is asked
    for _ in range(300):                                                     # five seconds of frames at most
        if h.asked("GET", ROUTE) > asked:
            break
        drawn(page, 1)
    assert h.asked("GET", ROUTE) > asked
    landed(h, page)                                                          # its reply came
    drawn(page)


def test_every_section_and_row_an_edit_saved_and_shown_after_a_refresh(harness):
    h, page = opened(harness, "form-full")
    sent = writes(page)
    body = page.locator(FORM)
    order = page.evaluate("""() => [...document.querySelectorAll('[data-tab-body=form] > *')].map(e =>
        e.hasAttribute('data-form-line') ? 'line' : e.hasAttribute('data-note-line') ? 'note'
        : e.hasAttribute('data-yours-to-do') ? 'yours' : e.hasAttribute('data-written') ? 'written'
        : e.hasAttribute('data-where') ? 'where' : e.hasAttribute('data-form-acts') ? 'acts'
        : e.hasAttribute('data-add') ? 'add' : e.hasAttribute('data-folded') ? 'folded' : e.tagName)""")
    assert order == ["line", "note", "yours", "written", "where", "acts", "add", "folded"]
    assert body.locator("[data-form-line]").inner_text().startswith("Read from its page Nov 28, ")
    yours = body.locator("[data-yours-to-do]")
    assert "Have you worked for Larkspur Health before?" in yours.locator("[data-flags]").inner_text()
    assert yours.locator("[data-card=not-drafted][data-q=team] [data-not-drafted]").inner_text().startswith("Not drafted yet.")
    assert "it's yours to answer or leave blank" in yours.locator("[data-ai-line]").inner_text()
    assert "a consent is yours alone to give" in yours.locator("[data-at-submit]").inner_text()
    assert yours.locator("[data-saved-answer]").inner_text() == "Answered from your saved answer. Sam"
    written = body.locator("[data-written]")
    assert written.locator("[data-q=hard_problem] [data-failed]").inner_text() == \
        "Didn't pass: It runs to 4 sentences; the limit is 3."
    assert written.locator("[data-q=hard_problem] [data-count][data-over]").inner_text().startswith("4 of 1 to 3 sentences")
    assert written.locator("[data-edit-line]").inner_text() == "Edit each draft before you send it, if only one sentence."
    assert written.locator("[data-q=why_larkspur] [data-saved]").inner_text() == "Your edit is saved"

    fold = body.locator("[data-filled] details")                             # a fold opened before the refresh
    fold.locator("summary").click()
    other = written.locator("[data-q=hard_problem] textarea")                # typed and not saved
    other.fill("One sentence only.")
    box = written.locator("[data-q=cover_letter] textarea")
    box.fill(COVER)
    assert written.locator("[data-q=cover_letter] [data-count]").inner_text() == "17 of 250 to 300 words"
    h.answer("POST", "/api/applications/{application_id}/form/answer",
             {"question": "cover_letter", "edit": {"text": COVER, "at": "2026-11-29T20:00:00Z", "words": 17,
                                                   "characters": len(COVER)}, "edit_said": "Your edit is saved"})
    written.locator("[data-q=cover_letter] [data-save-edit]").click()
    toast(page, "Your edit is saved")
    assert sent == [("POST", "/api/applications/302/form/answer", {"question": "cover_letter", "answer": COVER})]

    saved = json.loads(json.dumps(FULL))                                     # the read after the save holds the user's edit
    cover = next(q for q in saved["form"]["drafted"] if q["name"] == "cover_letter")
    cover.update({"edit": {"text": COVER, "at": "2026-11-29T20:00:00Z", "words": 17, "characters": len(COVER)},
                  "edit_said": "Your edit is saved"})
    h.answer("GET", ROUTE, saved)
    other.focus()
    refresh(h, page)
    assert box.input_value() == COVER
    assert written.locator("[data-q=cover_letter] [data-saved]").inner_text() == "Your edit is saved"
    assert other.input_value() == "One sentence only."                       # typed text, focus and the fold stay
    assert page.evaluate("document.activeElement === document.querySelector('[data-q=hard_problem] textarea')")
    assert fold.evaluate("d => d.open")
    h.close()


def test_redraft_and_the_earlier_draft_their_rules_and_the_ask(harness):
    pending = json.loads((SAMPLE / "applications.{application_id}@form-pending.json").read_text(encoding="utf-8"))
    gone = json.loads((SAMPLE / "applications.{application_id}@form-gone.json").read_text(encoding="utf-8"))
    h, page = opened(harness, "form-full")
    sent = writes(page)
    card = page.locator(f"{FORM} [data-q=why_larkspur]")
    card.locator("[data-redraft]").click()
    card.locator("[data-redraft-box] textarea").fill("Say more about the clinics.")
    card.locator("[data-redraft-go]").click()
    dialog = page.locator("dialog[data-k=ask]")
    dialog.wait_for()
    assert "Redrafting replaces your edit with a new draft, and your edit is not kept." in dialog.inner_text()
    assert "Your note: Say more about the clinics." in dialog.inner_text()
    assert sent == []                                                        # nothing before the user's yes
    h.answer("POST", "/api/applications/{application_id}/form/redraft", {"job_id": 4891, "form": FULL["form"]})
    dialog.locator("[data-go]").click()
    toast(page, "Redrafting the answer.")
    assert sent[0][1] == "/api/applications/302/form/redraft"
    assert {k: sent[0][2][k] for k in ("key", "note", "replace_edit")} == \
        {"key": "why_larkspur", "note": "Say more about the clinics.", "replace_edit": True}
    assert "quoted" in sent[0][2]

    card.locator("[data-earlier] summary").click()
    h.answer("POST", "/api/applications/{application_id}/form/earlier", FULL["form"])
    card.locator("[data-use-earlier]").click()
    toast(page, "The earlier draft is back.")
    assert sent[1] == ("POST", "/api/applications/302/form/earlier", {"key": "why_larkspur"})

    h.answer("GET", ROUTE, pending)                                          # a form job runs: they wait
    refresh(h, page)
    assert page.locator(f"{FORM} [data-pending]").inner_text() == "Reading or drafting the form…"
    assert card.locator("[data-redraft]").is_disabled() and card.locator("[data-use-earlier]").is_disabled()
    assert page.locator(f"{FORM} [data-read-form]").is_disabled()
    h.answer("GET", ROUTE, gone)                                             # the posting closed: they go
    refresh(h, page)
    assert card.locator("[data-redraft]").count() == 0 and card.locator("[data-use-earlier]").count() == 0
    assert page.locator(f"{FORM} [data-add]").count() == 0 and page.locator(f"{FORM} [data-paste]").count() == 0
    h.close()


def test_a_close_wording_is_used_only_on_his_click_and_a_sent_application_is_read_only(harness):
    h, page = opened(harness, "form-full")
    sent = writes(page)
    offer = page.locator(f"{FORM} [data-offer='7']")
    assert offer.locator("p").first.inner_text() == 'You answered "Website" to a close wording. Use it here too?'
    page.wait_for_timeout(300)
    assert sent == []
    h.answer("POST", "/api/answers/{answer_id}/wordings", {})
    offer.locator("[data-use-it]").click()
    toast(page, "Kept. Your saved answer answers this wording from now on.")
    assert sent == [("POST", "/api/answers/7/wordings", {"wording": "Personal website or portfolio"})]
    assert offer.locator("[data-use-it]").is_disabled()

    h.answer("GET", ROUTE, fixture="form-sent")
    page.evaluate("location.hash = '#/page/303/form'")
    page.wait_for_selector("[data-workspace='303'][data-settled] [data-tab-body=form]")
    still(page)
    form = page.locator("[data-workspace='303'] [data-tab-body=form]")
    assert form.locator("[data-written]").count() == 1 and form.locator("[data-yours-to-do]").count() == 1
    for sel in ("textarea", "input", "select", "[data-redraft]", "[data-read-form]", "[data-add]", "[data-remove]",
                "[data-use-it]", "[data-save-edit]"):
        assert form.locator(sel).count() == 0, sel
    assert form.locator("[data-q=why_larkspur] [data-text]").inner_text().startswith("Your records platform sits where")
    h.close()


def test_the_parked_fill_s_card_on_tonight(harness):
    h = harness("chromium")
    h.answer("GET", "/api/tonight", fixture="cards")
    h.answer("GET", "/api/jobs/{job_id}", fixture="cards")
    h.answer("GET", ROUTE, fixture="cards")
    page = h.open("#/tonight", wait="#view [data-page]")
    sent = writes(page)
    open_needs(page)                                                        # closed until the user opens it (issue 1085)
    page.locator(".tn-more button").click()                                 # the list shows 8; the card is past them
    card = page.locator('[data-stop="answers"]')
    answer = card.locator("[data-action='0']")
    assert answer.inner_text() == "Answer" and answer.get_attribute("aria-expanded") == "false"
    answer.click()
    card.locator("[data-parked] [data-field=start_date]").wait_for()
    assert answer.get_attribute("aria-expanded") == "true"
    start = card.locator("[data-field=start_date]")
    assert "nightly builds onto the shared cache" in start.locator("[data-refers]").inner_text()
    start.locator("textarea").fill("In January, and the shared cache first.")
    assert start.locator("[data-count]").inner_text() == "7 of at most 120 words"
    assert start.locator("[data-draft-one]").is_visible()
    rust = card.locator("[data-field=years_rust]")
    assert rust.locator("input").input_value() == ""                        # never assumed
    h.answer("POST", "/api/answers/{answer_id}/wordings", {})
    rust.locator("[data-use-it]").click()
    page.wait_for_function("() => document.querySelector('[data-field=years_rust] input').value === '3'")
    assert sent == [("POST", "/api/answers/12/wordings",
                     {"wording": "How many years have you written Rust professionally?"})]
    card.locator("[data-save-answers]").click()
    dialog = page.locator("dialog[data-k=ask]")
    dialog.wait_for()
    assert "Answer and run the form fill again for Brightwater?" in dialog.inner_text()
    h.answer("POST", "/api/jobs/{job_id}/answer", {"ok": True})
    dialog.locator("[data-go]").click()
    toast(page, "Answered 2. The fill runs again.")
    body = sent[1][2]
    assert sent[1][1] == "/api/jobs/4807/answer"
    assert body["answers"] == {"years_rust": "3", "start_date": "In January, and the shared cache first."}
    page.wait_for_function("() => !document.querySelector('[data-stop=answers]:not([data-leaving])')")
    h.close()


def test_the_parked_fill_in_the_form_tab(harness):
    h = harness("chromium")
    h.answer("GET", "/api/jobs/{job_id}", fixture="form-parked")
    h.page.route("**/api/applications/*/resume", lambda route: route.fulfill(status=404, body="{}",
                                                                              content_type="application/json"))
    h.answer("GET", ROUTE, fixture="form-parked")
    page = h.open("#/page/302/form", wait=f"{FORM} [data-parked] [data-field=team]")
    parked = page.locator(f"{FORM} [data-yours-to-do] [data-parked]")
    assert parked.locator("[data-field=years_rust] input").count() == 1
    assert "a team of six" in parked.locator("[data-field=team] [data-refers]").inner_text()
    h.close()


def test_nothing_scrolls_sideways_at_1440_1024_or_390(harness):
    h, page = opened(harness, "form-full")
    for width, height in ((1440, 900), (1024, 768), (390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(150)
        assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 0, width
        assert page.locator(f"{FORM} [data-written]").is_visible(), width
    h.close()
