"""
The ledger's `supersedes` and its mark: docs/architecture.md §1 (the claims ledger). A fact another supersedes carries
`superseded`, which is what keeps it off a page, so a ledger where it doesn't is refused.
"""

from jobagent.verify import ledger


def test_a_superseded_fact_without_its_mark_is_a_problem():
    def problems(**mark):
        facts = [{"id": "O1", "kind": "role", "text": "a", **mark}, {"id": "O2", "kind": "role", "text": "b", "supersedes": ["O1"]}]
        return ledger.supersede_problems({"projects": [{"id": "ops", "facts": facts}]})
    assert problems(superseded="by O2") == []
    (said,) = problems()
    assert "O1" in said and "O2" in said
