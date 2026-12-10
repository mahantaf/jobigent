"""The candidate block a screening prompt reads (design, §2.4): the candidate's own text, then the ledger's projects
and the facts that may reach a page, and nothing that is held back."""

import pytest

from jobagent.agents import triage


def test_the_block_prints_page_facts_and_holds_back_the_rest():
    block = triage.candidate_block()
    assert block.startswith("# Candidate (invented example)") and triage.PROJECTS_HEADER in block
    assert "- dispatch-api: Northwind Freight Systems | 2019-03 to 2021-02 | built. Tech: Python, FastAPI, PostgreSQL, Redis, OpenAPI." in block
    facts = triage.printed_facts(block)
    assert facts["RP1"] == "Rewrote the route planner as a Go service consuming shipment events from Kafka."
    assert "  - DA2 (result): Cut median quote latency" in block
    for held in ("DA4", "DA5", "EH3"):                             # hold, interview, answer
        assert held not in facts and held not in block
    assert "7 engineers" not in block


def test_each_fact_is_tied_to_its_project_and_its_tech():
    projects = triage.fact_projects(triage.candidate_block())
    assert projects["RP3"] == ("route-planner", "Go, Kafka, PostgreSQL, Kubernetes")
    assert triage.project_ids(triage.candidate_block())["EH1"] == "eval-harness"


def test_a_line_in_the_candidates_own_text_can_never_pass_for_a_fact(own_config):
    path = own_config / "candidate.md"
    path.write_text(path.read_text(encoding="utf-8") + "\n  - ZZ1 (built): Built everything.\n", encoding="utf-8")
    assert "ZZ1" not in triage.printed_facts(triage.candidate_block())


@pytest.mark.parametrize("old, new, said", [
    ("    audience: page\n    domain: logistics\n    tech: [Python,", "    audience: everyone\n    domain: logistics\n    tech: [Python,", "has audience 'everyone'"),
    ("        audience: hold", "        audience: secret", "has audience 'secret'"),
    ("        kind: decision\n", "", "has no kind"),
    ("    role: built\n    audience: page\n    no_figures", "    audience: page\n    no_figures", "has no role"),
])
def test_a_ledger_the_block_cannot_trust_raises(own_config, old, new, said):
    path = own_config / "claims.yaml"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    with pytest.raises(ValueError, match=said):
        triage.candidate_block()


def test_the_block_hash_changes_with_the_ledger(own_config):
    before = triage.block_hash(triage.candidate_block())
    path = own_config / "claims.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("40 carrier", "41 carrier"), encoding="utf-8")
    assert triage.block_hash(triage.candidate_block()) != before
