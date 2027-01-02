"""
Issue 713: the writer's marks in the workspace's Form tab, in a browser (docs/architecture.md §2.6, The form questions,
The writer's marks; §6, The writer's marks; docs/console/workspace.md, Form), on the harness's fixtures
(tests/ui/harness.py) in Chromium, one browser a module. YC's card above the form's line with Copy taking the text
alone and no box; every "Yours to answer" card with its sentence, the research beside a company reason, the box and
the withdrawn draft folded; the marks under each draft; Save sending the user's text as typed; a refresh that moves no typed
text or open fold; YC's question left to the user; the page's scans in tests/ui/test_scans.py (issue 1227); and nothing sideways at 1440, 1024 or 390 px. Marked
slow: they need the build and a browser.
"""

import pytest

from tests.ui.harness import browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

ROUTE = "/api/applications/{application_id}"
ADDRESS = "#/page/302/form"
FORM = "[data-workspace][data-settled] [data-tab-body=form]"
CLIPBOARD = ("window.__copied = []; const own = document.execCommand.bind(document);"
             " document.execCommand = (c, ...rest) => { if (c !== 'copy') return own(c, ...rest);"
             " window.__copied.push(document.activeElement.value); return true; };")              # an http origin has no navigator.clipboard: the copy command it falls back to
READS = """{
  // Counts the application's reads still open: from the fetch until its reply is parsed and, one task later, taken in
  // by the query client, whose state changes in the promise callbacks that run before that task (issue 1424).
  window.__reads = 0;
  const own = window.fetch.bind(window);
  const done = () => setTimeout(() => { window.__reads -= 1; });
  window.fetch = (input, init) => {
    const url = new URL(typeof input === 'string' ? input : input.url, location.href);
    if (!/^\\/api\\/applications\\/\\d+$/.test(url.pathname) || (init?.method ?? 'GET') !== 'GET') return own(input, init);
    window.__reads += 1;
    return own(input, init).then(reply => {
      const json = reply.json.bind(reply);
      reply.json = () => json().finally(done);
      return reply;
    }, e => { done(); throw e; });
  };
}"""
SHOW = """() => new Promise((shown, stuck) => {
  const limit = performance.now() + 5000;               // page.evaluate has no timeout of its own (issue 1499)
  const show = () => {
    if (window.__reads !== 0) {
      if (performance.now() < limit) return setTimeout(show, 10);
      return stuck(new Error(`the application's reads still open after 5 s: ${window.__reads}`));
    }
    window.dispatchEvent(new Event('visibilitychange'));
    shown();
  };
  show();
})"""                                                   # shown again in the task that found no read open: it must ask
FADED = ("() => document.getAnimations().every(a => a.playState !== 'running'"
         " || a.effect?.getComputedTiming().endTime === Infinity)")        # every fade done; a spinner's endless one left alone


def opened(harness, fixture: str, width: int = 1440, theme: str = "light"):
    h = harness(width=390 if width == 390 else 1440, theme=theme)
    if width not in (390, 1440):
        h.page.set_viewport_size({"width": width, "height": 768})
    h.page.route("**/api/applications/*/resume", lambda route: route.fulfill(status=404, body="{}",
                                                                              content_type="application/json"))
    h.answer("GET", ROUTE, fixture=fixture)
    h.page.add_init_script(READS)
    page = h.open(ADDRESS, wait=FORM)
    page.wait_for_function(FADED)                                            # the tab has faded in
    return h, page


def read_of(response) -> bool:
    """The application's own read, GET /api/applications/302, answered."""
    return response.request.method == "GET" and response.url.split("proof.test")[1].split("?")[0] == "/api/applications/302"


def settled(page) -> None:
    """The answer the browser has is taken in: two frames drawn after it, so the query client has stored it and React
    has drawn it, and no read of the client is still open when the next one is asked for."""
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(r))))")


def shown_again(h, page) -> None:
    """A refresh: the tab shown again once no read of the application is open, and its answer taken in. The query client
    asks nothing new while a read of its own is open (issue 828), as the read after a save is: a show dispatched before
    that read was taken in asked nothing, and the test failed (issue 1424). The show waits on that state, in the page."""
    asked = h.asked("GET", ROUTE)
    with page.expect_response(read_of, timeout=5_000):
        page.evaluate(SHOW)
    assert h.asked("GET", ROUTE) == asked + 1
    settled(page)


