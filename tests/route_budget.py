"""
How a route's budget is measured (docs/architecture.md §5, the routes the new console reads, each held to the plan's
budget, §12.5 of docs/console/plan/DESIGN.md; issue 660): by the route's own CPU time, never by wall time, and again only while the
server is busier than its cores.

A route test calls the in-process app through TestClient, so `time.process_time()` around the call is the request's
own CPU: the app's threads are the test process's. Another process's load stretches wall time without bound (the
runner's merge suites ran beside two builds and a review at load 5 to 11, and GET /api/notifications took 158 to 271 ms
of wall time where it needs far less CPU), so wall time is never read against a budget.

CPU time is not wholly immune: on the server's four shared vCPUs, four suites at once slow every instruction (shared
caches, memory bandwidth, the host), and GET /api/tonight read 301 to 329 ms of CPU under that load against about 220 ms
measured here with the server otherwise at work (issue 660's runs, and the runner's logs of pull request 600 and of the
console batch). Its threads were looked at: the request's own thread spends all of it, the garbage collector about 1 ms
a request, and busy loops on every core barely moved it; the suites' combined memory traffic does. So a round over the
budget, while the load average is above the core count, waits and measures again, up to ROUNDS rounds, and the best
round decides: the budget's number never moves. A quiet machine over the budget fails on its first round.

And when every round missed while the machine was busy, the reading is no reading (`held`, the architect's rule in
tests/ui/load_retry.py, fix round of pull request 661): it is noted, and the test skips with it once its other
assertions have run, rather than failing; a machine at or below its core count fails.
"""

import os
import time

from tests.ui import load_retry

ROUNDS = 5                 # rounds at most, the first included
SAMPLES = 7                # calls a round; a round reads its best
PAUSE = 2.0                # seconds between rounds, for the other suites' load to move on


def busy() -> bool:
    """The machine is busier than its cores: its one-minute load average is above its core count."""
    return load_retry.busy()


def cpu_rounds(call, budget: float, *, samples: int = SAMPLES, rounds: int = ROUNDS) -> list[float]:
    """Each round's best CPU time of `call()`, in seconds; a round after the first only when the one before missed
    `budget` and the machine is busy. The caller asserts `min(result) < budget`."""
    best: list[float] = []
    for n in range(rounds):
        if n:
            time.sleep(PAUSE)
        times = []
        for _ in range(samples):
            start = time.process_time()
            call()
            times.append(time.process_time() - start)
        best.append(min(times))
        if best[-1] < budget or not busy():
            break
    return best


def said(rounds: list[float]) -> str:
    """The rounds' bests, in ms, for a print or a failure."""
    return ", ".join(f"{b * 1000:.1f}" for b in rounds) + " ms of CPU"


def held(rounds: list[float], budget: float, what: str) -> None:
    """The best round under `budget`; else, on a busy machine, a note (`load_retry.note`: the test skips at the end of
    its `readings` block, or at once with none open), and on a machine no busier than its cores, a failure.
    Either gives the load."""
    if min(rounds) < budget:
        return
    said_ = f"{what}: {said(rounds)}, every round over {budget * 1000:.0f} ms"
    if busy():
        load_retry.note(said_)
    else:
        raise AssertionError(load_retry.loaded(said_))
