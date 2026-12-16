"""
Issue 660: the timing tests that failed under the server's load (docs/architecture.md §5, the routes' budgets; §6, The
motion checks). One rule (the architect, fix round of pull request 661): a wall-clock check that misses while the load
average is above the core count is no reading; it is noted, and the test skips at the end of its `readings` block once
every other assertion has run. On a machine no busier than its cores it fails, and a near miss is retried once
(tests/ui/load_retry.py). A route's budget is read in its own CPU time, measured again while the machine is busy
(tests/route_budget.py). The load average is faked here, a loaded and a quiet reading of each kind; nothing waits.
"""

import os

import pytest

from tests import route_budget
from tests.ui import load_retry
from tests.ui.load_retry import Missed, once_more, readings, within

SKIP = pytest.skip.Exception


@pytest.fixture
def load(monkeypatch):
    """`load(x)`: the one-minute load average reads x on a machine of four cores."""
    monkeypatch.setattr(os, "cpu_count", lambda: 4)
    monkeypatch.setattr(route_budget.time, "sleep", lambda s: None)
    monkeypatch.setattr(load_retry.time, "sleep", lambda s: None)
    return lambda x: monkeypatch.setattr(os, "getloadavg", lambda: (x, x, x))


# ------------------------------------------------------------- a window: quiet, it fails; loaded, it is no reading


def test_a_reading_inside_its_window_passes_and_returns_itself(load):
    load(12.0)
    with readings() as notes:
        assert within(300, 200, 420, said="the fill") == 300
        assert within(420, 200, 420, said="the fill") == 420
        assert within(9, 8, 10.5, said="the rise") == 9
        assert within(0, high=260, said="the Ask") == 0
    assert notes == []


def test_a_quiet_miss_fails_saying_by_how_much_of_the_bound(load):
    load(3.0)
    with pytest.raises(Missed) as e:
        within(441, 200, 420, said="the fill")
    assert e.value.miss == pytest.approx(0.05) and "the fill: 441.0 outside 200..420, 5% off" in str(e.value)
    with pytest.raises(Missed) as e:
        within(150, 200, 420, said="the fill")
    assert e.value.miss == pytest.approx(0.25)
    with pytest.raises(Missed) as e:
        within(None, high=1500, said="the bar")
    assert e.value.miss == float("inf") and isinstance(e.value, AssertionError)


def test_a_loaded_miss_is_noted_and_the_test_skips_after_its_other_assertions(load):
    load(9.0)
    ran = []
    with pytest.raises(SKIP, match=r"the fill: 600.0 outside 200..420, 43% off \(load 9.0 on 4 cores\)"):
        with readings():
            within(600, 200, 420, said="the fill")            # far off, but on an overloaded machine
            ran.append("the next assertion")
            assert 1 + 1 == 2
    assert ran == ["the next assertion"]


def test_a_failure_inside_the_block_fails_even_with_a_note(load):
    load(9.0)
    with pytest.raises(AssertionError, match="the pane moved"):
        with readings():
            within(600, 200, 420, said="the fill")
            assert False, "the pane moved"


def test_a_note_with_no_block_open_skips_at_once(load):
    load(9.0)
    with pytest.raises(SKIP, match="the Ask"):
        within(300, high=260, said="the Ask")


# ------------------------------------------------------------- the one retry, for a quiet machine's near miss


def runs(*readings_):
    """A check that reads each of `readings_` in turn against 0..260, and the count of its runs."""
    done = []

    def run():
        done.append(1)
        return within(readings_[len(done) - 1], high=260, said="the Ask")
    return run, done


def test_a_quiet_near_miss_runs_once_more_and_the_retry_decides(load):
    load(3.0)
    run, done = runs(272, 240)
    assert once_more(run) == 240 and len(done) == 2
    run, done = runs(272, 280)                       # the retry misses: it fails, and never a third run
    with pytest.raises(Missed, match="280.0"):
        once_more(run)
    assert len(done) == 2


