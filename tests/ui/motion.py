"""
The motion checks every page issue's browser tests use (docs/architecture.md §6, Proof, the new interface: The frame,
The motion checks; issue 461), ported from the plan's frame recorder, `docs/console/plan/checks/motion.py` (its §7.4),
with no frame strips and no Pillow.

`record(page, action, ms, track)` reads every frame of the page's own time from `action` to `ms` after it: the page
view's opacity and offset (`#view`), the heading on screen (`#view h1`), the scroll position, and the box and opacity
of each tracked element. The four assertions, each failing with what it measured:

- **No ghosting** (`no_ghost`): the heading changes only on a frame where the view's opacity is at most 0.08, and
  nothing travels more than 12 px (12.5 with a half pixel's rounding); under reduced motion nothing travels at all.
- **No jump** (`no_jump`): when something moves out of the way, no single frame carries more than 60% of the move,
  and the move takes at least 4 frames; under reduced motion a move is one step by design, so it only has to happen.
- **No lost focus** (`focused` and `no_lost_focus`): after every action focus is on a named element, never the
  document's body.
- **No lost scroll** (`no_lost_scroll`): Back returns to within 2 px of where the page was left.

    frames = record(page, lambda: page.click(".rail a[data-to='postings']"), 520)
    no_ghost(frames, "Postings", reduced=False)
    no_lost_focus(page, "H1")

The frames are the page's own, not the machine's (issue 863): `record` holds the page's time while it records. The
page's JavaScript clock (Playwright's, `page.clock`: its timers, `requestAnimationFrame` and `performance.now`) is
paused, and so is its animation timeline (Chromium's `Animation.setPlaybackRate`, 0): each frame then moves the clock
and every animation on the page (`document.getAnimations()`: its CSS transitions and animations and every
`element.animate`) forward by exactly FRAME_MS, the animation's own declared timing deciding where it is, and reads the
page. A loaded CPU makes a recording slower to take, never different: no frame is dropped, so a 220 ms move is always
read over 14 frames. The recording keeps at least the wall clock's pace, so what the page waits on outside it, a reply
from the harness, has come by the frame it would have come at, and after a frame that finished a CSS transition or
animation it waits for that animation's end event, which the browser sends in real time, before the page's clock moves
on. Once the recording ends the clock, the timeline and every animation it held run on in real time. An action that
waits inside a recording waits in the page's time, frames recorded, through `wait` (a span) and `until` (a selector
shown or gone).
"""

import math
import time

GHOST_OPACITY = 0.08          # the heading may change only at or under this opacity
MOST_TRAVEL = 12.5            # px: nothing travels further (12 px and a half pixel's rounding)
JUMP_SHARE = 0.6              # no single frame carries more of a move than this
JUMP_FRAMES = 4               # a move takes at least this many frames
SCROLL_SLACK = 2              # px: Back's scroll is within this of where the page was left
FRAME_MS = 16                 # one frame of the page's own time: 60 Hz, as Playwright's clock runs its frames
ENDING_WAIT = 5.0             # s: the longest a frame waits, in real time, for the end events of what it finished

RECORDER = """
(() => {
  if (window.__rec) return;
  window.__rec = { frames: [], on: false, track: {}, held: new Set(), ending: [] };
  // a CSS transition or animation a frame finished, until its end event has reached the page
  const ended = (e) => {
    const name = e.type.startsWith('transition') ? e.propertyName : e.animationName;
    const i = __rec.ending.findIndex(([el, n]) => el === e.target && n === name);
    if (i >= 0) __rec.ending.splice(i, 1);
  };
  for (const type of ['transitionend', 'transitioncancel', 'animationend', 'animationcancel'])
    document.addEventListener(type, ended, true);
  const read = () => {
    const v = document.getElementById('view');
    const cs = v ? getComputedStyle(v) : null;
    const m = new DOMMatrixReadOnly(!cs || cs.transform === 'none' ? undefined : cs.transform);
    const tr = {};
    for (const k in __rec.track) {
      const el = document.querySelector(__rec.track[k]);
      if (el) { const r = el.getBoundingClientRect(); tr[k] = { top: r.top, left: r.left, h: r.height, w: r.width, op: +getComputedStyle(el).opacity }; }
      else tr[k] = null;
    }
    const h = v ? v.querySelector('h1') : null;
    __rec.frames.push({ t: performance.now(), op: cs ? +cs.opacity : 1, tx: m.m41, ty: m.m42, h1: h ? h.textContent : '',
                        sy: scrollY, tr });
  };
  // every animation on the page not held yet, held where its timing has it: the timeline is still, so a new one is at
  // its start
  const hold = () => {
    for (const a of document.getAnimations()) {
      if (__rec.held.has(a) || a.playState === 'idle' || a.playState === 'finished') continue;
      a.pause();
      __rec.held.add(a);
    }
  };
  // every held animation one step on, by its own timing; one at its end is finished, so its events and promise follow
  const step = (ms) => {
    for (const a of [...__rec.held]) {
      if (a.playState === 'idle' || a.currentTime === null) { __rec.held.delete(a); continue; }
      const end = a.effect ? a.effect.getComputedTiming().endTime : 0;
      const next = a.currentTime + ms * (a.playbackRate || 1);
      if (Number.isFinite(end) && next >= end) {
        __rec.held.delete(a);
        const el = a.effect && a.effect.target;
        const name = a.transitionProperty || a.animationName;
        if (el && name && el.isConnected) __rec.ending.push([el, name]);
        a.finish();
      }
      else a.currentTime = next;
    }
  };
  window.__start = (track) => { __rec.frames = []; __rec.track = track || {}; __rec.on = true; __rec.held.clear();
                                __rec.ending = []; hold(); read(); };
  window.__ending = () => { __rec.ending = __rec.ending.filter(([el]) => el.isConnected); return __rec.ending.length; };
  window.__frame = (ms) => { if (!__rec.on) return 0; step(ms); hold(); read(); return __rec.frames.length; };
  window.__stop = () => {
    __rec.on = false;
    for (const a of __rec.held) { try { a.play(); } catch (e) {} }
    __rec.held.clear();
    return __rec.frames;
  };
  window.__focus = () => {
    const a = document.activeElement;
    if (!a || a === document.body || a === document.documentElement) return 'BODY';
    return a.tagName + (a.id ? '#' + a.id : '') + ':' + (a.getAttribute('aria-label') || a.textContent || '').trim().slice(0, 40);
  };
})();
"""


