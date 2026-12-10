"""
python -m jobagent.worker: the loop that drains the job table.
Implements the design document, §2.1.

One process a lane. `--lane fetch` claims only the kinds that fetch over HTTP
and makes no model call; `--lane triage` claims the triages and the evidence
checks; the main lane claims every other kind, and in this release there is
none yet. With no --lane it claims every kind, which is how the command line's
`run` drains a small table in one process.

A REDUCED MODULE. run and main are the working system's, without the lock file
and heartbeat that keep two workers out of one lane, the pause after repeated
connection errors, the triage lane's slots, the night's run and its batches.
"""

import sys
import time
from pathlib import Path
from typing import Callable

from jobagent import db, jobs, llm

IDLE_SLEEP = 2                                       # seconds between looks at an empty table (§2.1)


def run(conn, *, idle_sleep: float = IDLE_SLEEP, stop: Callable[[], bool] = lambda: False,
        lane: str | None = None, by: str | None = None, until_empty: bool = False) -> int:
    """Run jobs until stop() is true, sleeping when none can be claimed (§2.1). With `lane`, only that lane's
    kinds (§2.1, Lanes). `by` is the worker's name, written on each job it claims. `until_empty` returns when
    nothing can be claimed now, as the command line's `run` wants: a job waiting out a retry is left waiting.
    Returns how many jobs it ran."""
    ran = 0
    while not stop():
        if jobs.run_next(conn, lane=lane, by=by) is None:
            if until_empty:
                break
            time.sleep(idle_sleep)
            continue
        ran += 1
    return ran


def start_errors(lane: str | None = None) -> list[str]:
    """What stops the worker before it runs: the policy's errors and, in a lane that calls a model, a missing key
    when no recordings are set, every one of them (§2.1). The fetch lane makes no model call, so it needs no key."""
    try:
        errors = llm.knob_errors(llm.policy())
    except (FileNotFoundError, ValueError) as e:
        return [str(e)]
    if lane != jobs.FETCH:
        try:
            llm.check_key()
        except RuntimeError as e:
            errors.append(str(e))
    return errors


def main(path: str | Path | None = None, lane: str | None = None, *, until_empty: bool = False) -> int:
    jobs.lane_kinds(lane, ())                        # an unknown lane is refused before anything else
    if errors := start_errors(lane):                 # before anything is opened: a refusal touches no file (§2.1)
        raise SystemExit(f"worker not started: {'; '.join(errors)}")
    jobs.LANE = lane                                 # llm.call refuses inside the fetch lane (§2.1, Lanes)
    conn = db.connect(path, patient=True)            # waits out a locked database, never exits on one (§1)
    try:
        db.migrate(conn)                             # any worker may migrate first: migrate is safe for several at once (§1)
        jobs.recover(conn, lane)                     # its own lane's only
        return run(conn, lane=lane, by=lane or jobs.MAIN, until_empty=until_empty)
    finally:
        conn.close()


def lane_arg(argv: list[str]) -> str | None:
    """--lane NAME from the command line; no flag is every lane."""
    if not argv:
        return None
    if len(argv) != 2 or argv[0] != "--lane":
        raise SystemExit("usage: python -m jobagent.worker [--lane main|fetch|triage]")
    return argv[1]


if __name__ == "__main__":
    main(lane=lane_arg(sys.argv[1:]))
