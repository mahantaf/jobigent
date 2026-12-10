"""The spine end to end on the recorded example: boards read, every posting stored before anything judges it, gate 1
in code, triage and the evidence check replayed, the score computed in Python (design, §2.1, §2.3, §2.4)."""

import json
import subprocess
import sys

import httpx
import pytest

from jobagent import cli, db, jobs, llm, worker
from jobagent.agents import poll, triage

ROOT = db.ROOT


@pytest.fixture
def example(conn):
    """The recorded boards and replies in place, on a migrated scratch database."""
    cli.use_recordings()
    return conn


def by_title(conn) -> dict:
    return {p["title"] + ("" if p["location"] != "Berlin, Germany" else " (Berlin)"): p for p in db.postings(conn)}


def test_every_posting_is_stored_before_anything_judges_it(example):
    jobs.enqueue_poll(example)
    jobs.run_next(example)                                           # the poll alone
    rows = db.postings(example)
    assert len(rows) == 12
    assert all(p["state"] == "discovered" and p["triage_verdict"] is None for p in rows)
    assert example.execute("SELECT count(*) FROM llm_call").fetchone()[0] == 0
    waiting = example.execute("SELECT kind, count(*) FROM job WHERE state = 'queued' GROUP BY kind").fetchall()
    assert [tuple(r) for r in waiting] == [("triage_posting", 12)]   # one triage a posting, from state


def test_the_whole_run(example):
    jobs.enqueue_poll(example)
    assert worker.run(example, until_empty=True) == 16               # 1 poll, 12 triages, 3 checks
    assert example.execute("SELECT count(*) FROM job WHERE state != 'done'").fetchone()[0] == 0
    p = by_title(example)
    got = {title: (row["triage_verdict"], row["triage_score"], row["state"]) for title, row in p.items()}
    assert got == {
        "Backend Engineer, Scheduling": ("apply", 92, "triaged"),
        "Software Engineer, Evaluation Tooling": ("apply", 92, "triaged"),
        "Software Engineer, Pipelines": ("consider", 83, "triaged"),
        "Platform Engineer, Data Plane": ("skip", 30, "rejected"),
        "Engineering Manager, Platform": ("skip", None, "rejected"),
        "Software Engineering Intern": ("skip", None, "rejected"),
        "Backend Engineer (Berlin)": ("skip", None, "rejected"),
        "Field Engineer": ("blocked", None, "rejected"),
        "Account Executive": ("skip", None, "rejected"),
        "Solutions Engineer - Utilities": ("skip", None, "rejected"),
        "Firmware Engineer, Survey Drones": ("skip", None, "rejected"),
        "Office Coordinator": ("skip", None, "rejected"),
    }
    # gate 1 made no call: four triages and three checks are the only rows, each naming its prompt and model
    calls = [tuple(r) for r in example.execute("SELECT prompt, count(*) FROM llm_call GROUP BY prompt ORDER BY prompt")]
    assert calls == [("evidence_check", 3), ("triage", 4)]
    for row in p.values():
        if db.gate_1_decided(row):
            assert row["triage_model"] is None and row["triage_fields"] == {} and row["triage_rationale"]
        else:
            assert row["triage_model"] == "claude-sonnet-5-5" and len(row["triage_prompt_hash"]) == 12
            assert row["triage_prompt_hash"] == llm.prompt_hash(llm.load("triage")[0])
            assert row["triage_block_hash"] == triage.block_hash(triage.candidate_block())


