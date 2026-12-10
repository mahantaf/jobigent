"""The score and the verdict are computed in code from what the model extracted (design, §2.4): the model never
returns a score, a claim with no checked evidence earns nothing, and the evidence check can only lower."""

import pytest

from jobagent import db
from jobagent.agents import triage

JD = "Who you are\nPython services\nProduction PostgreSQL\nGo or Rust\nClear writing\nNice to have\nTerraform\nMust live in Ohio"
FACTS = {"DA1": "Built the dispatch API in Python on PostgreSQL.", "RP1": "Rewrote the route planner as a Go service."}
T = triage.compile_targets({"never_claimed": ["CUDA"]})


def part(text, status="met", evidence=("DA1",), kind="technical", optional=False):
    return {"text": text, "kind": kind, "optional": optional, "status": status, "evidence": list(evidence), "why": ""}


def row(text, weight=3, section="required", kind="technical", parts=None, join="and", **one):
    return {"text": text, "section": section, "kind": kind, "weight": weight, "join": join,
            "parts": parts or [part(text, kind=kind, **one)]}


def reply(*rows, seniority="at target", discipline="same", verdict="apply", rationale="because"):
    return {"actually_about": "Building backend services.", "discipline": discipline, "title_misleading": False,
            "seniority_read": seniority, "location_fit": "us", "requirements": list(rows), "flags": [],
            "verdict": verdict, "rationale": rationale}


def score(fields, jd=JD, rulings=None):
    return triage.scoring(fields, title="Backend Engineer", jd=jd, facts=FACTS, rulings=rulings, t=T)


def test_the_reply_model_has_no_score_and_refuses_a_loose_type():
    assert "score" not in triage.TriageReply.model_fields and "fit" not in triage.TriageReply.model_fields
    good = reply(row("Python services"))
    assert triage.TriageReply.model_validate(good).requirements[0].parts[0].status == "met"
    for change in ({"title_misleading": "false"}, {"verdict": "strong apply"}, {"requirements": [row("x", weight=6)]},
                   {"requirements": [{**row("x"), "parts": []}]}):
        with pytest.raises(ValueError):
            triage.TriageReply.model_validate({**good, **change})


def test_weights_sections_and_rounding():
    got = score(reply(row("Python services", 5), row("Production PostgreSQL", 3, status="partial"),
                      row("Terraform", 2, section="preferred", status="missing", evidence=())))
    assert got["required_fit"] == pytest.approx(6.5 / 8) and got["preferred_fit"] == 0
    assert got["fit"] == pytest.approx(6.5 / 9) and got["score"] == 72 and got["scored_rows"] == 3


def test_a_quote_that_is_not_in_the_posting_earns_nothing_and_keeps_its_weight():
    got = score(reply(row("Python services", 5), row("Ten years of Haskell", 5)))
    assert got["rows"][1]["unverified"] and got["rows"][1]["credit"] == 0 and got["score"] == 50
    flags = triage.python_flags(reply(row("Python services", 5), row("Ten years of Haskell", 5)), "t", JD, 6, got)
    assert "requirement_unverified" in flags


def test_a_part_must_be_quoted_from_its_own_item():
    fields = reply(row("Production PostgreSQL", parts=[part("PostgreSQL"), part("Redis")]))
    parts = score(fields)["rows"][0]["parts"]
    assert [p["credit"] for p in parts] == [1, 0] and parts[1]["unverified"]


def test_a_claim_needs_evidence_the_block_printed():
    invented = score(reply(row("Python services", evidence=("ZZ9",))))
    assert invented["rows"][0]["parts"][0]["dropped"] == ["ZZ9"] and invented["score"] == 0
    assert score(reply(row("Python services", evidence=("candidate.md",))))["score"] == 0      # a skill needs a fact
    assert score(reply(row("Python services", kind="experience", evidence=("candidate.md",))))["score"] == 100
    nothing = score(reply(row("Python services", evidence=())))
    assert nothing["rows"][0]["parts"][0]["no_evidence"]
    assert "met_without_evidence" in triage.python_flags(reply(row("Python services", evidence=())), "t", JD, 6, nothing)


def test_what_the_candidate_never_claims_is_missing_whatever_the_reply_says():
    got = score(reply(row("CUDA kernels")), jd="CUDA kernels")
    assert got["rows"][0]["parts"][0]["never_claimed"] and got["score"] == 0


def test_soft_eligibility_and_optional_parts_are_shown_never_scored():
    fields = reply(row("Python services", 3), row("Clear writing", 5, kind="soft", status="missing", evidence=()),
                   row("Must live in Ohio", 5, kind="eligibility", status="missing", evidence=()))
    got = score(fields)
    assert got["score"] == 100 and [r["scored"] for r in got["rows"]] == [True, False, False]
    assert db.ELIGIBILITY_FLAG in triage.python_flags(fields, "t", JD, 6, got)
    optional = reply(row("Go or Rust", parts=[part("Go", evidence=("RP1",)), part("Rust", "missing", (), optional=True)]))
    assert score(optional)["score"] == 100


def test_and_averages_its_parts_and_or_takes_the_best():
    two = [part("Go", evidence=("RP1",)), part("Rust", "missing", ())]
    assert score(reply(row("Go or Rust", parts=two, join="and")))["rows"][0]["status"] == "partial"
    assert score(reply(row("Go or Rust", parts=two, join="or")))["rows"][0]["status"] == "met"


def test_seniority_takes_points_off_and_the_score_stays_in_range():
    assert score(reply(row("Python services"), seniority="above target"))["score"] == 85
    assert score(reply(row("Python services"), seniority="below target"))["score"] == 100
    assert score(reply(row("Python services", status="missing", evidence=()), seniority="above target"))["score"] == 0


