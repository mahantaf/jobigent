"""
The story bank: Robin's own stories, reasons and closing paragraphs, read from
config/stories.yaml. Implements docs/architecture.md §2.7 (The story bank).

left out of the public code: the working candidate's own material
"""

import re
from pathlib import Path
from typing import NamedTuple

from jobagent.verify import ledger as ledger_check
from jobagent.verify import voice
from jobagent.yamlio import load_yaml

ROOT = Path(__file__).resolve().parents[2]
STORIES = ROOT / "config" / "stories.yaml"
CLAIMS = ROOT / "config" / "claims.yaml"
LISTS = {                                           # each list, in the file's order, and the keys each entry holds
    "stories": ("id", "name", "projects", "text"),
    "reasons": ("id", "question", "text"),
    "closings": ("id", "text"),
}
LONG_DASH = "—"                                      # rule 4: never in any text the pipeline sends


def _read(path) -> dict:
    return load_yaml(Path(path).read_text(encoding="utf-8")) or {}


def load(path: str | Path = STORIES, claims: str | Path | dict = CLAIMS) -> tuple[list, list, list]:
    """The story bank's (stories, reasons, closings). `claims` is the ledger, or its path. Raises ValueError on a
    missing list, an entry without exactly its keys, a duplicate id anywhere in the file, a story project the ledger
    doesn't have, an empty text or a long dash in any text (§2.7, The story bank)."""
    data = _read(path)
    ledger = claims if isinstance(claims, dict) else _read(claims)
    projects = {p["id"] for p in ledger.get("projects") or []}
    seen, out = set(), []
    for name, keys in LISTS.items():
        entries = data.get(name)
        if not isinstance(entries, list) or not entries:
            raise ValueError(f"{path}: no {name} list")
        for i, entry in enumerate(entries, 1):
            if not isinstance(entry, dict) or set(entry) != set(keys):
                raise ValueError(f"{path}: {name} entry {i} must hold {', '.join(keys)}, nothing else")
            eid = entry["id"]
            if type(eid) is not str or not eid:
                raise ValueError(f"{path}: {name} entry {i} needs an id, a non-empty string")
            if eid in seen:
                raise ValueError(f"{path}: id {eid!r} is used twice")
            seen.add(eid)
            text = entry["text"]
            if type(text) is not str or not text.strip():
                raise ValueError(f"{path}: {eid} has an empty text")
            if LONG_DASH in text:
                raise ValueError(f"{path}: {eid} holds a long dash (rule 4)")
            if name == "stories":
                if not isinstance(entry["projects"], list) or not entry["projects"]:
                    raise ValueError(f"{path}: story {eid} needs projects, a list of ledger project IDs")
                unknown = [p for p in entry["projects"] if p not in projects]
                if unknown:
                    raise ValueError(f"{path}: story {eid} names projects the ledger doesn't have: {', '.join(map(str, unknown))}")
        out.append(entries)
    return tuple(out)


def flat(sentence: str) -> str:
    """A sentence with its whitespace made one: two sentences are the same, whitespace aside, when their flat forms are
    equal (§2.7, The form questions)."""
    return " ".join(sentence.split())


class Pair(NamedTuple):
    """Two sentences of the bank that say nearly the same thing, flat, and which to keep: `first` wherever either fits,

left out of the public code: the working candidate's own material
"""
    first: str
    second: str
    keep: str | None = None


KEEPS = ("first",)                                   # what a pair's `keep` may name (issue 357)


def pairs(path: str | Path = STORIES, entries: list[dict] | None = None) -> list[Pair]:
    """The file's `pairs`, each two sentences of the bank that say nearly the same thing, as Pairs; [] when it lists
    none. A pair is a list of two sentences, or `{sentences: [first, second], keep: first}` (issue 357). `entries` is
    every story, reason and closing, load's three lists together, else read from `path`. Raises ValueError on a pair
    that isn't two different strings, each a whole sentence of a text in the bank, whitespace aside, or on a `keep`
    other than `first` (§2.7, The story bank)."""
    data = _read(path)
    listed = data.get("pairs")
    if listed is None:
        return []
    if not isinstance(listed, list):
        raise ValueError(f"{path}: pairs must be a list")
    if entries is None:
        entries = [e for group in load(path) for e in group]
    known = {flat(s) for e in entries for s in split(e["text"])}
    out = []
    for i, pair in enumerate(listed, 1):
        keep = None
        if isinstance(pair, dict):
            if set(pair) != {"sentences", "keep"}:
                raise ValueError(f"{path}: pair {i} must hold sentences and keep, nothing else")
            keep, pair = pair["keep"], pair["sentences"]
            if keep not in KEEPS:
                raise ValueError(f"{path}: pair {i}'s keep must be {' or '.join(KEEPS)}, not {keep!r}")
        if not isinstance(pair, list) or len(pair) != 2 or not all(type(s) is str for s in pair) \
                or flat(pair[0]) == flat(pair[1]):
            raise ValueError(f"{path}: pair {i} must be a list of two different sentences")
        for s in pair:
            if flat(s) not in known:
                raise ValueError(f"{path}: pair {i} holds a sentence no text in the bank has whole: {s!r}")
        out.append(Pair(flat(pair[0]), flat(pair[1]), keep))
    return out


def split(text: str) -> list[str]:
    """`text`'s sentences in order, as written, split where verify/voice.py splits: after . ! or ? and a space before
    a capital or a digit, and at a line break (§4, The voice check)."""
    return [s.strip() for s in voice.SPLIT.split(text) if s and s.strip()]


ORDINAL = re.compile(r"(?:st|nd|rd|th)\b", re.I)       # after a number: 2nd is its own number, never 2


def numbers(text: str) -> list[str]:
    """left out of the public code: the working candidate's own material"""
    out = []
    for m in ledger_check.NUM.finditer(text):
        suffix = ORDINAL.match(text, m.end())
        out.append(m[0] + suffix[0] if suffix else m[0])
    return out


def report(entries: list[dict], ledger: dict) -> list[dict]:
    """For each entry, {id, never_say, numbers}: never_say a list of {phrase, sentence}, each never-say phrase of its
    projects that a sentence of its text says (as verify/ledger.py's `said` reads it); numbers a list of {number,
    sentence}, each number in its text that no fact of its projects holds, in the fact's text or its value, at any
    audience, compared as verify/ledger.py compares a bullet's. An entry with no projects (a reason or a closing) has
    no facts, so every number in it is listed. It fails nothing (§2.7, The story bank)."""
    by_id = {p["id"]: p for p in ledger.get("projects") or []}
    out = []
    for entry in entries:
        backers = [by_id[p] for p in entry.get("projects") or [] if p in by_id]
        never = sorted({n for p in backers for n in p.get("never_say") or []})
        corpus = " ".join(f"{ledger_check.unstamped(f.get('text', ''))} {f.get('value', '')}"
                          for p in backers for f in p.get("facts") or [])
        held = {n.upper() for n in numbers(corpus)}
        said, unheld = [], []
        for sentence in split(entry["text"]):
            said += [{"phrase": n, "sentence": sentence} for n in never if ledger_check.said(n, sentence)]
            unheld += [{"number": n, "sentence": sentence} for n in numbers(sentence) if n.upper() not in held]
        out.append({"id": entry["id"], "never_say": said, "numbers": unheld})
    return out