def test_code_overrules_the_model_where_the_evidence_does_not_hold(example):
    jobs.enqueue_poll(example)
    worker.run(example, until_empty=True)
    p = by_title(example)
    # the model said "consider"; a core requirement is missing and a claim cites no fact, so Python's fit is under the line
    platform = p["Platform Engineer, Data Plane"]
    assert platform["triage_fields"]["verdict"] == "consider" and platform["triage_scoring"]["verdict"]["reason"] == "score"
    assert platform["triage_scoring"]["rows"][2]["parts"][0]["no_evidence"]
    assert "met_without_evidence" in platform["triage_flags"]
    # the model said every row is met; the blind check read one citation as partial, and the verdict fell
    pipelines = p["Software Engineer, Pipelines"]
    assert pipelines["triage_fields"]["verdict"] == "apply" and pipelines["triage_scoring"]["first_score"] == 100
    assert pipelines["triage_scoring"]["rows"][2]["parts"][0]["ruling"] == "partial"
    assert pipelines["evidence_at"] and pipelines["evidence_prompt_hash"] == llm.prompt_hash(llm.load("evidence_check")[0])
    # a flag is a flag: eight years asked for, flagged, still an apply
    evaluation = p["Software Engineer, Evaluation Tooling"]
    assert "yoe_above_8" in evaluation["triage_flags"] and evaluation["triage_verdict"] == "apply"
    assert evaluation["evidence_scoring"]["left_out"] == [{"text": "Comfort reading model outputs critically", "quote_found": True}]
    assert p["Platform Engineer, Data Plane"]["evidence_at"] is None          # a skip is never checked


def test_the_check_never_sees_the_first_readers_reasons(example):
    jobs.enqueue_poll(example)
    worker.run(example, until_empty=True)
    p = by_title(example)["Software Engineer, Pipelines"]
    first = triage.scoring(p["triage_fields"], title=p["title"], jd=p["jd_text"], facts=triage.kept_facts(p["triage_scoring"]),
                           projects=triage.kept_projects(p["triage_scoring"]))
    rows = triage.rows_text(p["triage_fields"], first, triage.candidate_block())
    assert "Part 1 (asked: yes)" in rows and "RP3, from route-planner (Tech: Go, Kafka, PostgreSQL, Kubernetes)" in rows
    for hidden in (p["triage_rationale"], "Added load shedding on Kubernetes and cut on-call pages.", "apply", "100"):
        assert hidden not in rows


def test_a_second_poll_stores_nothing_new_and_pays_for_nothing(example):
    for _ in range(2):
        jobs.enqueue_poll(example)
        worker.run(example, until_empty=True)
    assert len(db.postings(example)) == 12
    assert example.execute("SELECT count(*) FROM llm_call").fetchone()[0] == 7
    assert example.execute("SELECT count(*) FROM job WHERE kind = 'triage_posting'").fetchone()[0] == 12
    last = example.execute("SELECT result FROM job WHERE kind = 'poll_all' ORDER BY id DESC LIMIT 1").fetchone()[0]
    assert json.loads(last)["new"] == 0 and json.loads(last)["enqueue"] == []


def test_an_empty_or_failed_board_is_counted_once_a_day_until_it_is_an_alarm(example):
    def poll_once():
        jobs.enqueue_poll(example)
        worker.run(example, until_empty=True)
        return db.company_by_name(example, "Quillfeather")

    assert poll_once()["empty_streak"] == 1
    assert poll_once()["empty_streak"] == 1                          # the same day counts once
    for day in (2, 3):
        example.execute("UPDATE company SET last_polled_at = '2001-01-01T00:00:00Z' WHERE name = 'Quillfeather'")
        assert poll_once()["empty_streak"] == day
    assert "Quillfeather (greenhouse/quillfether): 3 days with no postings" == cli.alarms(example)
    assert db.company_by_name(example, "Kestrel Yard")["empty_streak"] == 0


def test_a_board_that_answers_with_no_jobs_looks_like_no_openings_and_is_counted_too(conn, own_config, tmp_path):
    (own_config / "companies.txt").write_text("Kestrel Yard https://job-boards.greenhouse.io/kestrelyard\n"
                                              "Saltmarsh Analytics https://jobs.ashbyhq.com/saltmarsh\n", encoding="utf-8")
    boards = tmp_path / "boards"
    (boards / "greenhouse").mkdir(parents=True)
    (boards / "greenhouse" / "kestrelyard.json").write_text('{"jobs": []}', encoding="utf-8")
    cli.use_recordings(boards=boards)
    result = poll.poll_all({}, conn=conn, job_id=0)
    assert [(e["name"], e["error"]) for e in result["empty"]] == [("Kestrel Yard", None), ("Saltmarsh Analytics", "HTTP 404")]


