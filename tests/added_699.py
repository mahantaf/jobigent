"""
Issue 699's keys, taken out of a reply so the classic console's frozen sample still compares (docs/architecture.md §5,
A posting's notes; §6: the classic console is frozen).
"""

ADDED_699 = {"note_count", "posting_notes", "written_on"}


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
