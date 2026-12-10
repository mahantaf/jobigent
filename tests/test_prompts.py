"""The prompts as files (design, §3): each asks for extraction and never for a score, each has notes for people that
are never sent, and each puts what repeats above its cache mark."""

import re

import pytest

from jobagent import llm
from jobagent.agents import triage

NAMES = sorted(p.stem for p in llm.PROMPTS.glob("*.md"))


def test_the_prompts_this_release_ships():
    assert NAMES == ["evidence_check", "triage"] == sorted(llm.PROMPT_NAMES)


@pytest.mark.parametrize("name", NAMES)
def test_a_prompt_has_notes_a_cache_mark_and_no_request_for_a_score(name):
    raw, body = llm.load(name)
    assert raw.startswith("<!--") and not body.startswith("<!--")
    above, below = llm.MARK_LINE.split(body)
    assert "{candidate_block}" in above and "{jd}" in below        # the block is paid for once a run of postings
    assert "Do not return a numeric score" in body
    assert not re.search(r"rate|out of 10|1-10|\bscore\b(?! is computed)", body.replace("numeric score", ""), re.I)


def test_the_output_block_names_exactly_the_fields_the_reply_model_reads():
    body = llm.load("triage")[1]
    asked = set(re.findall(r'^  "(\w+)":', body, re.M))
    assert asked == set(triage.TriageReply.model_fields)
    asked = set(re.findall(r'^  "(\w+)":', llm.load("evidence_check")[1], re.M))
    assert asked == set(triage.CheckReply.model_fields)


def test_the_triage_prompt_fills_with_the_fields_the_agent_passes():
    parts = llm.fill(llm.load("triage")[1], {"candidate_block": triage.candidate_block(), "company": "Kestrel Yard",
                                             "title": "Backend Engineer", "location": "", "jd": "Python."})
    assert len(parts) == 2 and "Robin Vale" in parts[0] and parts[1].startswith("## Posting\nCompany: Kestrel Yard")
