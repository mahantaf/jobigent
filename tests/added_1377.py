"""
Issue 1377's keys, taken out of a reply so the classic console's frozen sample still compares (docs/architecture.md
§2.3, The deadline; §1, migration 55; §6: the classic console is frozen): `deadline` and `deadline_source` on every
posting a reply carries, and `deadline_read` on a posting's own detail.
"""

KEYS = ("deadline", "deadline_source", "deadline_read")


def _posting(row):
    return {k: v for k, v in row.items() if k not in KEYS} if isinstance(row, dict) else row


def unadded_1377(path: str, value):
    """The reply with this issue's keys taken off: a list's rows, a job's posting, and one posting."""
    route = path.split("?")[0]
    if isinstance(value, list):
        return [{**_posting(r), **({"posting": _posting(r["posting"])} if isinstance(r.get("posting"), dict) else {})}
                if isinstance(r, dict) else r for r in value]
    if isinstance(value, dict) and isinstance(value.get("rows"), list):
        return {**value, "rows": [_posting(r) for r in value["rows"]]}
    if isinstance(value, dict) and route.startswith("/api/postings/"):
        return _posting(value)
    return value
