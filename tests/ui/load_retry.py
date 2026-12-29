"""
Wall-clock checks on a shared server (docs/architecture.md §6, Proof, the new interface: The frame, The motion checks;
§5, the routes' budgets; issue 660).

One rule (the architect, fix round of pull request 661, Nov 25): **a wall-clock check taken while the server is
overloaded is no reading.** The runner's merge suites run beside two builds and a review on the server's four cores, at
load 8 to 14, where frame times and a request's time measure the machine, not the page or the route: the kit's line
filled in 424 ms against 420, the Add body's largest step was 61% and then 65% against 60%, Tonight's row moved over 0
frames drawn on time, each passing alone.

- A check states its reading through `within` (a window), `no_jump` (a move) or `route_budget.held` (a route's
  budget). When it misses while the one-minute load average is above the core count (`busy`, read at the moment of
  the reading), it doesn't fail: it records the reading and the load with `note`, and the test skips at its end,
  giving them, after every other assertion has run (`readings`). On a machine at or below its core count it fails.
- The one retry (`once_more`) stays, for near misses on such a machine: a reading under 20% of the bound it missed, a
  move one frame short of 4, or a largest step drawn after a stall. The retry runs from a fresh page and decides.
- `no_jump` reads a move as Tonight's motion check 5 always did: the share of its largest step over the steps drawn
  within DROPPED_MS of the frame before, the steps drawn later counted only as frames, since a step across frames the
  machine dropped says nothing about the move (the plan's §7.4). Motion's thresholds, 60% and 4 frames, and every
  window and budget, are unchanged.
- Every other wall-clock check under `tests/` is stated the same way (issue 695): an elapsed time through `within`; a
  condition read off the clock, a wait that ran out of its deadline or a fade not over when the recording ended, through
  `holds`; page to page through `no_ghost`, motion's check 1 with its frame readings stated; a test whose body is all
  one `readings` block is marked `read`. A deadline's wait that runs
  out leaves nothing for the assertions after it, so outside a `readings` block its note skips at once.
- A Playwright `TimeoutError` on a navigation or a page load (`goto`, `reload`, Back and Forward, a load state, a URL, a
  new page or popup), raised while the one-minute load average is above the core count, is noted and the test skips,
  giving the call, the load and any reading its `readings` block held; what the test asserted before it had passed
  (`pytest_runtest_makereport`, which `tests/conftest.py` loads). On a machine at or below its core count it fails.
"""

import contextlib
import functools
import os
import sys
import time
import traceback

import pytest

from tests.ui import motion

SLACK = 0.20                  # a miss under this share of the bound it missed is near, and retried once
PAUSE = 2.0                   # seconds before the retry
STALL = 25                    # ms between two drawn frames: a frame dropped at 60 Hz, at least
DROPPED_MS = 40               # a step drawn longer than this after the frame before spans frames the machine dropped

NAVIGATING = frozenset({"goto", "reload", "go_back", "go_forward", "wait_for_load_state", "wait_for_url",
                        "expect_navigation", "expect_page", "expect_popup"})   # Playwright's calls that wait on a page load
LOADING = ("navigating to", "waiting for navigation", 'waiting until "', 'waiting for event "page"',
           'waiting for event "popup"')                                       # and what their timeouts say

_open: list[list[str]] = []   # the notes of each `readings` block open, innermost last
_cut: list[str] = []          # the notes of a `readings` block an exception ended, for the report's note


class Missed(AssertionError):
    """A reading outside its window, and by what share of the bound it missed (`inf` when there was no reading)."""

    def __init__(self, said: str, miss: float):
        super().__init__(said)
        self.miss = miss


def busy() -> bool:
    """The machine is busier than its cores: its one-minute load average is above its core count."""
    return os.getloadavg()[0] > (os.cpu_count() or 1)


