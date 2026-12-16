"""
The motion checks hold on a loaded machine (docs/architecture.md §6, Proof, the new interface: The frame, The motion
checks; issue 863).

`tests/ui/motion.py` records the page's own frames: its clock and its animations held and moved FRAME_MS at a time, so
a CPU the other test workers and builds keep busy makes a recording slower to take and never different. Here two cores
are kept busy by two processes that loop, and the two checks that failed in the runner's suite of Dec 2 run beside
them: motion check 13, One page, switch (1024 px, light, reduced motion), and motion check 6, the fill bar (1440 px,
light). Then the fill bar's opening is recorded again under that load and read frame by frame: every frame FRAME_MS of
the page's time after the one before, and its rise over exactly the frames its declared duration gives (220 ms: 14).
Marked slow: they need the build and a browser.
"""

import math
import subprocess
import sys

import pytest

import tests.ui.test_compare_tab_471 as compare
import tests.ui.test_fill_bar_472 as fill_bar
from tests.ui import motion
from tests.ui.harness import browsers, harness  # noqa: F401 (fixtures)

pytestmark = pytest.mark.slow

BUSY = 2                      # the processes that keep a core each busy, as the issue's load: a loop on two cores


@pytest.fixture
def loaded():
    """Two cores kept busy for the test, each by a process that loops; stopped after it."""
    loops = [subprocess.Popen([sys.executable, "-c", "while True: pass"]) for _ in range(BUSY)]
    try:
        yield loops
    finally:
        for loop in loops:
            loop.kill()
        for loop in loops:
            loop.wait()


def test_the_one_page_switch_holds_beside_a_load(harness, loaded):
    assert all(loop.poll() is None for loop in loaded)
    compare.test_motion_check_13_one_page_switch(harness, 1024, "light", True)
    assert all(loop.poll() is None for loop in loaded), "the load stopped before the check ended"


def test_the_fill_bar_holds_beside_a_load(harness, loaded):
    fill_bar.test_motion_check_6_the_fill_bar(harness, 1440, "light", False)
    assert all(loop.poll() is None for loop in loaded), "the load stopped before the check ended"


def test_a_recording_beside_a_load_is_the_page_s_own_frames(harness, loaded):
    h = fill_bar.make(harness, 1440, "light", reduced=False)
    fill_bar.extension(h, delay=700)
    page = fill_bar.opened(h, "fill-greenhouse")
    frames = motion.record(page, lambda: page.click(fill_bar.HEAD), 600, {"bar": fill_bar.BAR})
    steps = {round(b["t"] - a["t"], 3) for a, b in zip(frames, frames[1:])}
    assert steps == {motion.FRAME_MS}, f"frames apart by {sorted(steps)} ms of the page's time, not {motion.FRAME_MS}"
    assert len(frames) == math.ceil(600 / motion.FRAME_MS) + 1   # the frame before, then every frame of 600 ms
    declared = page.eval_on_selector(fill_bar.BAR, "e => parseFloat(getComputedStyle(e).transitionDuration) * 1000")
    heights = [f["tr"]["bar"]["h"] for f in frames]
    rising = len([1 for a, b in zip(heights, heights[1:]) if b - a > 0.01])
    assert declared > 0 and rising == math.ceil(declared / motion.FRAME_MS), \
        f"the {declared:.0f} ms rise was read over {rising} frames: {[round(x, 1) for x in heights]}"
    motion.no_jump(frames, "bar", reduced=False, prop="h")
    assert all(loop.poll() is None for loop in loaded), "the load stopped before the recording ended"
    h.close()
