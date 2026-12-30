"""
The review's verdict in the Scorecard's lines: send, revise and hold, never the stored `park`, and a date as the console
writes dates. Implements docs/architecture.md §6 (Proof: the Review tab's rescored line), issue 2348.
"""

import re
from pathlib import Path

import pytest

from jobagent.verify import plain, scorecard

REPO = Path(__file__).resolve().parent.parent
RESCORED = {"rescored": True, "rescored_on": "2026-11-02", "computed": {"score": 58.0, "verdict": "park"},
            "computed_before": {"score": 61.5, "verdict": "revise"}}


def test_the_rescored_line_says_hold_and_a_date_in_words():
    assert scorecard.rescored_line(RESCORED) == (
        "Rescored with the checks in code on Nov 2: 58.0 (hold); 61.5 (revise) when it was stored.")


@pytest.mark.parametrize("day", [None, "", "yesterday"])
def test_a_day_it_cannot_read_is_left_out(day):
    assert scorecard.rescored_line({**RESCORED, "rescored_on": day}) == (
        "Rescored with the checks in code: 58.0 (hold); 61.5 (revise) when it was stored.")


def test_a_review_never_rescored_has_no_line():
    assert scorecard.rescored_line({**RESCORED, "rescored": False}) is None
    assert scorecard.rescored_line({**RESCORED, "computed_before": {}}) is None


def test_the_parked_line_beside_it_uses_the_same_words():
    job = {"kind": "review_resume", "state": "needs_input",
           "result": {"reason": "review_park", "detail": {"columns": {"review": {**RESCORED, "computed_before": {"score": 61.5, "verdict": "park"},
                                                                                "computed": {"score": 72.0, "verdict": "revise"}}}}}}
    card = scorecard.job_view(job, plain.Names(), lambda b: None, lambda t: None)["scorecard"]
    assert card["parked_on"] == ("Parked on hold (61.5); rescored with the checks in code, revise (72.0). "
                                 "It stays parked until you choose.")
    assert card["verdict"] == "revise"                       # the read's own value is the stored one


def test_the_kit_and_the_scorecard_hold_the_same_words():
    source = (REPO / "ui" / "src" / "kit" / "verdict.ts").read_text(encoding="utf-8")
    words = re.search(r"REVIEW_WORDS[^=]*= \{([^}]*)\}", source)[1]
    assert dict(re.findall(r'(\w+): "([^"]+)"', words)) == scorecard.VERDICT_WORDS
