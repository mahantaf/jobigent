"""
Triage's rows as the plan's requirement list (issues 2199 and 2205): a repeated row is listed once, required when any of
its repeats is, and an ID a stored plan cites is taken. Tests docs/architecture.md §2.6 (The plan: whose list it reads).
No model call.
"""

from jobagent import db
from jobagent.agents import extract, tailor


def rows(*texts):
    return {"requirements": [{"text": t, "section": s, "kind": "skill"} for t, s in texts]}


def test_a_repeated_triage_row_is_left_out_so_the_list_stays_the_same_each_run():
    posting = {"triage_fields": rows(("Python", "required"), ("python ", "preferred"), ("Redis", "required"))}
    first = tailor.triage_list(posting)
    assert [(r["id"], r["text"]) for r in first] == [("R1", "Python"), ("R2", "Redis")]
    assert tailor.triage_list({**posting, "requirement_list": first}, {"R1", "R2"}) == first


def test_a_repeated_row_that_any_repeat_requires_is_required_in_the_first_ones_place():
    posting = {"triage_fields": rows(("Python", "preferred"), ("Redis", "preferred"), ("python ", "required"))}
    assert tailor.triage_list(posting) == [{"text": "Python", "section": "required", "id": "R1"},
                                           {"text": "Redis", "section": "preferred", "id": "R2"}]


def test_an_id_a_stored_plan_cites_is_taken_but_not_for_the_job_that_cited_it(conn):
    company = db.insert(conn, "company", {"name": "Acme"})
    pid, other = (db.insert(conn, "posting", {
        "company_id": company, "url": f"https://x.test/{n}", "title": "Engineer", "source": "poll",
        "triage_fields": rows(("Kafka", "required")), "requirement_list_source": "extractor",
        "requirement_list": [{"id": "R1", "text": "Python", "section": "required"}]}) for n in (1, 2))
    plan = lambda rid: {"plan": [{"requirement": rid, "text": "Kafka", "bullets": ["L4"]}]}
    job = db.insert(conn, "job", {"kind": "tailor_resume", "payload": {"posting_id": pid}, "state": "needs_input",
                                  "result": {"reason": "spend_cap", "detail": {"last_reply": plan("R2")}}})
    db.insert(conn, "job", {"kind": "tailor_resume", "payload": {"posting_id": other}, "state": "done",
                            "result": {"last_reply": plan("R9")}})
    posting = db.get(conn, "posting", pid)
    assert extract.ids_ever(conn, posting) == {"R1", "R2"}
    listed = lambda job_id: [r["id"] for r in tailor.with_triage_list(conn, posting, job_id)["requirement_list"]]
    assert listed(job) == ["R2"]                     # run again, the same request, so its paid reply replays
    assert listed(job + 100) == ["R3"]
