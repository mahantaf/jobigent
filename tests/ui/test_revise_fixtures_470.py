"""
Issue 470: the Revise tab's ground, with no build and no node (docs/architecture.md §6, Proof, the new interface: The
workspace, Revise; docs/console/workspace.md). There is a fixture for each of the tab's states, each a model the read's
route allows, and the fixes route's while an ask for fixes runs and once its fixes land; each reason a fixture gives is
the API's words for its code; each row's effect reads as scorecard.projected_effect words it, and each projection line
as scorecard.projection_line does; revise.ts's structural actions are tailor.STRUCTURAL; and no fixture's words hold an
ID or a long dash.
"""

import json
import re

import pytest

from jobagent import contract
from jobagent.agents import tailor
from jobagent.verify import plain, scorecard
from tests.cases import over
from tests.ui.conftest import UI
from tests.ui.harness import SAMPLE

REVISE_TS = (UI / "src" / "pages" / "workspace" / "revise.ts").read_text(encoding="utf-8")
STATES = ("revise-fixes", "revise-refused", "revise-waiting", "revise-ask-send", "revise-ask-not-send", "revise-asking",
          "revise-nothing", "revise-closed", "revise-running")
ROUTE = ("asking", "asked")
EFFECT = re.compile(r"^(?:[+−]\d+\.\d points: |no change: |not projected: ).+")


def read(name: str) -> dict:
    return json.loads((SAMPLE / f"applications.{{application_id}}@{name}.json").read_text(encoding="utf-8"))


def fixes_route(name: str) -> dict:
    return json.loads((SAMPLE / f"applications.{{application_id}}.fixes@{name}.json").read_text(encoding="utf-8"))


def every_fixes():
    for name in STATES:
        yield name, read(name)["fixes"]
    for name in ROUTE:
        yield f"fixes@{name}", fixes_route(name)


def drawn(fixes: dict):
    """The words the tab can draw from a fixes reply: never the raw fixes it sends back."""
    for row in fixes.get("rows") or []:
        yield from (row["do"], row["where"], row["bullet"] or "", row["why"], row["effect"] or "")
        yield from (f["text"] for f in row["full"])
    yield from fixes.get("gap_lines") or []
    for key in ("refused_said", "projection_said", "change", "change_refused"):
        if fixes.get(key):
            yield fixes[key]


@pytest.mark.parametrize("name", STATES)
def test_each_state_s_fixture_is_a_read_the_route_allows(name):
    data = read(name)
    contract.Workspace.model_validate(data)


@pytest.mark.parametrize("name", ROUTE)
def test_the_fixes_route_s_fixtures_are_its_model(name):
    contract.Fixes.model_validate(fixes_route(name))
    assert (fixes_route(name)["asking_fixes"] is None) == (name == "asked")


@over("name,fixes", list(every_fixes()))
def test_each_reason_effect_and_projection_is_in_the_api_s_words(name, fixes):
    if fixes["refused"] is not None:
        assert fixes["refused_said"] == plain.revise_refused_said(fixes["refused"]), name
    if fixes.get("words_refused") is not None:
        assert fixes["words_refused"] == fixes["refused"], name
    if fixes.get("way_out") is not None:
        assert tailor.way_out(fixes["refused"]) == fixes["way_out"], name
    for row in fixes.get("rows") or []:
        assert EFFECT.match(row["effect"]), (name, row["effect"])
        assert row["do"] in scorecard.DO.values()
    if fixes.get("projection"):
        assert fixes["projection_said"] == scorecard.projection_line(fixes["projection"]), name
        assert len(fixes["rows"]) == len(fixes["groups"]) == len(fixes["ticked"])
    for f in fixes["fixes"]:
        assert f["action"] in scorecard.DO
    for words in drawn(fixes):
        assert "—" not in words, (name, words)
        assert not any(scorecard.ID_LIKE.fullmatch(w.strip("'.,:;()")) for w in words.split()), (name, words)


def test_the_states_hold_what_the_tab_draws():
    main = read("revise-fixes")["fixes"]
    assert any(r["effect"].startswith("−") for r in main["rows"])          # Other changes you can make
    assert any(r["do"] == "Rewrite" for r in main["rows"])                 # before and after of a rewrite
    assert any(r["do"] == "Swap" and [f["label"] for f in r["full"]] == ["Going out", "Coming in"] for r in main["rows"])
    refused = read("revise-refused")["fixes"]
    assert refused["remembered"] and refused["change"] and refused["change_refused"]
    waiting = read("revise-waiting")["fixes"]
    assert waiting["waiting"]["job_id"] == read("revise-waiting")["revised"]["job_id"]
    assert tailor.structural([f for g, t in zip(waiting["groups"], waiting["ticked"]) if t for f in (waiting["fixes"][i] for i in g)], None)
    assert read("revise-ask-send")["fixes"]["review_verdict"] == "send"
    assert read("revise-ask-not-send")["fixes"]["review_verdict"] != "send"
    assert read("revise-asking")["fixes"]["asking_fixes"]["job_id"] == fixes_route("asking")["asking_fixes"]["job_id"]
    assert read("revise-running")["fixes"]["revising"]["state"] == "running"


def test_revise_ts_s_structural_actions_are_tailor_s():
    found = re.search(r"export const STRUCTURAL = \[([^\]]*)\] as const;", REVISE_TS)
    assert found and tuple(re.findall(r'"(\w+)"', found.group(1))) == tailor.STRUCTURAL