def loaded(said: str) -> str:
    """`said` with the load it was read at and the count `busy` compares it with."""
    return f"{said} (load {os.getloadavg()[0]:.1f} on {os.cpu_count()} cores)"


@contextlib.contextmanager
def readings():
    """A test's block whose overloaded readings are noted, not failed: once it ends with every assertion passed, a
    note makes the test skip, giving every reading and its load. A failure inside it fails as usual."""
    notes: list[str] = []
    _open.append(notes)
    try:
        yield notes
    except BaseException:
        _cut.extend(notes)
        raise
    finally:
        _open.pop()
    if notes:
        pytest.skip("no reading on an overloaded machine: " + "; ".join(notes))


def read(test):
    """A test whose whole body is one `readings` block: its overloaded readings skip it once every assertion has run."""
    @functools.wraps(test)
    def reading(*args, **kwargs):
        with readings():
            return test(*args, **kwargs)
    return reading


def note(said: str) -> None:
    """A reading that missed on an overloaded machine: kept for the end of the `readings` block, or, with none open,
    skipped at once (the caller's last assertion)."""
    said = loaded(said)
    if _open:
        _open[-1].append(said)
    else:
        pytest.skip(f"no reading on an overloaded machine: {said}")


def missed(said: str, miss: float) -> None:
    """A check's miss: noted when the machine is busy, else a `Missed`. Either gives the load, so a failure's log shows
    how near `busy` the machine was."""
    if busy():
        note(said)
    else:
        raise Missed(loaded(said), miss)


def within(reading: float | None, low: float | None = None, high: float | None = None, *, said: str) -> float | None:
    """`reading` inside [low, high] (either end may be open); a miss is `missed`, naming `said`, the reading and the
    window."""
    if reading is None:
        missed(f"{said}: no reading", float("inf"))
        return reading
    if low is not None and reading < low:
        miss = (low - reading) / abs(low) if low else float("inf")
    elif high is not None and reading > high:
        miss = (reading - high) / abs(high) if high else float("inf")
    else:
        return reading
    window = f"{'' if low is None else low}..{'' if high is None else high}"
    missed(f"{said}: {reading:.1f} outside {window}, {miss:.0%} off", miss)
    return reading


def holds(ok, said: str) -> bool:
    """A reading that holds or doesn't, read off the wall clock: a wait that reached its deadline, a fade over by the
    recording's end. Not holding is `missed`, by `inf` (never retried), naming `said`."""
    if not ok:
        missed(said, float("inf"))
    return bool(ok)


def no_ghost(frames: list[dict], new: str, *, reduced: bool) -> str:
    """Motion's check 1 (`motion.no_ghost`) with its frame readings stated through `holds`: a frame recorded, the new
    heading shown, the opacity at the swap, the rise and the landing. How far the page travels is no clock's reading
    and stays an assertion."""
    return motion.no_ghost(frames, new, reduced=reduced, check=holds)


def page_load_timeout(error: BaseException) -> str | None:
    """What a Playwright `TimeoutError` waited on when it was a navigation or a page load (the call, else its first
    line), else None."""
    if type(error).__name__ != "TimeoutError" or not type(error).__module__.startswith("playwright"):
        return None
    said = str(error)
    calls = [f.f_code.co_name for f, _ in traceback.walk_tb(error.__traceback__)
             if f.f_code.co_name in NAVIGATING and "playwright" in f.f_code.co_filename]
    if calls:
        return f"{calls[-1]}: {said.splitlines()[0] if said else 'timed out'}"
    if any(words in said for words in LOADING):
        return said.splitlines()[0]
    return None


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    """A navigation or page load that timed out on an overloaded machine is no reading: the test's report becomes a
    skip giving the call, the load and the readings its `readings` block held. Anything else, or a quiet machine, as
    reported."""
    report = yield
    cut, _cut[:] = list(_cut), []
    if call.when not in ("setup", "call") or call.excinfo is None or not report.failed:
        return report
    waited = page_load_timeout(call.excinfo.value)
    if waited is None or not busy():
        return report
    said = loaded(waited)
    report.outcome = "skipped"
    report.longrepr = (str(item.path), (item.location[1] or 0) + 1,
                       "Skipped: no page load on an overloaded machine: " + "; ".join([said, *cut]))
    return report


