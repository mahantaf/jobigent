"""
Issue 1503: the night's progress on Tonight, in a browser on the harness's fixtures (docs/architecture.md §6, Tonight;
docs/console/tonight.md): it stands in Tonight's run while the run is on, inside the window at every width. Its words
in every case are ui/test/night-progress-1503.test.ts's, in jsdom.
"""

import json

import pytest

from tests.ui.harness import SAMPLE, browsers, harness  # noqa: F401 (fixtures)


@pytest.mark.slow
@pytest.mark.parametrize("width", [390, 1440])
def test_tonight_shows_the_running_night(harness, width):  # noqa: F811
    running = json.loads((SAMPLE / "nightly@running.json").read_text(encoding="utf-8"))
    read = json.loads((SAMPLE / "tonight.json").read_text(encoding="utf-8"))
    h = harness("chromium", width=width)
    h.answer("GET", "/api/tonight", {**read, "tonight": running})
    page = h.open("#/tonight", wait="[data-section=run] [data-night-run]")
    run = page.locator("[data-night-run]")
    assert run.locator("[data-night-words]").inner_text().startswith("Round 2 of 3 batches. 41 of about 150 postings read.")
    assert run.locator("[data-night-requests]").inner_text() == \
        "62 batch requests read, 8 to read. $1.28 reserved for those to read."
    assert run.locator("[data-night-deferred]").inner_text().startswith("109 jobs are deferred until a batch's answers come in.")
    assert run.locator("[role=progressbar]").get_attribute("aria-valuenow") == "41"
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
