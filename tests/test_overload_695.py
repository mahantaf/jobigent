"""
Issue 695: the overload rule covers every timing test, and page-load timeouts under load (docs/architecture.md §6,
Proof, the new interface: The motion checks; tests/ui/load_retry.py). A Playwright TimeoutError on a navigation or a
page load, raised while the one-minute load average is above the core count, is noted and the test skips; on a quiet
machine it fails. A reading off the clock (`holds`), motion's check 1 (`no_ghost`) and a test read whole (`read`) follow
the rule as `within` does. The load average is faked; no browser starts and nothing waits.
"""

import inspect
import os

import pytest
from _pytest.reports import TestReport
from _pytest.runner import CallInfo

from tests.ui import load_retry, motion
from tests.ui.load_retry import Missed

SKIP = pytest.skip.Exception
PLAYWRIGHT_TIMEOUT = pytest.importorskip("playwright.sync_api").TimeoutError


@pytest.fixture
def load(monkeypatch):
    """`load(x)`: the one-minute load average reads x on a machine of four cores."""
    monkeypatch.setattr(os, "cpu_count", lambda: 4)
    return lambda x: monkeypatch.setattr(os, "getloadavg", lambda: (x, x, x))


def from_playwright(call: str, said: str = "Timeout 30000ms exceeded."):
    """A Playwright TimeoutError raised inside a function named `call` in Playwright's sync API, as `page.goto` raises."""
    space = {"TimeoutError": PLAYWRIGHT_TIMEOUT}
    exec(compile(f"def {call}(said):\n    raise TimeoutError(said)\n", "site-packages/playwright/sync_api/_generated.py",
                 "exec"), space)
    try:
        space[call](said)
    except PLAYWRIGHT_TIMEOUT as e:
        return e


class Item:
    path = "tests/ui/test_frame_461.py"
    location = ("tests/ui/test_frame_461.py", 309, "test_motion_checks_1_and_14[1440-light]")
    nodeid = "tests/ui/test_frame_461.py::test_motion_checks_1_and_14[1440-light]"


def reported(error: BaseException, when: str = "call") -> TestReport:
    """The report the hook leaves for a test that raised `error` in its `when` phase."""
    def fail():
        raise error
    call = CallInfo.from_call(fail, when)
    report = TestReport(Item.nodeid, Item.location, {}, "failed", call.excinfo.getrepr(), when)
    hook = load_retry.pytest_runtest_makereport(Item(), call)
    next(hook)
    with pytest.raises(StopIteration) as done:
        hook.send(report)
    return done.value.value


# ------------------------------------------------------------- a page load that timed out


@pytest.mark.parametrize("call", ["goto", "reload", "go_back", "wait_for_load_state", "wait_for_url"])
def test_a_page_load_timeout_on_a_busy_machine_skips_with_its_reading_noted(load, call):
    load(12.4)
    report = reported(from_playwright(call))
    assert report.skipped and not report.failed
    path, line, said = report.longrepr
    assert (path, line) == (Item.path, 310)                              # 1-based, as pytest.skip reports it
    assert said == (f"Skipped: no page load on an overloaded machine: {call}: Timeout 30000ms exceeded. "
                    "(load 12.4 on 4 cores)")


def test_the_same_timeout_on_a_quiet_machine_fails(load):
    load(3.0)
    report = reported(from_playwright("goto"))
    assert report.failed and "TimeoutError" in str(report.longrepr)
    load(4.0)                                                           # at the core count is no busier than its cores
    assert reported(from_playwright("goto")).failed


def test_a_timeout_that_says_it_was_loading_a_page_is_one_wherever_it_was_raised(load):
    load(9.0)
    for said in ['Timeout 30000ms exceeded.\nnavigating to "https://jobs.ashbyhq.com/x", waiting until "load"',
                 'Timeout 20000ms exceeded while waiting for event "page"']:
        report = reported(PLAYWRIGHT_TIMEOUT(said))
        assert report.skipped and said.splitlines()[0] in report.longrepr[2]
    assert reported(from_playwright("goto"), when="setup").skipped     # a fixture's page load too


def test_any_other_failure_on_a_busy_machine_still_fails(load):
    load(14.0)
    assert reported(from_playwright("wait_for_selector", "Timeout 10000ms exceeded.")).failed   # not a page load
    assert reported(PLAYWRIGHT_TIMEOUT("Timeout 5000ms exceeded.")).failed
    assert reported(TimeoutError("navigating to x")).failed            # not Playwright's
    assert reported(AssertionError("the page ended at opacity 0.00")).failed
    assert reported(from_playwright("goto"), when="teardown").failed