def test_with_nothing_scored_there_is_no_fit_rather_than_a_zero():
    fields = reply(row("Clear writing", kind="soft"))
    got = score(fields)
    assert got["score"] is None and got["fit"] is None
    assert triage.decide(fields, got)["reason"] == "no_scored"
    assert "no_scored_requirements" in triage.python_flags(fields, "t", JD, 6, got)


def test_the_verdict_is_pythons_and_the_models_only_vetoes():
    met = reply(row("Python services", 5), verdict="consider")
    assert triage.decide(met, score(met))["verdict"] == "apply"            # its consider changes nothing
    vetoed = reply(row("Python services", 5), verdict="skip", rationale="A twelve-week program.")
    assert triage.decide(vetoed, score(vetoed)) == {"verdict": "skip", "reason": "model", "line": "A twelve-week program."}
    low = reply(row("Python services", 2), row("Production PostgreSQL", 5, status="missing", evidence=()), verdict="apply")
    assert triage.decide(low, score(low))["line"] == "Skip: fit 29% is under 55%."
    key = reply(row("Python services", 5), row("Production PostgreSQL", 4, status="partial"))
    assert triage.decide(key, score(key))["reason"] == "key_row"
    other = reply(row("Python services", 5), discipline="different")
    assert triage.decide(other, score(other))["reason"] == "discipline"


def test_a_verdict_and_a_score_that_disagree_are_flagged_not_changed():
    assert triage.mismatch("skip", 60) and triage.mismatch("consider", 85)
    assert not triage.mismatch("skip", 59) and not triage.mismatch("apply", 10) and not triage.mismatch("skip", None)


def test_years_above_the_threshold_are_a_flag_never_a_rejection():
    fields = reply(row("Python services"))
    assert triage.python_flags(fields, "Engineer", "8+ years of Python, 3+ yrs of Go", 6) == ["yoe_above_8"]
    assert triage.python_flags(fields, "Engineer", "6+ years of Python", 6) == []


def test_the_check_is_asked_only_what_could_still_be_lowered():
    fields = reply(row("Python services", 5), row("Production PostgreSQL", 4, status="missing", evidence=()),
                   row("Clear writing", 2, kind="soft"), row("Ten years of Haskell", 3))
    assert triage.asked(score(fields)) == [(1, 1)]


def test_a_ruling_lowers_and_never_raises():
    fields = reply(row("Python services", 5), row("Production PostgreSQL", 5, status="partial"))
    first = score(fields)
    lowered = score(fields, rulings=[{"n": 1, "part": 1, "ruling": "partial"}, {"n": 2, "part": 1, "ruling": "supported"}])
    assert (first["score"], lowered["score"], lowered["first_score"]) == (75, 50, 75)
    assert lowered["rows"][1]["credit"] == 0.5                      # supported keeps a partial at partial
    twice = score(fields, rulings=[{"n": 1, "part": 1, "ruling": "supported"}, {"n": 1, "part": 1, "ruling": "unsupported"}])
    assert twice["rows"][0]["credit"] == 0                          # of two rulings, the lowest
    unruled = score(fields, rulings=[{"n": 1, "part": 1, "ruling": "supported"}])
    assert unruled["rows"][1]["parts"][0]["unruled"] and unruled["score"] == 75
    assert triage.check_flags(unruled, "consider") == [triage.CHECK_INCOMPLETE]
    assert triage.lowest("apply", "consider") == "consider" and triage.lowest("consider", "apply") == "consider"


def test_what_the_check_says_beyond_its_rulings_is_recorded_and_never_scored():
    fields = reply(row("Python services", 5), row("Go or Rust", 3, status="missing", evidence=()))
    said = {"rulings": [{"n": 1, "part": 1, "ruling": "supported", "why": ""}, {"n": 2, "part": 1, "ruling": "supported", "why": ""},
                        {"n": 9, "part": 1, "ruling": "partial", "why": ""}],
            "missing_met": [{"n": 2, "part": 1, "evidence": ["RP1"], "why": ""}, {"n": 1, "part": 1, "evidence": ["XX1"], "why": ""}],
            "left_out": [{"text": "Clear writing", "section": "required", "kind": "soft", "why": ""},
                         {"text": "A sense of humour", "section": "required", "kind": "soft", "why": ""}]}
    scored = score(fields, rulings=said["rulings"])
    extras = triage.check_extras(said, fields, title="t", jd=JD, facts=FACTS, scored=scored)
    assert extras["ignored"] == [{"n": 2, "part": 1, "reason": "not_asked"}, {"n": 9, "part": 1, "reason": "no_such_row"}]
    assert [(m["no_evidence"], m["not_missing"]) for m in extras["missing_met"]] == [(False, False), (True, True)]
    assert [x["quote_found"] for x in extras["left_out"]] == [True, False]
    assert scored["score"] == 63                                    # the missing part stays missing


def test_the_account_says_where_the_points_went():
    fields = reply(row("Python services", 5, evidence=()), row("Production PostgreSQL", 4, status="partial"),
                   row("Must live in Ohio", 1, kind="eligibility", status="missing", evidence=()), seniority="above target")
    account = triage.score_account(fields, score(fields))
    assert [(x["n"], x["reason"]) for x in account["losses"]] == [(1, "no_citation"), (2, "partial")]
    assert account["deductions"] == [{"points": -15, "reason": "above target"}]
    assert account["to_check"][0]["text"] == "Must live in Ohio"


def test_quotes_are_compared_past_dashes_spaces_quotes_and_case():
    assert triage.within("“Full‑stack work”", "we do full-stack   WORK here")
    assert not triage.within("", "anything") and not triage.within("back-end", "backend")
