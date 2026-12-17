#!/usr/bin/env python3
"""
reply_fixture.py: a reply that broke a paid run, made a test (issue 1300; docs/architecture.md §3, Replies that break).
Standard library only; reads one file a paid bench run kept in its replies/ folder (llm.keep_reply) and writes one
fixture of tests/fixtures/broken_replies/, which tests/test_llm_breaks.py runs through llm.call or llm.outside at once,
and, made a template, tests/test_bench_whole_breaks.py puts at every step of an item.

    python tools/reply_fixture.py out/bench/<label>/replies/write_text/0007-<key>.json --name opus-letter-trailing \\
        --expect parsed --about "Dec 14: a letter's JSON with a note after it" --template

--expect is what the run should do with it: `parsed`, or the reason it fails as the llm tests read it (max_tokens,
refusal, InvalidReply, rate_limited, DecideError, BadRequestError...). --template puts {reply} where the reply's JSON
object stood, so the fixture's own JSON, written for one item, can stand for any step's; without it the reply is kept
whole. The model's name becomes {model} either way. A decision call's reply (Jev's) is no fixture of this set.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "broken_replies"
FENCE = re.compile(r"```json[ \t]*\n(.*?)```", re.S)
NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
APIS = {"claude": "claude", "batch": "claude", "gateway": "gateway"}


def _text_at(got: dict) -> tuple[dict, str] | None:
    """(the dict holding the reply's text, its key), None when the reply holds no text."""
    if isinstance(got.get("text"), str):
        return got, "text"
    try:
        message = got["body"]["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        return None
    return (message, "content") if isinstance(message.get("content"), str) else None


def templated(text: str) -> str:
    """The text with its first JSON object, inside a ```json fence when there is one, replaced by {reply}. ValueError
    when it holds none."""
    if m := FENCE.search(text):
        start, chunk = m.start(1), m[1]
    else:
        start, chunk = text.find("{"), text[text.find("{"):] if "{" in text else ""
    lead = len(chunk) - len(chunk.lstrip())
    try:
        _, end = json.JSONDecoder().raw_decode(chunk, lead)
    except json.JSONDecodeError:
        raise ValueError("the reply's text holds no whole JSON object to stand for {reply}") from None
    return text[:start + lead] + "{reply}" + text[start + end:]


def _modelled(value, model: str):
    if isinstance(value, dict):
        return {k: _modelled(v, model) for k, v in value.items()}
    if isinstance(value, list):
        return [_modelled(v, model) for v in value]
    return "{model}" if value == model else value


def fixture(kept: dict, *, name: str, expect: str, about: str = "", template: bool = False) -> dict:
    """The fixture a kept reply becomes. ValueError for a reply of no api of the set, or a template with no JSON."""
    api = APIS.get(kept.get("api"))
    if api is None:
        raise ValueError(f"a {kept.get('api')} reply is no fixture of this set: only Claude's and the gateway's")
    got = _modelled(json.loads(json.dumps(kept["got"])), kept.get("model") or "")
    if template:
        at = _text_at(got)
        if at is None:
            raise ValueError("the reply holds no text to make a template of")
        holder, key = at
        holder[key] = templated(holder[key])
    return {"name": name, "api": api, "about": about or f"kept from a paid run: {kept.get('prompt')}",
            "prompt": kept.get("prompt"), "got": got, "expect": expect}


def main(argv: list[str] | None = None, out=sys.stdout) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0].strip())
    parser.add_argument("kept", help="a reply file in a paid run's replies/ folder")
    parser.add_argument("--name", required=True, help="the fixture's name: lowercase letters, digits and dashes")
    parser.add_argument("--expect", required=True, help="parsed, or the reason the run fails with it")
    parser.add_argument("--about", default="", help="one line: where it came from and what broke")
    parser.add_argument("--template", action="store_true", help="put {reply} where the reply's JSON object stood")
    parser.add_argument("--to", default=str(FIXTURES), help="the folder to write it in")
    args = parser.parse_args(argv)
    if not NAME.fullmatch(args.name) or not args.expect.strip():
        print("--name takes lowercase letters, digits and dashes, and --expect a word", file=out)
        return 1
    target = Path(args.to) / f"{args.name}.json"
    if target.exists():
        print(f"{target} exists already: choose another --name", file=out)
        return 1
    try:
        kept = json.loads(Path(args.kept).read_text(encoding="utf-8"))
        made = fixture(kept, name=args.name, expect=args.expect.strip(), about=args.about, template=args.template)
    except (OSError, ValueError, KeyError) as e:
        print(f"{args.kept}: {e}", file=out)
        return 1
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(made, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    got = made["got"]
    seen = got.get("error") or got.get("stop_reason") or got.get("status")
    print(f"{target}: a {made['api']} reply ({seen}), expected {made['expect']}; run "
          "pytest tests/test_llm_breaks.py tests/test_bench_whole_breaks.py -m '' to see it hold", file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