def test_no_retry_for_a_quiet_miss_of_20_percent_or_more(load):
    load(3.0)
    run, done = runs(312, 100)                       # exactly 20% over 260
    with pytest.raises(Missed):
        once_more(run)
    assert len(done) == 1


def test_any_other_failure_is_never_retried(load):
    load(3.0)
    done = []

    def run():
        done.append(1)
        assert False, "the pane moved"
    with pytest.raises(AssertionError, match="the pane moved"):
        once_more(run)
    assert len(done) == 1


def test_the_first_run_s_notes_go_when_it_is_retried(load, monkeypatch):
    loads = iter([9.0, 3.0, 3.0, 3.0])                # noted loaded, then a quiet near miss, then a quiet pass
    monkeypatch.setattr(os, "getloadavg", lambda: (next(loads),) * 3)
    done = []

    def run():
        done.append(1)
        if len(done) == 1:
            within(600, high=260, said="the menu")
            within(272, high=260, said="the Ask")
        return within(100, high=260, said="the Ask")
    with readings() as notes:
        assert once_more(run) == 100
    assert notes == [] and len(done) == 2


# ------------------------------------------------------------- a move: steps drawn on time, late ones counted as frames


def moved(*values, at=None, key="line", prop="w"):
    """Frames of a tracked element whose `prop` reads each of `values` in turn, 16.7 ms apart unless `at` gives the
    times."""
    at = at or [i * 16.7 for i in range(len(values))]
    return [{"t": t, "tr": {key: {prop: v}}} for t, v in zip(at, values)]


def test_a_move_reads_its_share_over_the_steps_on_time_and_counts_late_ones_as_frames():
    m = load_retry.move(moved(0, 10, 20, 30, 240, 271, at=[0, 16.7, 33.4, 50.1, 133.5, 150.2]), "line", "w")
    assert (m["on_time"], m["late"]) == (4, 1) and m["most"] == pytest.approx(31 / 271)   # 210 px drawn late
    assert m["gap"] == pytest.approx(16.7)


def test_no_jump_passes_a_smooth_move_and_one_whose_jump_was_drawn_across_dropped_frames(load):
    load(3.0)
    assert "over 4 frames on time and 0 late" in load_retry.no_jump(moved(0, 3, 6, 9, 12), "line", reduced=False,
                                                                     prop="w")
    late = moved(0, 10, 20, 30, 240, 271, at=[0, 16.7, 33.4, 50.1, 133.5, 150.2])   # the Add body's 77% in one late step
    assert "4 frames on time and 1 late" in load_retry.no_jump(late, "line", reduced=False, prop="w")
    assert "no move" in load_retry.no_jump(moved(0, 1, 2), "line", reduced=False, prop="w")


def test_a_quiet_jump_fails_and_its_near_misses_retry(load):
    load(3.0)
    with pytest.raises(Missed) as e:                 # one frame short: near
        load_retry.no_jump(moved(0, 5, 10, 14), "line", reduced=False, prop="w")
    assert e.value.miss == 0 and "over 3 frames on time and 0 late" in str(e.value)
    with pytest.raises(Missed) as e:                 # 65% in one step, four frames: 8% past 60%, near
        load_retry.no_jump(moved(0, 2, 4, 7, 20), "line", reduced=False, prop="w")
    assert e.value.miss == pytest.approx(0.65 / 0.6 - 1)
    with pytest.raises(Missed) as e:                 # 80% in a step on time: a real jump
        load_retry.no_jump(moved(0, 1, 2, 3, 4, 20), "line", reduced=False, prop="w")
    assert e.value.miss == float("inf") and "its largest step 80%" in str(e.value)
    with pytest.raises(Missed) as e:                 # two frames: a real jump
        load_retry.no_jump(moved(0, 7, 14), "line", reduced=False, prop="w")
    assert e.value.miss == float("inf")
    with pytest.raises(Missed) as e:                 # 73% after a 33 ms gap, on time but a frame dropped: near
        load_retry.no_jump(moved(0, 5, 10, 47, 51, at=[0, 16.7, 33.4, 66.4, 83.1]), "line", reduced=False, prop="w")
    assert e.value.miss == 0 and "after a stall of 33 ms" in str(e.value)


