"""The model gateway on recordings: one prompt file, one hash, one row, one validated reply (design, §3). No test
calls a model: no model package is installed, and the socket fixture would fail a call anyway."""

import json

import pytest
from pydantic import BaseModel

from jobagent import db, jobs, llm

MODEL = "claude-sonnet-5-5"


class Echo(BaseModel):
    said: str


@pytest.fixture
def prompts(monkeypatch, tmp_path):
    """A scratch prompts folder with one prompt, `echo`, that has a notes block and a cache mark."""
    folder = tmp_path / "prompts"
    folder.mkdir()
    (folder / "echo.md").write_text("<!--\nnotes for people\n-->\nRepeat for {who}.\n<!-- cache -->\nSay: {word}\n",
                                    encoding="utf-8")
    monkeypatch.setattr(llm, "PROMPTS", folder)
    return folder


@pytest.fixture
def policy(own_config):
    """The example policy with an entry for `echo`, and how to change it."""
    def write(**changes):
        data = llm.load_yaml((own_config / "profile.yaml").read_text(encoding="utf-8"))
        pol = data["policy"]
        pol["models"]["echo"], pol["max_tokens"]["echo"] = MODEL, 100
        pol.update(changes)
        (own_config / "profile.yaml").write_text(json.dumps(data), encoding="utf-8")   # JSON is YAML
    write()
    return write


@pytest.fixture
def recorded(monkeypatch, tmp_path, prompts, policy):
    """Record a reply for the echo prompt as filled with who=Robin and the given word; returns the writer."""
    root = tmp_path / "replies"
    monkeypatch.setattr(llm, "REPLAY_DIR", root)

    def write(word="hello", text='{"said": "hello"}', **more):
        filled = f"Repeat for Robin.\n{llm.CACHE_MARK}\nSay: {word}\n"
        path = llm.recording_path(root, "echo", MODEL, filled)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"model": MODEL, "text": text, "stop_reason": "end_turn", "tokens_in": 30,
                                    "tokens_out": 5, **more}), encoding="utf-8")
        return path
    return write


def ask(conn, job_id=None, word="hello"):
    return llm.call("echo", conn=conn, job_id=job_id, reply=Echo, who="Robin", word=word)


def running_job(conn, kind="triage_posting"):
    jobs.enqueue(conn, kind, {"posting_id": 1})
    return jobs.claim(conn)["id"]


def test_the_notes_block_is_not_sent_and_is_still_hashed(prompts):
    raw, body = llm.load("echo")
    assert "notes for people" in raw and "notes for people" not in body
    (prompts / "echo.md").write_text(raw.replace("notes for people", "notes, edited"), encoding="utf-8")
    edited, same_body = llm.load("echo")
    assert same_body == body and llm.prompt_hash(edited) != llm.prompt_hash(raw)


def test_a_prompt_is_a_file_with_a_plain_name(prompts):
    with pytest.raises(ValueError, match="no prompt"):
        llm.load("missing")
    with pytest.raises(ValueError, match="no prompt"):
        llm.load("../echo")


def test_fill_refuses_a_missing_field_and_a_field_nobody_asked_for(prompts):
    body = llm.load("echo")[1]
    assert llm.fill(body, {"who": "Robin", "word": "{who} <!-- cache -->"})[1] == "Say: {who} <!-- cache -->\n"
    with pytest.raises(KeyError, match="word"):
        llm.fill(body, {"who": "Robin"})
    with pytest.raises(ValueError, match="doesn't name"):
        llm.fill(body, {"who": "Robin", "word": "x", "score": 7})


def test_only_the_part_above_the_mark_is_cached():
    blocks = llm.content(["fixed", "changing"], ttl="1h")
    assert blocks[0]["cache_control"] == {"type": "ephemeral", "ttl": "1h"} and "cache_control" not in blocks[1]
    assert llm.content(["all of it"]) == [{"type": "text", "text": "all of it"}]


def test_a_replayed_call_validates_and_writes_its_row(conn, recorded):
    recorded()
    reply = ask(conn)
    assert reply.fields == {"said": "hello"} and reply.model == MODEL
    row = dict(conn.execute("SELECT * FROM llm_call").fetchone())
    assert row["id"] == reply.llm_call_id and row["prompt"] == "echo" and row["prompt_hash"] == reply.prompt_hash
    assert (row["tokens_in"], row["tokens_out"], row["cache_read_tokens"]) == (30, 5, 0)
    assert len(row["input_hash"]) == 16