def install(page) -> None:
    """The recorder, in the page now and in every page it loads after."""
    page.add_init_script(RECORDER)
    page.evaluate(RECORDER)


def _timeline(page):
    """The page's animation timeline, through the DevTools protocol: held at 0 while a recording runs."""
    session = getattr(page, "_motion_cdp", None)
    if session is None:
        session = page.context.new_cdp_session(page)
        session.send("Animation.enable")
        page._motion_cdp = session
    return session


def _hold(page) -> None:
    """The page's time held: its timeline still, and its clock installed, if no one had, and paused."""
    _timeline(page).send("Animation.setPlaybackRate", {"playbackRate": 0})
    if not getattr(page, "_motion_clock", False):
        try:
            page.clock.install()
        except Exception as e:                       # the test, or the harness's `clock=True`, installed it already
            if "install" not in str(e).lower():
                raise
        page._motion_clock = True
    for ahead in (20, 200, 2000):                    # ms ahead of the page's clock, which flows until it is paused
        try:
            page.clock.pause_at((page.evaluate("Date.now()") + ahead) / 1000)
            return
        except Exception as e:
            if "past" not in str(e):
                raise
    raise AssertionError("the page's clock couldn't be paused")


def _release(page) -> None:
    """The page's time running in real time again."""
    page.clock.resume()
    _timeline(page).send("Animation.setPlaybackRate", {"playbackRate": 1})


def _frames(page, ms: float, until: str | None = None) -> bool:
    """The held page moved on frame by frame, for `ms` of its own time or until the expression `until` holds, each
    frame read, and no faster than the wall clock. Whether `until` held (True without one)."""
    began = time.monotonic()
    for n in range(1, math.ceil(ms / FRAME_MS) + 1):
        if until is not None and page.evaluate(until):
            return True
        ahead = n * FRAME_MS / 1000 - (time.monotonic() - began)
        if ahead > 0:
            page.wait_for_timeout(ahead * 1000)      # the wall clock's pace at least: what the page waits on has come
        page.clock.run_for(FRAME_MS)
        page.evaluate("ms => __frame(ms)", FRAME_MS)
        _ended(page)
    return until is None or bool(page.evaluate(until))


def _ended(page) -> None:
    """Every CSS transition and animation the last frame finished has had its end event, which the browser sends on
    its own frames, in real time, before the page's clock moves on: else a loaded machine could let a timer the page
    set as a fallback fire first, and the late event end what follows (PageView's entering, ended at once)."""
    deadline = time.monotonic() + ENDING_WAIT
    while page.evaluate("__ending()") and time.monotonic() < deadline:
        page.wait_for_timeout(4)


def record(page, action, ms: int, track: dict[str, str] | None = None) -> list[dict]:
    """Every frame of the page's own time from just before `action` to `ms` after it, FRAME_MS apart, whatever the
    machine's load: the page's clock and animations are moved a frame at a time, no faster than the wall clock. While
    `action` runs the page's time stands, except through `wait` and `until`, which record their frames too."""
    page.evaluate(RECORDER)
    _hold(page)
    _recording.add(id(page))
    try:
        page.evaluate("t => __start(t)", track or {})
        action()
        _frames(page, ms)
        return page.evaluate("__stop()")
    finally:
        _recording.discard(id(page))
        page.evaluate("() => window.__stop && __stop()")
        _release(page)


_recording: set[int] = set()                         # the pages a recording holds


def wait(page, ms: int) -> None:
    """`ms` of the page's time: inside a recording's action, frames recorded; outside one, the wall clock's."""
    if id(page) in _recording:
        _frames(page, ms)
    else:
        page.wait_for_timeout(ms)