def test_a_loaded_jump_is_no_reading_and_the_test_skips_at_its_end(load):
    load(13.6)
    ran = []
    with pytest.raises(SKIP, match=r"foot moved 20 px over 5 frames on time and 0 late, its largest step 80% of the "
                                   r"way \(load 13.6 on 4 cores\)"):
        with readings():
            load_retry.no_jump(moved(0, 1, 2, 3, 4, 20, key="foot", prop="top"), "foot", reduced=False)
            ran.append("the section, the flash, the focus")
    assert ran == ["the section, the flash, the focus"]


def test_under_reduced_motion_a_move_is_one_step(load):
    load(3.0)
    assert "largest step 100%" in load_retry.no_jump(moved(0, 20), "line", reduced=True, prop="w")


# ------------------------------------------------------------- a route's budget: CPU rounds, then held or noted


def spender(*cpu):
    """A call that spends each of `cpu` seconds in turn on the process's clock, which is faked."""
    clock, at = [0.0], iter(cpu)

    def call():
        clock[0] += next(at)
    return call, clock


def test_a_round_under_the_budget_is_the_only_one(load, monkeypatch):
    load(11.0)
    call, clock = spender(*[0.12] * 7)
    monkeypatch.setattr(route_budget.time, "process_time", lambda: clock[0])
    assert route_budget.cpu_rounds(call, 0.150) == pytest.approx([0.12])


def test_a_round_over_on_a_quiet_machine_is_the_last(load, monkeypatch):
    load(3.0)
    call, clock = spender(*[0.18] * 7)
    monkeypatch.setattr(route_budget.time, "process_time", lambda: clock[0])
    assert route_budget.cpu_rounds(call, 0.150) == pytest.approx([0.18])


def test_a_busy_machine_measures_again_until_a_round_is_under_or_five_have_run(load, monkeypatch):
    load(9.0)
    call, clock = spender(*([0.2] * 7 + [0.17] * 7 + [0.14] * 7))
    monkeypatch.setattr(route_budget.time, "process_time", lambda: clock[0])
    assert route_budget.cpu_rounds(call, 0.150) == pytest.approx([0.2, 0.17, 0.14])
    call, clock = spender(*[0.2] * 35)
    monkeypatch.setattr(route_budget.time, "process_time", lambda: clock[0])
    rounds = route_budget.cpu_rounds(call, 0.150)
    assert len(rounds) == route_budget.ROUNDS == 5 and min(rounds) == pytest.approx(0.2)
    assert route_budget.said([0.1204, 0.2]) == "120.4, 200.0 ms of CPU"


def test_a_budget_held_passes_a_quiet_miss_fails_and_a_loaded_miss_is_no_reading(load):
    load(3.0)
    route_budget.held([0.2, 0.14], 0.150, "GET /api/notifications")
    with pytest.raises(AssertionError, match="GET /api/notifications: 160.0 ms of CPU, every round over 150 ms"):
        route_budget.held([0.16], 0.150, "GET /api/notifications")
    load(9.0)
    with pytest.raises(SKIP, match=r"GET /api/tonight: 320.0, 310.0 ms of CPU, every round over 300 ms \(load 9.0"):
        route_budget.held([0.32, 0.31], 0.300, "GET /api/tonight")
    with pytest.raises(SKIP, match="days=14.*days=30"):      # in a block, both windows read before the skip
        with readings():
            route_budget.held([0.16], 0.150, "days=14")
            route_budget.held([0.17], 0.150, "days=30")
