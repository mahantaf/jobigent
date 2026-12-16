"""
The fields issue 407 added beside a code, by name, for the tests that hold the classic console's sample data to the
API's shapes: the sample is frozen with the console (docs/architecture.md §6), which ignores these fields, so those
tests compare it with a reply these are taken out of. Implements docs/architecture.md §5 and §6 (Proof, the words in
the API) for the tests.
"""

# Every `_said` field issue 407 added, wherever it sits in a reply. `reason_said` is left out: a job's and a parked
# night job's came before it, and a sample holds those; the score account's and the live view's are nested or typed.
SAID_407 = frozenset({
    "kind_said", "kind_title_said", "triage_pending_said", "last_activity_said", "unchecked_because_said",
    "triage_flags_said", "review_first_said", "join_said", "place_refused_said", "morning_call_said", "drop_reason_said",
    "source_said", "calls_said", "reasons_said", "noun_said", "nouns_said", "refused_said", "pending_said", "state_said",
})


def unsaid(value):
    """A reply with issue 407's fields taken out, at every depth."""
    if isinstance(value, dict):
        return {k: unsaid(v) for k, v in value.items() if k not in SAID_407}
    if isinstance(value, list):
        return [unsaid(v) for v in value]
    return value
