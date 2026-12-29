"""
Issue 1278's keys, taken out of a reply so the classic console's frozen sample still compares (docs/architecture.md
§2.3, Is it still open; §5; §6: the classic console is frozen): the open check's four columns on every posting a reply
carries, and Activity's `closed_overnight`; and issue 1716's, Activity's `unsure_waiting`.
"""

ADDED_1278 = {"open_checked_at", "open_result", "closed_at", "open_unknowns"}


def _posting(row):
    return {k: v for k, v in row.items() if k not in ADDED_1278} if isinstance(row, dict) else row


def unadded_1278(path: str, value):
    """The reply with this issue's keys taken off: a list's rows, a job's posting, one posting, and Activity's count."""
    route = path.split("?")[0]
    if route == "/api/activity":
        return {k: v for k, v in value.items() if k not in ("closed_overnight", "unsure_waiting")}
    if route == "/api/alarms":                        # and what issue 2073's notification names of the failed jobs
        return [{**a, "data": {k: v for k, v in a["data"].items() if k != "failed"}} for a in value]
    if isinstance(value, list):
        return [{**_posting(r), **({"posting": _posting(r["posting"])} if isinstance(r.get("posting"), dict) else {})}
                if isinstance(r, dict) else r for r in value]
    if isinstance(value, dict) and isinstance(value.get("rows"), list):
        return {**value, "rows": [_posting(r) for r in value["rows"]]}
    if isinstance(value, dict) and route.startswith("/api/postings/"):
        return _posting(value)
    return value