def test_a_night_when_nothing_answers_counts_against_nobody(conn, monkeypatch):
    def down(request):
        raise httpx.ConnectError("no route")
    monkeypatch.setattr(poll, "TRANSPORT", httpx.MockTransport(down))
    with pytest.raises(RuntimeError, match="no board got an HTTP response"):
        poll.poll_all({}, conn=conn, job_id=0)
    assert conn.execute("SELECT max(empty_streak) FROM company").fetchone()[0] == 0


def test_an_override_sends_a_gate_1_skip_to_the_model(example):
    jobs.enqueue_poll(example)
    jobs.run_next(example)
    berlin = by_title(example)["Backend Engineer (Berlin)"]
    with pytest.raises(LookupError, match="no recording"):           # past gate 1 it asks the model, and none is recorded
        triage.triage_posting({"posting_id": berlin["id"], "skip_gate_1": True}, conn=example, job_id=None)
    assert db.get(example, "posting", berlin["id"])["state"] == "discovered"   # nothing was written


def test_with_the_check_switched_off_triages_reading_stands(example, own_config):
    path = own_config / "profile.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("evidence_check: true", "evidence_check: false"), encoding="utf-8")
    jobs.enqueue_poll(example)
    worker.run(example, until_empty=True)
    pipelines = by_title(example)["Software Engineer, Pipelines"]
    assert (pipelines["triage_verdict"], pipelines["triage_score"], pipelines["evidence_at"]) == ("apply", 100, None)
    assert example.execute("SELECT count(*) FROM llm_call WHERE prompt = 'evidence_check'").fetchone()[0] == 0


def test_the_worker_refuses_to_start_without_a_key_or_recordings(own_config):
    assert worker.start_errors() == [f"{llm.KEY_ENV} is not set (§7)"]
    assert worker.start_errors(jobs.FETCH) == []                     # the fetch lane calls no model
    cli.use_recordings()
    assert worker.start_errors() == []
    (own_config / "profile.yaml").write_text("policy: {models: {}}\n", encoding="utf-8")
    assert "policy has no token_ceiling" in worker.start_errors()


def test_the_command_line_runs_lists_and_shows(tmp_path, capsys):
    path = str(tmp_path / "cli.db")
    assert cli.main(["run", "--recorded", "--db", path]) == 0
    out = capsys.readouterr().out
    assert "ran 16 jobs" in out and "12 new postings stored" in out and "model calls logged: 7" in out
    assert "Quillfeather (greenhouse/quillfether): HTTP 404, day 1" in out
    assert out.index("Backend Engineer, Scheduling") < out.index("Platform Engineer, Data Plane") < out.index("Office Coordinator")
    assert cli.main(["show", "3", "--db", path]) == 0 and "decided by gate 1" in capsys.readouterr().out
    cli.main(["postings", "--db", path])
    listing = capsys.readouterr().out
    conn = db.connect(path)
    pipelines = by_title(conn)["Software Engineer, Pipelines"]["id"]
    conn.close()
    cli.main(["show", str(pipelines), "--db", path])
    shown = capsys.readouterr().out
    assert "the evidence check moved the fit from 100 to 83" in shown and "[check: partial]" in shown
    assert "Consider: required row 3 (weight 4)" in listing


def test_the_example_recordings_are_named_for_the_prompts_they_answer():
    done = subprocess.run([sys.executable, str(ROOT / "tools" / "rekey_recordings.py"), "--check"],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.strip() == "every recording is named for the prompt it answers"