def until(page, selector: str, *, state: str = "attached", ms: int = 5_000) -> None:
    """Inside a recording's action, frames recorded until `selector` is attached (or, `state="detached"`, gone), at
    most `ms` of the page's time; outside one, Playwright's wait for it."""
    if id(page) not in _recording:
        page.wait_for_selector(selector, state=state, timeout=ms)
        return
    found = f"document.querySelector({selector!r}) {'!==' if state == 'attached' else '==='} null"
    assert _frames(page, ms, found), f"{selector} wasn't {state} after {ms} ms of the page's time"


def focused(page) -> str:
    """Where focus is: its tag, its id, and its name or text; BODY when it is on the document."""
    page.evaluate(RECORDER)
    return page.evaluate("__focus()")


def no_ghost(frames: list[dict], new: str, *, reduced: bool, check=None) -> str:
    """The old page and the new are never on screen together, nothing travels more than 12 px (nothing at all under
    reduced motion), and the new page lands whole: opaque, in place. `check(ok, said)` states the readings the frames'
    timing decides (`load_retry.holds`); by default each is an assertion."""
    if check is None:
        def check(ok, said):
            assert ok, said
            return True
    if not check(frames, "no frame was recorded"):
        return "no frame was recorded"
    swap = next((i for i, f in enumerate(frames) if f["h1"] == new), None)
    if not check(swap is not None, f"the new page, {new!r}, never showed: headings seen {sorted({f['h1'] for f in frames})}"):
        return f"{new!r} never showed"
    lowest = min(f["op"] for f in frames[max(0, swap - 2):swap + 1])
    check(lowest <= GHOST_OPACITY, f"the heading changed at opacity {lowest:.2f}, over {GHOST_OPACITY}: a ghost")
    travel = max(max(abs(f["tx"]), abs(f["ty"])) for f in frames)
    assert travel <= MOST_TRAVEL, f"the page travelled {travel:.1f} px, over 12"
    if reduced:
        assert travel == 0, f"under reduced motion the page travelled {travel:.1f} px"
    else:
        check(travel > 0, "the new page didn't rise")
    last = frames[-1]
    check(last["op"] > 0.99 and abs(last["tx"]) < 0.1 and abs(last["ty"]) < 0.1,
          f"the page ended at opacity {last['op']:.2f}, offset ({last['tx']:.1f}, {last['ty']:.1f})")
    seen_old = sum(1 for f in frames[:swap] if f["h1"] != new)
    return f"opacity at the swap {lowest:.2f}; most travel {travel:.1f} px; old page on {seen_old} frames, new on {len(frames) - swap}"


def share(frames: list[dict], key: str, prop: str = "top") -> tuple[float, float, int]:
    """The largest single-frame move of a tracked element as a share of its whole move, the whole move (its excursion,
    so a move out and back still counts), and how many frames it moved on."""
    values = [f["tr"][key][prop] for f in frames if f["tr"].get(key)]
    if len(values) < 2:
        return 0.0, 0.0, len(values)
    total = max(values) - min(values)
    steps = [abs(b - a) for a, b in zip(values, values[1:])]
    moving = len([s for s in steps if s > 0.5])
    return (max(steps) / total if total > 2 else 0.0), total, moving


def no_jump(frames: list[dict], key: str, *, reduced: bool, prop: str = "top") -> str:
    """A tracked element that moves never carries more than 60% of its move in one frame, over 4 frames at least;
    under reduced motion a move is one step by design."""
    most, total, moving = share(frames, key, prop)
    if total <= 2:
        return f"{key} moved {total:.1f} px: no move"
    if not reduced:
        assert most <= JUMP_SHARE and moving >= JUMP_FRAMES, \
            f"{key} moved {total:.0f} px over {moving} frames, its largest step {most * 100:.0f}% of the way"
    return f"{key} moved {total:.0f} px over {moving} frames, its largest step {most * 100:.0f}%"


def still(frames: list[dict], key: str) -> str:
    """A tracked element never changes place or size on any frame."""
    boxes = {(f["tr"][key]["top"], f["tr"][key]["left"], f["tr"][key]["h"], f["tr"][key]["w"])
             for f in frames if f["tr"].get(key)}
    assert boxes, f"{key} was never on screen"
    assert len(boxes) == 1, f"{key} changed place: {sorted(boxes)[:4]}"
    return f"{key} stayed in one place over {len(frames)} frames"


def no_lost_focus(page, expect: str | None = None) -> str:
    """Focus is on a named element, never the document; and on one whose description starts with `expect`."""
    where = focused(page)
    assert where != "BODY", "focus was lost to the document"
    if expect is not None:
        assert where.startswith(expect), f"focus is on {where}, not {expect}"
    return where


def no_lost_scroll(before: float, after: float) -> str:
    assert abs(after - before) <= SCROLL_SLACK, f"left at {before:.0f}, returned to {after:.0f}"
    return f"left at {before:.0f}, returned to {after:.0f}"