def once_more(run):
    """`run()`, and once more, from what `run` builds afresh, when it raised a near `Missed` (under SLACK); the second
    run decides. A `Missed` is raised only on a machine no busier than its cores."""
    kept = len(_open[-1]) if _open else 0
    try:
        return run()
    except Missed as first:
        if first.miss >= SLACK:
            raise
        print(f"a near miss, so once more: {first}", file=sys.stderr)
    if _open:
        del _open[-1][kept:]                         # the first run's notes go with it: the second run decides
    time.sleep(PAUSE)
    return run()


def move(frames: list[dict], key: str, prop: str = "top") -> dict:
    """A tracked element's move: `total` (its excursion, px), `most` (its largest step drawn on time, as a share of
    `total`), `on_time` and `late` (the steps over 0.5 px drawn within DROPPED_MS of the frame before, and after it),
    and `gap` (the ms before the largest step drawn on time)."""
    shown = [(f["t"], f["tr"][key][prop]) for f in frames if f["tr"].get(key)]
    values = [v for _, v in shown]
    total = max(values) - min(values) if values else 0.0
    steps = [(tb - ta, abs(b - a)) for (ta, a), (tb, b) in zip(shown, shown[1:])]
    timed = [(g, x) for g, x in steps if g <= DROPPED_MS]
    gap, largest = max(timed, key=lambda gx: gx[1]) if timed else (0.0, 0.0)
    return {"total": total, "most": largest / total if total else 0.0, "gap": gap,
            "on_time": len([1 for _, x in timed if x > 0.5]),
            "late": len([1 for g, x in steps if g > DROPPED_MS and x > 0.5])}


def no_jump(frames: list[dict], key: str, *, reduced: bool, prop: str = "top") -> str:
    """Motion's no-jump rule over the steps drawn on time: no step carries more than 60% of the move, which takes 4
    frames at least, the late ones counted. A miss is `missed`: near (retried once) when the move is at most one frame
    short of 4 and its largest step is under 20% past 60% or was drawn after a stall. Under reduced motion a move is one
    step by design."""
    m = move(frames, key, prop)
    if m["total"] <= 2:
        return f"{key} moved {m['total']:.1f} px: no move"
    frames_drawn = m["on_time"] + m["late"]
    said = (f"{key} moved {m['total']:.0f} px over {m['on_time']} frames on time and {m['late']} late, its largest "
            f"step {m['most'] * 100:.0f}% of the way")
    if reduced or (m["most"] <= motion.JUMP_SHARE and frames_drawn >= motion.JUMP_FRAMES):
        return said
    if busy():
        note(said)
        return said
    raise jump_missed(said, m["most"], frames_drawn, m["gap"])


def jump_missed(said: str, most: float, moving: int, gap: float) -> Missed:
    """A failed no-jump check as a `Missed`: its largest step `most` (a share of the move) over `moving` frames, drawn
    `gap` ms after the frame before it. Near when the move is at most one frame short of 4 and its largest step is under
    20% past 60% or was drawn after a stall (STALL ms or more); anything else misses by `inf`. It gives the load, as
    `missed` does."""
    share_off = max(0.0, (most - motion.JUMP_SHARE) / motion.JUMP_SHARE)
    if moving < motion.JUMP_FRAMES - 1:
        return Missed(loaded(said), float("inf"))
    if share_off < SLACK:
        return Missed(loaded(said), share_off)
    if gap >= STALL:
        return Missed(loaded(f"{said}, drawn after a stall of {gap:.0f} ms"), 0.0)
    return Missed(loaded(said), float("inf"))
