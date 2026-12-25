"""
What the triage tests share: a posting, a hand-written recording of its triage reply, and one job run as the worker
runs it (docs/architecture.md §2.4). A module of its own so that the public export, which leaves tests/test_triage.py
out, keeps the tests that need only these (docs/server.md, Runner, The public export).
"""

import json

import pytest

from jobagent import db, jobs, llm
from jobagent.agents import triage

MODEL = "claude-sonnet-5-5"                          # policy.models.triage in the test policy
FACT = "PW2"                                         # a fact the frozen block prints
# Two required rows quoting the default title, one met at weight 4 and one
# missing at weight 3: required fit 4/7, so the score is 57 at target, and
# Python's verdict is apply: over 55, and no key row unmet (§2.4).
ROWS = [{"text": "Software Engineer", "section": "required", "kind": "experience", "weight": 4, "status": "met",
         "evidence": [FACT], "why": "Built a Tree-sitter analyzer."},
        {"text": "Engineer", "section": "required", "kind": "technical", "weight": 3, "status": "missing",
         "evidence": [], "why": "Nothing shows it."}]
REPLY = {"actually_about": "Builds the internal developer tools.", "discipline": "same", "title_misleading": False,
         "seniority_read": "at target", "location_fit": "us", "requirements": ROWS,
         "variant": "A", "export_risk": "none", "export_quote": "", "flags": [], "verdict": "apply",
         "rationale": "Developer tooling in Python."}
SCORE = 57                                           # REPLY's score on the default posting


def row(**changes):
    return {**ROWS[0], **changes}


def lifted(reply: dict) -> dict:
    """The reply with each flat row (text, section, kind, weight, status,
    evidence, why: the v2 shape these tests write) lifted into a one-part v3 row,
    which scores exactly as the flat row did (§2.4, step 5f)."""
    def one(r):
        if "parts" in r:
            return r
        part = {"text": r["text"], "kind": r["kind"], "optional": False, "status": r["status"],
                "evidence": r.get("evidence", []), "why": r["why"]}
        return {k: r[k] for k in ("text", "section", "kind", "weight")} | {"join": "and", "parts": [part]}
    return {**reply, "requirements": [one(r) for r in reply.get("requirements", [])]} if "requirements" in reply else reply


def scored(reply=None, *, title="Software Engineer", jd="", facts=None):
    """triage.scoring over a reply, against the frozen block's facts unless given."""
    facts = triage.printed_facts(triage.candidate_block()) if facts is None else facts
    return triage.scoring({**REPLY, **(reply or {})}, title=title, jd=jd, facts=facts)


def posting(c, *, title="Software Engineer", jd="Build developer tools in Python.", location="Remote, US",
            company="Acme", state="discovered", source="poll"):
    company_id = None if company is None else (db.company_by_name(c, company) or {}).get("id")
    if company is not None and company_id is None:
        company_id = db.insert(c, "company", {"name": company})
    return db.insert(c, "posting", {"company_id": company_id, "url": f"https://example.com/{title}/{jd}",
                                    "title": title, "location": location, "source": source,
                                    "jd_text": jd, "state": state})


def reply_for(c, posting_id, root, **changes):
    """A hand-written recording of the reply `changes` makes from REPLY, for this posting."""
    fields = triage.prompt_fields(c, db.get(c, "posting", posting_id))
    _, body = llm.load("triage")
    path = llm.recording_path(root, "triage", MODEL, f"{llm.CACHE_MARK}\n".join(llm.fill(body, fields)))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"model": MODEL, "text": json.dumps(lifted({**REPLY, **changes})), "stop_reason": "end_turn",
                                "tokens_in": 1000, "tokens_out": 150}), encoding="utf-8")


@pytest.fixture
def replies(monkeypatch, tmp_path):
    monkeypatch.setattr(llm, "REPLAY_DIR", tmp_path / "llm")
    return tmp_path / "llm"


def run_only(c, job_id):
    """Claim this one job as jobs.claim does and run it, whatever else is queued:
    a triaged apply or consider leaves its check_evidence queued (§2.4)."""
    with db.transaction(c):
        assert db.get(c, "job", job_id)["state"] == "queued"
        db.update(c, "job", job_id, {"state": "running", "started_at": db.now(c), "run_after": None, "result": {}})
    jobs.run_job(c, db.get(c, "job", job_id))


def run(c, posting_id, **payload):
    job_id = jobs.enqueue(c, "triage_posting", {"posting_id": posting_id, **payload})
    run_only(c, job_id)
    return db.get(c, "job", job_id), db.get(c, "posting", posting_id)


def calls(c):
    return c.execute("SELECT count(*) FROM llm_call").fetchone()[0]
