"""The fixture set of replies that break a paid run (issue 1300; docs/architecture.md §3, Replies that break):
tests/fixtures/broken_replies/*.json read, and a template filled for one test's model and reply. Shared by
tests/test_llm_breaks.py and tests/test_bench_whole_breaks.py."""

import json
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "broken_replies"


def load(api: str | None = None) -> list[dict]:
    """Every fixture, or those of one api (claude, gateway), by name."""
    out = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(FIXTURES.glob("*.json"))]
    return [c for c in out if api is None or c["api"] == api]


def filled(got, *, model: str, reply: str):
    """The fixture's recording with {model} the test's model, {reply} the valid reply's JSON and {cut} its first 40
    characters, in every string it holds."""
    if isinstance(got, dict):
        return {k: filled(v, model=model, reply=reply) for k, v in got.items()}
    if isinstance(got, list):
        return [filled(v, model=model, reply=reply) for v in got]
    if isinstance(got, str):
        return got.replace("{model}", model).replace("{reply}", reply).replace("{cut}", reply[:40])
    return got


def reply_of(got: dict) -> str:
    """The reply's text in a valid recording: Claude's `text`, or the gateway's first message's content."""
    if "text" in got:
        return got["text"]
    return got["body"]["choices"][0]["message"]["content"]
