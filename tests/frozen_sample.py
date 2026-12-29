"""
The keys later issues added to the API's replies, taken out of a reply so the classic console's frozen sample still
compares (docs/architecture.md §5, Response shapes; §6: the classic console is frozen, its sample data with it, and it
ignores these keys). One function an issue, each named after it; a new key of a reply joins the function of its issue here.
"""

import re

NEXT_410 = "next"                                     # every alarm's and every job's (GET /api/alarms, GET /api/jobs)
RANGE_410 = frozenset({"low", "high", "n"})           # each kind of GET /api/estimates
PRICES_2077 = frozenset({"minutes", "half"})          # and its two prices, taken out with them (issue 2077)
JOB_2077 = "at_once"                                  # every job's (issue 2077)
FLAGS_410 = "triage_flags"                            # each application of GET /api/applications, beside its verdict
ADDED_699 = frozenset({"note_count", "posting_notes", "written_on"})                       # a posting's notes
ADDED_1092 = frozenset({"page_application_id", "review_score", "review_verdict"})          # a Postings row's page
ADDED_1278 = frozenset({"open_checked_at", "open_result", "closed_at", "open_unknowns"})   # the open check's columns
ADDED_1376 = frozenset({"published"})                                                      # the board's own date
ADDED_1377 = frozenset({"deadline", "deadline_source", "deadline_read"})                   # the deadline read


def _without(row, keys):
    return {k: v for k, v in row.items() if k not in keys} if isinstance(row, dict) else row


def _postings_without(path: str, value, keys):
    """The reply with `keys` taken off every posting it carries: a list's rows, a job's posting, and one posting."""
    if isinstance(value, list):
        return [{**_without(r, keys), **({"posting": _without(r["posting"], keys)} if isinstance(r.get("posting"), dict) else {})}
                if isinstance(r, dict) else r for r in value]
    if isinstance(value, dict) and isinstance(value.get("rows"), list):
        return {**value, "rows": [_without(r, keys) for r in value["rows"]]}
    if isinstance(value, dict) and path.split("?")[0].startswith("/api/postings/"):
        return _without(value, keys)
    return value


def unadded_410(path: str, value):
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


def unadded_699(value, *, detail: bool = False):
    """A reply with this issue's keys taken out at every depth, so the classic console's frozen sample still compares;
    `detail`, a GET /api/postings/:id reply, takes out its `notes` too (an application's `notes` stay)."""
    def strip(v, top=False):
        if isinstance(v, dict):
            return {k: strip(x) for k, x in v.items() if k not in ADDED_699 and not (top and detail and k == "notes")}
        if isinstance(v, list):
            return [strip(x) for x in v]
        return v
    return strip(value, top=True)


def unadded_835(value):
    """The reply with `note_first`, a posting row's, taken out at every depth and `counts.has_note` off a list's counts."""
    if isinstance(value, dict):
        out = {k: unadded_835(x) for k, x in value.items() if k != "note_first"}
        if isinstance(out.get("counts"), dict) and isinstance(value.get("rows"), list):
            out["counts"] = {k: x for k, x in out["counts"].items() if k != "has_note"}
        return out
    if isinstance(value, list):
        return [unadded_835(x) for x in value]
    return value


def unadded_1092(path: str, value):
    """The reply with this issue's keys taken off each Postings row (the list's rows, or the one posting); any other
    route's reply as it is."""
    if path.split("?")[0] == "/api/postings":
        return {**value, "rows": [{k: v for k, v in r.items() if k not in ADDED_1092} for r in value["rows"]]}
    if re.fullmatch(r"/api/postings/\d+", path.split("?")[0]):
        return {k: v for k, v in value.items() if k not in ADDED_1092 - {"page_application_id"}}   # 892's stays
    return value


def unadded_1278(path: str, value):
    """The reply with this issue's keys taken off every posting, and off Activity its `closed_overnight` and issue
    1716's `unsure_waiting`."""
    route = path.split("?")[0]
    if route == "/api/activity":
        return _without(value, ("closed_overnight", "unsure_waiting"))
    if route == "/api/alarms":                        # and what issue 2073's notification names of the failed jobs
        return [{**a, "data": _without(a["data"], ("failed",))} for a in value]
    return _postings_without(path, value, ADDED_1278)


def unadded_1376(path: str, value):
    """The reply with `published` taken off every posting."""
    return _postings_without(path, value, ADDED_1376)


def unadded_1377(path: str, value):
    """The reply with the deadline's keys taken off every posting."""
    return _postings_without(path, value, ADDED_1377)