def test_a_page_load_timeout_inside_a_readings_block_gives_its_notes_too(load):
    load(10.0)
    try:
        with load_retry.readings():
            load_retry.within(600, 200, 420, said="the fill")
            raise from_playwright("goto")
    except PLAYWRIGHT_TIMEOUT as e:
        report = reported(e)
    assert report.skipped
    assert report.longrepr[2].endswith("; the fill: 600.0 outside 200..420, 43% off (load 10.0 on 4 cores)")
    assert reported(from_playwright("goto")).longrepr[2].count("load 10.0") == 1    # the notes go with their report


def test_conftest_loads_the_hook():
    from tests import conftest
    assert conftest.pytest_runtest_makereport is load_retry.pytest_runtest_makereport


# ------------------------------------------------------------- a reading off the clock


def test_a_reading_that_holds_passes(load):
    load(12.0)
    assert load_retry.holds(True, "the fade") is True


def test_a_quiet_reading_that_doesnt_hold_fails_and_is_never_retried(load):
    load(2.0)
    with pytest.raises(Missed) as e:
        load_retry.holds([], "the table's opacity went [] to []")
    assert e.value.miss == float("inf") and "the table's opacity went [] to []" in str(e.value)


def test_a_busy_reading_that_doesnt_hold_skips_at_once_outside_a_block_and_at_its_end_inside(load):
    load(8.0)
    with pytest.raises(SKIP, match=r"the scratch worker did not run in 5 s \(load 8.0 on 4 cores\)"):
        load_retry.holds(False, "the scratch worker did not run in 5 s")
    ran = []
    with pytest.raises(SKIP, match="the fade"):
        with load_retry.readings():
            load_retry.holds(False, "the fade")
            ran.append("the rest")
    assert ran == ["the rest"]


def test_a_test_read_whole_keeps_its_fixtures_and_skips_at_its_end(load):
    ran = []

    @load_retry.read
    def test_it(harness, width):
        load_retry.within(500, high=400, said="the launch screen gone, ms")
        ran.append((harness, width))
    assert list(inspect.signature(test_it).parameters) == ["harness", "width"]
    load(9.0)
    with pytest.raises(SKIP, match="the launch screen gone, ms: 500.0 outside ..400, 25% off"):
        test_it("h", 390)
    assert ran == [("h", 390)]
    load(1.0)
    with pytest.raises(Missed):
        test_it("h", 390)


# ------------------------------------------------------------- motion check 1, page to page


def frames(*rows):
    """Frames of (heading, opacity, offset y)."""
    return [{"t": 16.0 * i, "h1": h, "op": op, "tx": 0.0, "ty": ty, "sy": 0, "tr": {}} for i, (h, op, ty) in enumerate(rows)]


LANDED = frames(("Tonight", 1, 0), ("Tonight", 0.4, 0), ("Postings", 0.0, 6), ("Postings", 0.6, 3), ("Postings", 1, 0))
CUT = frames(("Tonight", 1, 0), ("Tonight", 0.4, 0), ("Postings", 0.0, 6))      # the recording ended mid-rise


def test_a_page_that_lands_passes_both_ways(load):
    load(12.0)
    assert load_retry.no_ghost(LANDED, "Postings", reduced=False).startswith("opacity at the swap 0.00")
    assert motion.no_ghost(LANDED, "Postings", reduced=False).startswith("opacity at the swap 0.00")


def test_a_page_not_landed_when_the_recording_ends_fails_quiet_and_is_noted_busy(load):
    load(3.0)
    with pytest.raises(Missed, match=r"the page ended at opacity 0.00, offset \(0.0, 6.0\)"):
        load_retry.no_ghost(CUT, "Postings", reduced=False)
    with pytest.raises(AssertionError, match="the page ended at opacity 0.00"):
        motion.no_ghost(CUT, "Postings", reduced=False)                # motion's own check is unchanged
    load(12.0)
    with pytest.raises(SKIP, match=r"the page ended at opacity 0.00, offset \(0.0, 6.0\) \(load 12.0 on 4 cores\)"):
        with load_retry.readings():
            load_retry.no_ghost(CUT, "Postings", reduced=False)
    with pytest.raises(SKIP, match="never showed"):
        with load_retry.readings():
            load_retry.no_ghost(frames(("Tonight", 1, 0)), "Postings", reduced=False)


def test_how_far_the_page_travels_is_no_clocks_reading_and_fails_busy(load):
    load(12.0)
    far = frames(("Tonight", 1, 0), ("Postings", 0.0, 20), ("Postings", 1, 0))
    with pytest.raises(AssertionError, match="travelled 20.0 px, over 12"):
        with load_retry.readings():
            load_retry.no_ghost(far, "Postings", reduced=False)
    with pytest.raises(AssertionError, match="under reduced motion the page travelled 6.0 px"):
        with load_retry.readings():
            load_retry.no_ghost(LANDED, "Postings", reduced=True)
