"""
Issue 1668: the size of "No score" and "Not read yet" on a Tonight row with no page (docs/architecture.md §6, Proof, the
new interface: Tonight; docs/console/tonight.md), on the harness's fixtures (tests/ui/harness.py) in Chromium: the small
size, as the row's title. Marked slow: it needs the build and a browser.
"""

import copy
import json

import pytest

from tests.ui.harness import SAMPLE, browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

SIZE = "e => getComputedStyle(e).fontSize"


def test_no_score_and_not_read_yet_print_at_the_small_size(harness):  # noqa: F811
    read = copy.deepcopy(json.loads((SAMPLE / "tonight.json").read_text(encoding="utf-8")))
    base = read["to_tailor"][0]
    unread, unscored = ({**base, "id": 9001 + i, "triage_score": None, "resume_path": None, "triage_verdict": verdict}
                        for i, verdict in enumerate((None, "skip")))
    read["to_tailor"] = [unread, unscored]
    h = harness("chromium")
    h.answer("GET", "/api/tonight", read)
    page = h.open("#/tonight", wait='#view [data-row="9001"]')
    small = page.eval_on_selector('[data-row="9001"] .tn-ti', SIZE)
    assert small != page.eval_on_selector('[data-row="9001"] .tn-trk', SIZE)      # the cell itself is the page's size
    for row, words in ((9001, "Not read yet"), (9002, "No score")):
        text = page.locator(f'[data-row="{row}"] .tn-trk').get_by_text(words, exact=True)
        assert text.evaluate(SIZE) == small, words
