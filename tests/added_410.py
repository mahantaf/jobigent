"""
The fields issue 410 added to the API's replies, for the tests that hold the classic console's sample data to the
API's shapes: the sample is frozen with the console (docs/architecture.md §6), which ignores these fields, so those
tests compare it with a reply these are taken out of. Implements docs/architecture.md §5 (What to do on every stop and
alarm; GET /api/estimates' range; the flags beside the verdict) and §6 for the tests.
"""

NEXT_410 = "next"                                     # every alarm's and every job's (GET /api/alarms, GET /api/jobs)
RANGE_410 = frozenset({"low", "high", "n"})           # each kind of GET /api/estimates
PRICES_2077 = frozenset({"minutes", "half"})          # and its two prices, taken out with them (issue 2077)
JOB_2077 = "at_once"                                  # every job's (issue 2077)
FLAGS_410 = "triage_flags"                            # each application of GET /api/applications, beside its verdict


def unadded(path: str, value):
    """A reply of `path` with issue 410's fields taken out: `next` at every depth, the estimates' range, and the
    applications' flags (a posting row's own `triage_flags` stays)."""
    def strip(v):
        if isinstance(v, dict):
            return {k: strip(x) for k, x in v.items() if k != NEXT_410}
        if isinstance(v, list):
            return [strip(x) for x in v]
        return v
    value = strip(value)
    if path == "/api/estimates":
        return {kind: {k: x for k, x in e.items() if k not in RANGE_410 | PRICES_2077} for kind, e in value.items()}
    if path.startswith("/api/jobs"):
        cut = lambda job: {k: x for k, x in job.items() if k != JOB_2077}
        return [cut(job) for job in value] if isinstance(value, list) else cut(value)
    if path == "/api/applications":
        return [{k: x for k, x in row.items() if k != FLAGS_410} for row in value]
    return value
