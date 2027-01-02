"""
Issue 1169: how a letter or an answer was built, in the workspace's Form tab, in a browser (docs/architecture.md §6,
The writer's marks; docs/console/workspace.md, Form), on the harness's `@form-built` fixture in Chromium. Under each draft
of the whole-text writer: a letter's report and the flags left, on their sentences; "How it was built" and "What a cold
reader got", closed by default; "What an outside reader noticed" only where the draft stores the outside reader's
record, each comment on its numbered sentences with its kind and the model's name; nothing under another writer's draft.
An open fold survives a refresh; axe in both themes; nothing sideways at 1440, 1024 or 390 px. planned.ts types
`whole` key for key with contract.WholeText. The browser tests are marked slow: they need the build and a browser.
"""

import json
import re

import pytest

from jobagent import contract
from tests.ui.conftest import UI
from tests.ui.harness import SAMPLE, browsers, harness  # noqa: F401 (fixtures)
from tests.ui.test_form_marks_713 import FORM, opened, shown_again

FIXTURE = SAMPLE / "applications.{application_id}@form-built.json"
PLANNED = UI / "src" / "api" / "planned.ts"
BUILT_TS = UI / "src" / "pages" / "workspace" / "whole.ts"


def drafted() -> dict:
    return {q["name"]: q for q in json.loads(FIXTURE.read_text(encoding="utf-8"))["form"]["drafted"]}


def ts_keys(name: str) -> set[str]:
    text = PLANNED.read_text(encoding="utf-8")
    body = text[text.index(f"export interface {name} "):]
    body = body[:body.index("\n}\n")]
    return set(re.findall(r"^  (\w+)\??:", body, re.M))


@pytest.mark.parametrize("ts,model", [("WholeText", contract.WholeText), ("WholePlan", contract.WholePlan),
                                      ("WholeRead", contract.WholeRead), ("WholeReport", contract.WholeReport),
                                      ("WholeFlag", contract.WholeFlag), ("WholeOutside", contract.WholeOutside)])
def test_planned_types_whole_key_for_key_with_the_contract(ts, model):
    assert ts_keys(ts) == set(model.model_fields)


def test_the_words_name_every_fault_and_kind_the_writer_has():
    from jobagent import writer
    text = BUILT_TS.read_text(encoding="utf-8")
    for block, keys in (("FAULTS", writer.FAULTS), ("KINDS", writer.OUTSIDE_KINDS)):
        body = text[text.index(f"export const {block}"):]
        body = body[:body.index("};")]
        assert set(re.findall(r"^  (\w+):", body, re.M)) == set(keys), block
    assert "—" not in text


@pytest.mark.slow
def test_the_report_the_flags_and_the_three_folds_closed_by_default(harness):
    h, page = opened(harness, "form-built")
    body = page.locator(FORM)
    letter, why, old = (body.locator(f"[data-q={n}]") for n in ("cover_letter", "why_work", "anything_else"))
    data = drafted()
    report = letter.locator("[data-report]")
    assert "Nothing here fails it." in report.inner_text()
    assert letter.locator("[data-report-line=share]").inner_text().startswith("The split: who you are 21%, the story 36%")
    assert letter.locator("[data-report-line=figures]").inner_text() == "Figures (1): 2019."
    assert letter.locator("[data-report-line=other-side]").count() == 0 and letter.locator("[data-report-line=wish]").count() == 0
    assert why.locator("[data-report]").count() == 0                                        # an answer has no report
    (flag,) = data["cover_letter"]["whole"]["flags"]
    shown = letter.locator("[data-flags-left] [data-flag=long]")
    assert shown.locator("mark").inner_text() == flag["sentence"] and "(27 words)" in shown.inner_text()
    assert why.locator("[data-flags-left] [data-kind=fails]").inner_text().count("Didn't pass") == 1

    folds = letter.locator("[data-whole] details")
    assert [folds.nth(i).locator("summary").inner_text() for i in range(folds.count())] == \
        ["How it was built", "What a cold reader got", "What an outside reader noticed"]
    assert not any(folds.nth(i).evaluate("d => d.open") for i in range(folds.count()))       # closed by default
    assert [s.inner_text() for s in why.locator("[data-whole] summary").all()] == ["How it was built", "What a cold reader got"]
    assert old.locator("[data-whole]").count() == 0                                         # another writer's draft

    letter.locator("[data-built] summary").click()
    built = letter.locator("[data-built]")
    assert built.locator("[data-part=tie]").inner_text().count("evaluation loops for billing agents") == 1
    assert "the number of postings he labeled" in built.locator("[data-part=left_out]").inner_text()
    assert "Medical billing codes" in built.locator("[data-part=not_his]").inner_text()
    assert "300 postings" in built.locator("[data-first-text]").inner_text()
    letter.locator("[data-cold] summary").click()
    cold = letter.locator("[data-cold]")
    assert cold.locator("[data-read-said]").inner_text().startswith("A cold reader got: He checks a model")
    assert cold.locator("[data-fault=untied] mark").inner_text() == "I also did research at Tidewater, published in 2019."
    letter.locator("[data-outside] summary").click()
    outside = letter.locator("[data-outside]")
    assert "openai/gpt-5.2" in outside.locator("[data-outside-model]").inner_text()
    pair = outside.locator("[data-comment=undersells]")
    assert pair.locator("xpath=span[1]").inner_text() == "Sentences 7 and 8, Undersells you"
    assert [m.get_attribute("data-n") for m in pair.locator("mark").all()] == ["7", "8"]
    shown_again(h, page)                                                                    # a refresh moves no fold
    assert all(folds.nth(i).evaluate("d => d.open") for i in range(folds.count()))
    h.close()


@pytest.mark.slow
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_axe_in_both_themes_with_every_fold_open(harness, theme):
    h, page = opened(harness, "form-built", theme=theme)
    for summary in page.locator(f"{FORM} [data-whole] summary").all():
        summary.click()
    h.axe()
    h.close()


@pytest.mark.slow
def test_nothing_scrolls_sideways_at_1440_1024_or_390(harness):
    h, page = opened(harness, "form-built")
    for summary in page.locator(f"{FORM} [data-whole] summary").all():
        summary.click()
    for width, height in ((1440, 900), (1024, 768), (390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(150)
        assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 0, width
    h.close()