def test_a_recording_answers_exactly_one_filled_prompt(conn, recorded):
    recorded(word="hello")
    with pytest.raises(LookupError, match="no recording"):
        ask(conn, word="goodbye")
    assert conn.execute("SELECT count(*) FROM llm_call").fetchone()[0] == 0


def test_a_recording_made_by_another_model_is_refused(conn, recorded):
    path = recorded()
    path.write_text(path.read_text(encoding="utf-8").replace(MODEL, "some-other-model"), encoding="utf-8")
    with pytest.raises(ValueError, match="was recorded with"):
        ask(conn)


def test_a_reply_that_fails_its_schema_is_an_error_after_its_row(conn, recorded):
    recorded(text='Here you go: {"said": 7}')
    with pytest.raises(ValueError):
        ask(conn)
    assert conn.execute("SELECT count(*) FROM llm_call").fetchone()[0] == 1     # the call happened: it is on record


def test_json_is_read_from_a_fence_or_from_the_braces():
    assert llm.extract_json('Sure.\n```json\n{"a": 1}\n```\nDone.') == {"a": 1}
    assert llm.extract_json('prefix {"a": {"b": 2}} suffix') == {"a": {"b": 2}}
    for text in ("I can't help with that.", "[1, 2]", "{not json}"):
        with pytest.raises(llm.InvalidReply):
            llm.extract_json(text)


def test_a_reply_cut_off_at_the_limit_parks_its_job(conn, recorded):
    recorded(stop_reason="max_tokens")
    with pytest.raises(jobs.NeedsInput) as e:
        ask(conn, running_job(conn))
    assert e.value.reason == "max_tokens" and e.value.detail["max_tokens"] == 100


def test_the_token_ceiling_parks_before_the_call(conn, recorded, policy):
    recorded()
    policy(token_ceiling={"triage_posting": 130, "check_evidence": 1, "poll_all": 1})
    job_id = running_job(conn)
    ask(conn, job_id)                                              # 35 tokens spent, 100 more would pass 130
    with pytest.raises(jobs.NeedsInput) as e:
        ask(conn, job_id)
    assert e.value.reason == "token_ceiling" and e.value.detail == {"prompt": "echo", "spent": 35, "ceiling": 130}
    assert conn.execute("SELECT count(*) FROM llm_call").fetchone()[0] == 1


def test_the_fetch_lane_makes_no_model_call(conn, recorded, monkeypatch):
    recorded()
    monkeypatch.setattr(jobs, "LANE", jobs.FETCH)
    with pytest.raises(jobs.FetchLaneCall):
        ask(conn)


def test_no_transaction_stays_open_across_a_call(conn, recorded):
    recorded()
    with pytest.raises(RuntimeError, match="no transaction"):
        with db.transaction(conn):
            ask(conn)


def test_a_live_call_without_a_key_is_refused_before_anything_is_sent(conn, prompts, policy):
    llm.client.cache_clear()
    with pytest.raises(RuntimeError, match="is not set"):
        ask(conn)


def test_the_example_policy_is_complete_and_a_broken_one_says_how():
    assert llm.knob_errors(llm.policy()) == []
    errors = llm.knob_errors({"empty_streak_alarm": True, "models": {"triage": 3}, "max_tokens": {},
                              "token_ceiling": {}, "effort": {"triage": "extreme"}, "cache_ttl": {}})
    assert "policy has no yoe_flag_threshold" in errors and "policy has no evidence_check" in errors
    assert "policy.empty_streak_alarm is True, not int" in errors
    assert "policy.models.triage is 3, not str" in errors
    assert "policy.models has no entry for 'evidence_check'" in errors
    assert "policy.token_ceiling has no entry for 'triage_posting'" in errors
    assert "policy.effort.triage is 'extreme', not one of low, medium, high, xhigh, max" in errors


def test_a_missing_knob_has_no_default():
    with pytest.raises(KeyError, match="policy.models has no entry for 'summary'"):
        llm.knob(llm.policy(), "models", "summary")
