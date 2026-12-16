"""
The v2 review's model replies for tests (build 7.3): hand-written recordings, made per call by a script.

`scripted(monkeypatch, root, answer)` points llm.py's replay at `root` under the v2 test profile, and before each
replayed call writes the recording the call will read, from `answer(prompt, key, text, n)`: `key` an asked item's key
(R1, T2, L4, B3, S1), `text` the item's words as the prompt shows them, `n` the call's number for that prompt. For
review_consistency and review_fixes `key` is None and the answer is the whole list. Every recording is marked
`"scripted": true`: no reply here came from a model. llm.call then reads it as it reads any recording, so the
logging, the schema check and the validation are the real ones.
"""

import json
import re
from pathlib import Path

from jobagent import llm

ROOT = Path(__file__).resolve().parents[1]
V2_POLICY = ROOT / "tests" / "fixtures" / "profile_policy_v2.yaml"


def asked(prompt: str, filled: str) -> list[tuple[str, str]]:
    """(key, text) of every item a filled v2 prompt asks, in its order."""
    above, _, below = filled.partition(f"{llm.CACHE_MARK}\n")
    m = re.search(r"in this order: (.*)$", below, re.M)
    keys = [k.strip() for k in m[1].split(",")] if m else []
    if prompt.startswith("item_"):
        texts = dict(re.findall(r"^(\w+): (.*)$", above, re.M))
    elif prompt == "review_traits":
        texts = dict(re.findall(r"^(T\d+): (.*)$", below, re.M))
    else:
        texts = dict(re.findall(r"^(R\d+) \[\w+\] (.*)$", above, re.M))
    return [(k, texts.get(k, "")) for k in keys]


def reply_for(prompt: str, filled: str, answer, n: int) -> dict:
    if prompt == "review_consistency":
        return {"pairs": answer(prompt, None, filled, n) or []}
    if prompt == "review_fixes":
        return {"fixes": answer(prompt, None, filled, n) or []}
    return {"items": [{"key": k, **answer(prompt, k, text, n)} for k, text in asked(prompt, filled)]}


FILLED: list[tuple[str, str]] = []                  # (prompt, filled prompt) of every call replayed, in order


def scripted(monkeypatch, root: Path, answer, policy: Path = V2_POLICY) -> dict:
    """Script every v2 call into `root`; returns the per-prompt counts of recordings written as they grow, and keeps
    every filled prompt replayed in FILLED."""
    monkeypatch.setattr(llm, "REPLAY_DIR", Path(root))
    monkeypatch.setattr(llm, "PROFILE_PATH", policy)
    real, counts = llm.recording_path, {}
    FILLED.clear()

    def path(where, prompt, model, filled, effort=None, thinking=None):
        FILLED.append((prompt, filled))
        p = real(where, prompt, model, filled, effort, thinking)
        if not p.is_file():
            counts[prompt] = counts.get(prompt, 0) + 1
            reply = reply_for(prompt, filled, answer, counts[prompt])
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps({"model": model, "scripted": True, "text": json.dumps(reply), "stop_reason": "end_turn",
                                     "tokens_in": 1000, "tokens_out": 200}), encoding="utf-8")
        return p

    monkeypatch.setattr(llm, "recording_path", path)
    return counts