def test_every_card_and_mark_copy_save_and_a_refresh_that_moves_nothing(harness):
    h, page = opened(harness, "form-marks")
    body = page.locator(FORM)
    order = page.evaluate("""() => [...document.querySelectorAll('[data-tab-body=form] > *')]
                             .map(e => e.dataset.card || (e.hasAttribute('data-form-line') ? 'line' : e.hasAttribute('data-yours-to-do') ? 'yours' : e.hasAttribute('data-written') ? 'written' : e.hasAttribute('data-where') ? 'where' : e.tagName))""")
    assert order[:5] == ["yc", "line", "yours", "written", "where"]                 # the order of issue 473's tab
    yc = body.locator("[data-card=yc]")
    assert "YC's standard question" in yc.inner_text() and "Not read from the form." in yc.inner_text()
    assert yc.locator("textarea").count() == 0 and yc.locator("[data-note]").count() == 2
    page.evaluate(CLIPBOARD)
    yc.locator("[data-copy]").click()
    page.wait_for_function("() => document.querySelector('.toast:not(.out)')?.textContent.includes('Copied.')")
    assert page.evaluate("window.__copied") == [yc.locator("[data-text]").inner_text()]
    assert page.evaluate("document.activeElement.dataset.copy") == ""          # focus back on Copy

    cards = body.locator("[data-card=yours]")
    assert [cards.nth(i).get_attribute("data-q") for i in range(cards.count())] == ["why_larkspur", "hard_problem", "salary",
                                                                                     "portfolio"]
    assert body.locator("[data-q=why_larkspur] [data-reason]").inner_text() == \
        "I found no reason of yours that fits what this company does."
    assert "too little to read" in body.locator("[data-q=why_larkspur] [data-research=thin]").inner_text()
    assert body.locator("[data-q=why_larkspur] .pill").inner_text() == "Required"
    assert body.locator("[data-q=salary] [data-research]").count() == 0
    assert body.locator("[data-q=why_work] [data-mark=company_only]").is_visible()
    assert "how you would like your next team to work" in body.locator("[data-q=project_and_team] [data-lacks]").inner_text()
    assert body.locator("[data-q=project_and_team] [data-topic=payments]").inner_text().startswith(
        "Chose the project 5, close to thorough monitoring.")
    assert body.locator("[data-link-line]").count() == 1

    fold = body.locator("[data-q=hard_problem] details")
    assert not fold.evaluate("d => d.open")
    fold.locator("summary").click()
    box = body.locator("[data-q=salary] textarea")
    box.fill("Open to talk about it.")
    h.answer("POST", "/api/applications/{application_id}/form/answer",
             {"question": "salary", "edit": None, "edit_said": "Your edit is saved"})
    sent = []
    page.on("request", lambda r: sent.append((r.url.split("proof.test")[1], r.post_data_json)) if r.method == "POST" else None)
    with page.expect_response(read_of):                                     # the save's own read again, answered
        body.locator("[data-q=salary] [data-save]").click()
        page.wait_for_function("() => document.querySelector('.toast:not(.out)')?.textContent.includes('Your edit is saved')")
    settled(page)
    assert sent[0] == ("/api/applications/302/form/answer", {"question": "salary", "answer": "Open to talk about it."})
    shown_again(h, page)                                                     # a refresh: the tab shown again
    assert box.input_value() == "Open to talk about it." and fold.evaluate("d => d.open")
    h.close()


def test_yc_s_question_left_to_him_holds_his_saved_text(harness):
    h, page = opened(harness, "form-yc-thin")
    yc = page.locator(f"{FORM} [data-card=yc]")
    assert yc.locator("[data-reason]").inner_text() == \
        "I know too little about what this company builds to say why it interests you."
    assert yc.locator("[data-research=none]").inner_text() == "Research: no company site known."
    assert yc.locator("textarea").input_value() == "I want to help clinics stop losing patients to handoff errors."
    assert yc.locator("[data-copy]").count() == 0
    assert page.locator(f"{FORM} [data-written]").count() == 0
    h.close()


def test_nothing_scrolls_sideways_at_1440_1024_or_390(harness):
    h, page = opened(harness, "form-marks")
    for width, height in ((1440, 900), (1024, 768), (390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(150)
        assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 0, width
        assert page.locator(f"{FORM} [data-card=yc]").is_visible(), width
    h.close()
