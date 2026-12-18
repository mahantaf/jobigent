"""The Taken lines beside a one-call letter (issue 1370; docs/architecture.md §2.6, The one-call letter, live): api.whole_review
pairs each of the revise's `took` entries with the finding or note it is on by that entry's own `comment` (its `about`
and `comment`), never by its position, so a reply that reorders its comments or leaves one out marks only its own. No
model, no database."""

from jobagent import api as api_module, contract

FINDING = {"sentence": "I built a payment service.", "claim": "a payment service", "against": "his record",
           "problem": "Say whose service."}
FINDING2 = {"sentence": "I led the team.", "claim": "led", "against": "his record", "problem": "He did not lead it."}
NOTE = {"about": "paragraph 2", "note": "The last sentence trails off."}


def took(on: dict, took: bool, why: str) -> dict:
    """A stored `took` entry as writer.revise keeps it: the reply's entry with the comment it was given."""
    return {"took": took, "why": why, "comment": on}


def on(about: str, comment: str) -> dict:
    return {"about": about, "comment": comment}


def review(entries: list[dict]) -> dict:
    got = api_module.whole_review({"facts": {"findings": [FINDING, FINDING2]}, "style": {"notes": [NOTE]},
                                   "revise": {"called": True, "kept": True, "took": entries, "over": []}})
    contract.WholeReview.model_validate(got)
    return got


def test_a_reordered_reply_pairs_each_taken_line_with_its_own_finding():
    got = review([took(on(NOTE["about"], NOTE["note"]), False, "It reads fine."),
                  took(on(FINDING2["sentence"], FINDING2["problem"]), True, "He co-led it."),
                  took(on(FINDING["sentence"], FINDING["problem"]), True, "It says whose.")])
    assert got["facts"]["findings"] == [{**FINDING, "took": True, "why": "It says whose."},
                                        {**FINDING2, "took": True, "why": "He co-led it."}]
    assert got["style"]["notes"] == [{**NOTE, "took": False, "why": "It reads fine."}]


def test_a_reply_missing_one_comment_marks_only_the_others():
    got = review([took(on(FINDING["sentence"], FINDING["problem"]), True, "It says whose."),
                  took(on(NOTE["about"], NOTE["note"]), False, "It reads fine."),
                  {"took": True, "why": "On nothing shown.", "comment": None},
                  took(on("Another sentence.", "Not a finding."), True, "Matches nothing.")])
    assert got["facts"]["findings"] == [{**FINDING, "took": True, "why": "It says whose."},
                                        {**FINDING2, "took": None, "why": None}]
    assert got["style"]["notes"] == [{**NOTE, "took": False, "why": "It reads fine."}]
