"""
Issue 1092's keys on a Postings row, taken out of a GET /api/postings or GET /api/postings/:id reply so the classic
console's frozen sample still compares (docs/architecture.md §5, Response shapes: posting; §6: the classic console is
frozen). A queue row's own `review_score` and `review_verdict`, which the sample has, stay.
"""

import re

ADDED_1092 = {"page_application_id", "review_score", "review_verdict"}


def unadded_1092(path: str, value):
    """The reply with this issue's keys taken off each Postings row (the list's rows, or the one posting); any other
    route's reply as it is."""
    if path.split("?")[0] == "/api/postings":
        return {**value, "rows": [{k: v for k, v in r.items() if k not in ADDED_1092} for r in value["rows"]]}
    if re.fullmatch(r"/api/postings/\d+", path.split("?")[0]):
        return {k: v for k, v in value.items() if k not in ADDED_1092 - {"page_application_id"}}   # 892's stays
    return value
