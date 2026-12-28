"""
Issue 471: Compare's ground, with no build and no node (docs/architecture.md §6, Proof, the new interface: The
workspace, Compare; docs/console/workspace.md). Each Compare fixture is a reply the route could give: its changes are
exactly what api.compare_pages finds between its two pages, every one with its one mark, each worded by
plain.mark_said; its counts, count line and score line are plain's; each asked row's status in plain's words; the
409's sentence is plain.NO_REVISED, as compare.ts holds it; the read that waits on the default reply holds its revised
page, and the read after Use revised prints it; and no fixture's words hold a long dash.
"""

import json
import re

import pytest

from jobagent import api, contract
from jobagent.verify import plain
from tests.cases import over
from tests.ui.conftest import UI
from tests.ui.harness import SAMPLE

COMPARE_TS = (UI / "src" / "pages" / "workspace" / "compare.ts").read_text(encoding="utf-8")
REPLIES = ("", "compare-reviewed", "compare-old", "compare-none")


def reply(variant: str) -> dict:
    name = "applications.{application_id}.compare" + (f"@{variant}" if variant else "")
    return json.loads((SAMPLE / f"{name}.json").read_text(encoding="utf-8"))


def read(variant: str) -> dict:
    return json.loads((SAMPLE / f"applications.{{application_id}}@{variant}.json").read_text(encoding="utf-8"))


@over("variant", REPLIES)
def test_each_reply_s_changes_are_what_python_finds_between_its_pages(variant):
    data = reply(variant)
    contract.Compare.model_validate(data)
    found = api.compare_pages(data["current"], data["revised"])
    for mark in found:
        mark["said"] = plain.mark_said(mark, lambda role: role)
    assert data["changes"] == found                                           # one row a change, none from a fix
    counts = {k: sum(m["mark"] == k for m in found) for k in plain.MARKS}
    assert data["counts"] == {"total": len(found), **counts}
    assert data["count_said"] == plain.compare_count_said(counts)
    assert data["scores_said"] == plain.compare_scores_said(data["scores"]["current"], data["scores"]["revised"])
    assert (plain.PROJECTED_SAID in data["notes"]) == data["scores"]["revised"]["projected"]
    for row in data["asked"]:
        assert row["status_said"] == plain.STATUS_SAID[row["status"]]


def test_the_replies_hold_every_kind_of_change_a_rewording_inside_a_move_and_done_and_not_done():
    kinds = {m["mark"] for v in REPLIES for m in reply(v)["changes"]}
    assert kinds == set(plain.MARKS)
    assert any(m["mark"] == "moved" and m.get("runs") for m in reply("compare-reviewed")["changes"])
    statuses = {(r["kind"], r["status"]) for v in REPLIES for r in reply(v)["asked"]}
    assert {("fix", "done"), ("fix", "not_done"), ("words", "done"), ("words", "not_done")} <= statuses
    assert reply("compare-old")["measured"] == "Effect not measured: this revise kept no earlier review."
    assert reply("compare-none")["changes"] == [] and reply("compare-none")["count_said"] == plain.NO_CHANGE


def test_the_refusal_and_no_revised_page_are_plain_s_words():
    gone = reply("compare-gone")["$refusal"]
    assert gone == {"status": 409, "body": {"detail": plain.NO_REVISED}}
    assert f'export const NO_REVISED = "{plain.NO_REVISED}";' in COMPARE_TS


def test_the_reads_beside_them_agree_with_the_default_reply():
    waiting, used = read("compare"), read("compare-used")
    assert waiting["revised"]["page"] == reply("")["revised"] and waiting["page"] == reply("")["current"]
    assert waiting["revised"]["job_id"] == reply("")["job_id"]
    assert waiting["revised"]["changed"] == reply("")["counts"]["total"]
    assert used["revised"] is None and used["page"] == reply("")["revised"]
    assert used["next_step"] == "review_new" and used["next_step_said"] == "Review the new page"
    for data in (waiting, used):
        contract.Workspace.model_validate(data)                  # `built` in the model since issue 654


@pytest.mark.parametrize("variant", REPLIES)
def test_no_fixture_s_words_hold_a_long_dash(variant):
    assert not re.search("[—–]", json.dumps(reply(variant), ensure_ascii=False))
