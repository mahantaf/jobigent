"""
The words and signs that join a range's two ends in the description read (posting_read.RANGE). Tests
docs/architecture.md §2.4 (The description read). No call, no network, no model.
"""

from jobagent import posting_read as pr
from tests.cases import over


def senior_skip(description: str, quote: str) -> dict | None:
    """What a Senior title's read comes to when Haiku quotes `quote` for 6 required years."""
    entry = {"quote": quote, "years": 6, "required": True, "degree": "any", "scope": "overall"}
    reply = {"years": [entry], "work": {"quotes": [], "reasoning": "", "mainly": "unclear"}, "fact": None}
    return pr.compare(pr.verified(reply, description), {"senior_title": 0.97}, None)


@over("description", [
    "4 or 6 years of Go", "4/6 years of Go", "4 / 6 years of Go", "4 years or 6 years of Go",
    "4 years or up to 6 years of Go", "four (4) or six (6) years of Go",
    "4 years, or 6 years of Go", "4 and/or 6 years of Go", "4 years, or up to 6 years of Go",
])
def test_a_senior_job_that_takes_four_years_is_not_skipped_as_one_that_asks_for_six(description):
    cut = description[description.index("six" if "six" in description else "6"):]
    assert senior_skip(description, cut) is None and not pr.found(cut, description)
    assert senior_skip(description, description) is None            # quoted whole, its lower end counts
    assert pr.verified({"years": [{"quote": description, "years": 6}]}, description)["years"]["entries"][0]["figure"] == 4
