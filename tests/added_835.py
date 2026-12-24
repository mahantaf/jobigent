"""
Issue 835's keys, taken out of a reply so the classic console's frozen sample still compares (docs/architecture.md §5,
A posting's notes; §6: the classic console is frozen): `note_first` on every posting row, and `has_note` in the
Postings list's counts.
"""


def unadded_835(value):
    """The reply with `note_first` taken out at every depth and `counts.has_note` off a list's counts."""
    if isinstance(value, dict):
        out = {k: unadded_835(x) for k, x in value.items() if k != "note_first"}
        if isinstance(out.get("counts"), dict) and isinstance(value.get("rows"), list):
            out["counts"] = {k: x for k, x in out["counts"].items() if k != "has_note"}
        return out
    if isinstance(value, list):
        return [unadded_835(x) for x in value]
    return value
