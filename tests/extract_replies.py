"""
Requirement extraction's model replies for tests (build 7.5): hand-written recordings, made per call by a script.

`scripted(monkeypatch, root, answer)` points llm.py's replay at `root` under the extraction test profile (which holds the
extraction lines), and before each replayed call writes the recording it will read, from `answer(prompt, keys, texts,
filled, n)`: `keys` the asked keys in the order the call lists them, `texts` each key's text as the prompt shows it,
`n` the call's number for that prompt. It returns the reply's dict. Every recording is marked "scripted": no reply here
came from a model; llm.call reads it as any recording, so logging, schema check and validation are the real ones.
"""

import json
import re
from pathlib import Path

from jobagent import llm

ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / "tests" / "fixtures" / "profile_policy_extract.yaml"
FILLED: list[tuple[str, str]] = []                  # (prompt, filled prompt) of every call replayed, in order
REAL = llm.recording_path                            # the real one, so scripting twice in a test never wraps a wrapper


def asked(filled: str) -> tuple[list[str], dict]:
    """(the keys a filled extraction prompt asks, in its order; each key's text, `L3: text` or `I2: text` lines)."""
    m = re.search(r"in this order: (.*)$", filled, re.M)
    keys = [k.strip() for k in m[1].split(",")] if m else []
    texts = {k: re.sub(r"^\[(?:required|preferred)\] ", "", v) for k, v in re.findall(r"^([LI]\d+): (.*)$", filled, re.M)}
    return keys, texts                                    # an item's [section] tag (Nov 8) is no part of its text


def scripted(monkeypatch, root: Path, answer, policy: Path = POLICY) -> dict:
    monkeypatch.setattr(llm, "REPLAY_DIR", Path(root))
    monkeypatch.setattr(llm, "PROFILE_PATH", policy)
    real, counts = REAL, {}
    FILLED.clear()

    def path(where, prompt, model, filled, effort=None, thinking=None):
        FILLED.append((prompt, filled))
        p = real(where, prompt, model, filled, effort, thinking)
        if not p.is_file():
            counts[prompt] = counts.get(prompt, 0) + 1
            keys, texts = asked(filled)
            reply = answer(prompt, keys, texts, filled, counts[prompt])
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps({"model": model, "scripted": True, "text": json.dumps(reply), "stop_reason": "end_turn",
                                     "tokens_in": 1000, "tokens_out": 200}), encoding="utf-8")
        return p

    monkeypatch.setattr(llm, "recording_path", path)
    return counts


def line(key: str, role: str, section: str = "none", quote: str = "", question: str = "") -> dict:
    return {"key": key, "role": role, "section": section, "section_quote": quote, "question": question, "reason": "scripted"}


def steady(roles: dict, *, types: dict | None = None, core: dict | None = None, pieces: dict | None = None):
    """A reader giving every line its role from `roles` ({text: (role, section, quote)}, `text` otherwise) on every vote,
    every item its type ({text: type}, technical otherwise) and core ({text: bool}, False otherwise), and every split the
    pieces in `pieces` ({line: [pieces]}, none otherwise)."""
    def answer(prompt, keys, texts, filled, n):
        if prompt in ("requirement_lines", "requirement_lines_check"):
            out = []
            for k in keys:
                role, section, quote = roles.get(texts.get(k, ""), ("text", "none", ""))
                row = line(k, role, section, quote)
                if prompt == "requirement_lines_check":
                    row.pop("question")
                out.append(row)
            return {"items": out}
        if prompt in ("requirement_items", "requirement_core_check"):
            out = []
            for k in keys:
                text = re.sub(r" \((?:under|alternatives): .*$", "", texts.get(k, ""))
                row = {"key": k, "core": (core or {}).get(text, False), "core_reason": "scripted"}
                if prompt == "requirement_items":
                    row["type"] = (types or {}).get(text, "technical")
                out.append(row)
            return {"items": out}
        if prompt == "requirement_split":
            text = filled.split("The line:\n\n", 1)[1].split("\n\n", 1)[0].strip()
            return {"items": [{"text": p} for p in (pieces or {}).get(text, [])]}
        raise AssertionError(prompt)
    return answer
