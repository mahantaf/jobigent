"""
Issue 469: the Review tab's ground, with no build and no node (docs/architecture.md §6, Proof, the new interface: The
workspace, Review; docs/console/workspace.md). There is a fixture for each review engine and for each of the tab's
states; each fixture's Scorecard holds exactly the keys verify/scorecard.py's `card` gives, and no ID in its words;
review.ts names every engine `contract.WorkspaceReview` allows, its rows only keys the card has, the fix actions it
reads in scorecard.DO's words, and a verdict in words for each verdict a review gives.
"""

import json
import re

import pytest

from jobagent import contract
from jobagent.verify import plain, scorecard
from tests.ui.conftest import UI
from tests.ui.harness import SAMPLE

REVIEW_TS = (UI / "src" / "pages" / "workspace" / "review.ts").read_text(encoding="utf-8")
ENGINES = {"typed": "review-typed", "v2": "review-v2", "v1": "review-v1"}
STATES = ("review", "review-new", "review-running", "review-stopped", "working", "compare")
CARD_KEYS = set(scorecard.card({"reply": {}, "computed": {}}, plain.Names(), lambda b: None, lambda t: None))


def fixture(name: str) -> dict:
    return json.loads((SAMPLE / f"applications.{{application_id}}@{name}.json").read_text(encoding="utf-8"))


def strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from strings(v)


def test_an_engine_fixture_for_every_engine_the_contract_allows():
    allowed = set(contract.WorkspaceReview.model_fields["engine"].annotation.__args__)
    assert set(ENGINES) == allowed
    for engine, name in ENGINES.items():
        assert fixture(name)["review"]["engine"] == engine


@pytest.mark.parametrize("name", list(ENGINES.values()) + ["review-running"])
def test_each_scorecard_holds_the_card_s_keys_and_no_id(name):
    card = fixture(name)["review"]["scorecard"]
    assert set(card) == CARD_KEYS
    for words in strings(card):
        assert not any(scorecard.ID_LIKE.fullmatch(w.strip("'.,:;()")) for w in words.split()), words
        assert "—" not in words


@pytest.mark.parametrize("name", STATES)
def test_each_state_s_fixture_is_there(name):
    data = fixture(name)
    contract.Workspace.model_validate(data)


def test_review_ts_names_rows_the_card_has_and_reads_its_words():
    rows = REVIEW_TS[REVIEW_TS.index("export const ROWS"):REVIEW_TS.index("};", REVIEW_TS.index("export const ROWS"))]
    engines = dict(re.findall(r"(\w+): \[([^\]]*)\]", rows))
    assert set(engines) == set(ENGINES)
    for engine, keys in engines.items():
        named = set(re.findall(r'"(\w+)"', keys))
        assert named <= CARD_KEYS, engine
    for action in ("swap", "add", "drop"):
        assert f'export const DO_{action.upper()} = "{scorecard.DO[action]}";' in REVIEW_TS
    verdicts = REVIEW_TS[REVIEW_TS.index("export const VERDICT_WORDS"):REVIEW_TS.index("};", REVIEW_TS.index("export const VERDICT_WORDS"))]
    assert set(re.findall(r"^\s*(\w+): \{", verdicts, re.M)) == {"send", "revise", "park"}
    assert scorecard.full("a", "b")[0]["label"] == "Going out" and scorecard.full("a", "b")[1]["label"] == "Coming in"
    assert '"Coming in"' in REVIEW_TS                    # a swap's bullet going out is told by its bank ID (issue 1554)
