"""
Requirement extraction. Implements docs/architecture.md §2.6 ("Requirement extraction", build 7.5).

Robin, Nov 7: requirement extraction "is the fundamentals of the score, review, revise and verdict." Code does
bookkeeping only (sections.py): it numbers the posting's lines, builds items from the roles the model gives, checks
quotes word for word, accounts for every line and keeps IDs. Everything that reads meaning is a closed question:

  requirement_lines        every line's role and section, three votes in a seeded order each; in lean mode
                           (policy.requirement_lines_mode, issue 152) two, a third only on the lines they differ on or
                           either is unsure of, each vote listing only the lines that aren't plain text
  requirement_lines_check  the escalation model, once per posting, on every line whose votes weren't unanimous or held
                           an "unsure"; on every line when the posting has no required item; its answer decides
  requirement_split        an item_multi line split into verbatim pieces; a sentence it left uncovered asked alone
  requirement_items        each item's type, and whether it is core, with its reason, in a shuffled order
  requirement_core_check   the escalation model on every item whose three core votes split

A split vote never drops a list: with the escalation off or failed, a line any vote called a qualification heading
keeps its list, flagged. Every escalation is stored in the posting's extraction view. At most EXTRACT_CALLS calls an
extraction, escalations included (rule 8).
"""

import hashlib
import json
import random
import re
import sqlite3
from collections import Counter
from dataclasses import replace
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from jobagent import db, jobs, llm, sections

STRICT = ConfigDict(extra="allow", strict=True)
VOTES = 3                                            # each line asked three times
LEAN_VOTES = 2                                       # lean mode: two votes on every line, a third only where they differ (issue 152)
EXTRACT_CALLS = 60                                   # rule 8: one extraction's calls, escalations and re-asks included
ATTEMPTS = 2                                         # a keyed reply that misses keys is asked again once, then those keys alone
EXTRACT_CAP = "extract_cap"
TYPES = ("technical", "years", "education", "soft", "mixed", "domain", "scale", "track_record", "logistics", "mission")
NOT_SCORED = ("logistics", "mission")                # stored, listed as not scored, never in the review's list (Robin, Nov 7)
QUALIFICATION_HEADINGS = ("heading_required", "heading_preferred")
UNPARSED = (llm.InvalidReply, ValidationError)
# The qualification headings the prompts' examples use (requirement_lines' three variants and requirement_lines_check):
# the eval's "in examples" group compares each key heading with these, normalized and whole (build 7.5).
EXAMPLE_HEADINGS = ("left out of the public code: the working candidate's own material", "You might excel if you:",
                    "We'd love to hear from you if most of the following sounds like you.")

Role = Literal["heading_required", "heading_preferred", "heading_other", "item", "sub_item", "item_multi",
               "lead_in_each", "lead_in_one", "text", "unsure"]
CheckRole = Literal["heading_required", "heading_preferred", "heading_other", "item", "sub_item", "item_multi",
                    "lead_in_each", "lead_in_one", "text"]
Section = Literal["required", "preferred", "none"]


class LineAnswer(BaseModel):
    model_config = STRICT
    BRIEF: ClassVar[tuple] = ("reason",)             # left out of the brief wording: written after its answer (#133)
    key: str
    role: Role
    section: Section
    section_quote: str
    question: str
    reason: str


class LinesReply(BaseModel):
    """requirement_lines' reply: one role and section per line key (§2.6, build 7.5)."""
    model_config = STRICT
    items: list[LineAnswer] = Field(min_length=1)


class LeanLinesReply(BaseModel):
    """requirement_lines' reply in lean mode: only the lines that aren't plain text, so it may list none (issue 152)."""
    model_config = STRICT
    items: list[LineAnswer]


class CheckAnswer(BaseModel):
    model_config = STRICT
    BRIEF: ClassVar[tuple] = ("reason",)              # left out of the brief wording: written after its answer (#133)
    key: str
    role: CheckRole                                  # one hop: the escalation model never answers "unsure"
    section: Section
    section_quote: str
    reason: str


class CheckReply(BaseModel):
    """requirement_lines_check's reply: the escalation model's final role and section per line (§2.6, build 7.5)."""
    model_config = STRICT
    items: list[CheckAnswer] = Field(min_length=1)


class ItemAnswer(BaseModel):
    model_config = STRICT
    key: str
    type: Literal[TYPES]
    core_reason: str                                 # reason before answer (Robin, Nov 8)
    core: bool
    hard_minimum: bool = False                       # build 7.6: closed answers code needs for years, education and knockouts
    minimum_quote: str = ""
    years_skill: str = ""
    preferred_years: int = Field(default=0, ge=0)
    degree_floor: Literal["none", "bachelor", "master", "phd"] = "none"
    degree_quote: str = ""                           # the fix round: each field's own words, checked verbatim in the item
    in_progress_ok: bool = False
    in_progress_quote: str = ""
    floor_kind: Literal["none", "clearance"] = "none"
    clearance_quote: str = ""
    experience_kind: Literal["any", "industry", "research"] = "any"   # Robin, Nov 8: which months a years item counts
    experience_quote: str = ""


class ItemsReply(BaseModel):
    """requirement_items' reply: each item's type and core, with its reason (§2.6, build 7.5)."""
    model_config = STRICT
    items: list[ItemAnswer] = Field(min_length=1)


class CoreAnswer(BaseModel):
    model_config = STRICT
    key: str
    core: bool
    core_reason: str


class CoreReply(BaseModel):
    """requirement_core_check's reply: the escalation model's final core per item (§2.6, build 7.5)."""
    model_config = STRICT
    items: list[CoreAnswer] = Field(min_length=1)


class Piece(BaseModel):
    model_config = STRICT
    text: str
    section: Literal["required", "preferred", ""] = ""   # the fix round: a piece's own section, from its own words
    section_quote: str = ""


class SplitReply(BaseModel):
    """requirement_split's reply: verbatim pieces, none when the line asks for nothing (§2.6, build 7.5)."""
    model_config = STRICT
    items: list[Piece]


# ---------------------------------------------------------------- calls


class Calls:
    """One extraction's calls, counted against its cap (rule 8): reaching it parks the job."""

    def __init__(self, conn: sqlite3.Connection, job_id: int | None, cap: int = EXTRACT_CALLS):
        self.conn, self.job_id, self.cap, self.ids, self.made = conn, job_id, cap, [], 0
        self.unanswered: list[dict] = []

    def ask(self, prompt: str, reply, **fields) -> llm.Reply:
        if self.made >= self.cap:
            raise jobs.NeedsInput(EXTRACT_CAP, detail={"prompt": prompt, "calls": self.made, "cap": self.cap})
        self.made += 1
        got = self.send(prompt, reply, fields)
        self.ids.append(got.llm_call_id)
        return got

    def send(self, prompt: str, reply, f: dict) -> llm.Reply:
        """Each extraction prompt's call with its fields named, as every agent names them (§3, §10)."""
        conn, job_id = self.conn, self.job_id
        if prompt == "requirement_lines":
            return llm.call("requirement_lines", conn=conn, job_id=job_id, reply=reply, wording=f["wording"], lean=f.get("lean", False),
                            lines=f["lines"], order=f["order"])
        if prompt == "requirement_lines_check":
            return llm.call("requirement_lines_check", conn=conn, job_id=job_id, reply=reply, lines=f["lines"], cases=f["cases"],
                            order=f["order"])
        if prompt == "requirement_items":
            return llm.call("requirement_items", conn=conn, job_id=job_id, reply=reply, posting=f["posting"], items=f["items"],
                            order=f["order"])
        if prompt == "requirement_core_check":
            return llm.call("requirement_core_check", conn=conn, job_id=job_id, reply=reply, posting=f["posting"], cases=f["cases"],
                            order=f["order"])
        if prompt == "requirement_split":
            return llm.call("requirement_split", conn=conn, job_id=job_id, reply=reply, line=f["line"])
        raise ValueError(f"{prompt} is no extraction prompt")

    def keyed(self, prompt: str, reply, keys: list[str], **fields) -> llm.Reply:
        """A reply answering each asked key once: asked again once when it doesn't, then the keys it still misses alone
        (their `order` only); any still missing recorded unanswered and passed over. Only the cap or a lost connection
        stops an extraction. A lean call (`lean` among the fields, issue 152) accepts a reply that leaves keys out, each
        a line it reads as plain text; one naming a key twice, or a key not asked, is refused all the same. After the
        second refusal the keys it named twice are asked alone, and when it also named a key not asked, every key it
        didn't answer once: a refused reply's silence is never plain text. A key the reply asked alone leaves without
        an answer once, or a key it leaves out while naming a key not asked, is recorded unanswered, never text."""
        lean = bool(fields.get("lean"))
        got = more = None
        for _ in range(ATTEMPTS):
            try:
                got = self.ask(prompt, reply, **fields)
            except UNPARSED:
                continue
            named = [a["key"] for a in got.fields["items"]]
            if (len(set(named)) == len(named) and set(named) <= set(keys)) if lean else sorted(named) == sorted(keys):
                return got
        by_key: dict = {}

        def foreign(answers: list[dict], among: list[str]) -> bool:
            """Does a reply name a key it wasn't asked?"""
            return any(a["key"] not in among for a in answers)

        def keep(answers: list[dict], among: list[str]) -> set:
            """Each asked key's first answer, in lean mode only a key named once; the keys named twice."""
            count = Counter(a["key"] for a in answers)
            for a in answers:
                if a["key"] in among and not (lean and count[a["key"]] > 1):
                    by_key.setdefault(a["key"], a)
            return {k for k in among if count[k] > 1}

        twice = keep(got.fields["items"] if got else [], keys)
        if lean and got and not foreign(got.fields["items"], keys):
            missing = [k for k in keys if k in twice]
        else:                                        # full mode, no reply, or a lean reply naming a key not asked
            missing = [k for k in keys if k not in by_key]
        if missing:
            try:
                more = self.ask(prompt, reply, **{**fields, "order": ", ".join(missing)})
            except UNPARSED:
                more = None
            twice = keep(more.fields["items"] if more else [], missing)
            got = got or more
        if lean:                                     # a key a parsed reply left out is plain text, never unanswered
            untrusted = more is None or foreign(more.fields["items"], missing)
            lost = [k for k in missing if k not in by_key and (untrusted or k in twice)]
        else:
            lost = [k for k in keys if k not in by_key]
        self.unanswered += [{"prompt": prompt, "key": k} for k in lost]
        if got is None:
            return llm.Reply({"items": []}, "", "", None)
        return replace(got, fields={**got.fields, "items": [by_key[k] for k in keys if k in by_key]})


def seeded(keys: list[str], seed: str, vote: int) -> list[str]:
    """`keys` in an order fixed by `seed` and the vote, so each vote reads them differently and a rerun the same."""
    out = list(keys)
    random.Random(f"{seed}:{vote}").shuffle(out)
    return out


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


# ---------------------------------------------------------------- deciding each line


def majority(answers: list[dict]) -> dict | None:
    """The answer more than half the votes gave, as {role, section, section_quote}, or None. The section is the role's
    voters' majority; the quote any of theirs that the line holds is checked later (sections.section_of)."""
    if not answers:
        return None
    count: dict = {}
    for a in answers:
        count[(a["role"], a["section"])] = count.get((a["role"], a["section"]), 0) + 1
    (role, section), n = max(count.items(), key=lambda kv: kv[1])
    if 2 * n <= len(answers):
        return None
    quote = next((a["section_quote"] for a in answers if (a["role"], a["section"]) == (role, section) and a["section_quote"]), "")
    return {"role": role, "section": section, "section_quote": quote}


def guarded(answers: list[dict]) -> tuple[dict, list[str]]:
    """A line's answer with no escalation to decide it (§2.6: a split vote never drops a list). A unanimous line is its
    votes' answer. Otherwise: any vote calling it a qualification heading keeps it one (the most voted, required on a
    tie); else its majority when that is a role; else any vote's qualification role (the most voted), so no item is
    dropped either; else text. Flagged whenever the votes weren't unanimous."""
    if unanimous(answers):
        return majority(answers), []
    votes = [a for a in answers if a["role"] != "unsure"]

    def most(kinds):
        hits = [a for a in votes if a["role"] in kinds]
        if not hits:
            return None
        count: dict = {}
        for a in hits:
            count[a["role"]] = count.get(a["role"], 0) + 1
        role = max(sorted(count), key=lambda r: (count[r], r == "heading_required"))
        pick = next(a for a in hits if a["role"] == role)
        return {"role": role, "section": pick["section"], "section_quote": pick["section_quote"]}

    if heading := most(QUALIFICATION_HEADINGS):
        return heading, ["split_heading_kept"]
    if (m := majority(votes)) and m["role"] != "text":
        return m, ["split_majority"]
    if kept := most(sections.QUALIFYING):
        return kept, ["split_line_kept"]
    return {"role": "text", "section": "none", "section_quote": ""}, (["split_text"] if votes else ["unanswered"])


def unanimous(answers: list[dict], votes: int = VOTES) -> bool:
    return len(answers) == votes and len({(a["role"], a["section"]) for a in answers}) == 1 and answers[0]["role"] != "unsure"


def case_text(line: dict, answers: list[dict]) -> str:
    """One line for the escalation call: its text, each vote with its reason (a brief vote has none, #133), and any
    question asked."""
    votes = "; ".join(f"{a['role']} ({a['section']})"
                      + (": left out as plain text" if a.get("left_out") else f": {a['reason']}" if "reason" in a else "")
                      + (f" Question: {a['question']}" if a.get("question") else "")
                      for a in answers) or "no reader answered it"
    return f"{line['key']}: {line['text']}\n  votes: {votes}"


# ---------------------------------------------------------------- the extraction


def no_section(items: list[dict], asked: set) -> list[str]:
    """The lines of qualification items left with no section, not already decided by the escalation model."""
    return sorted({k for it in items if "no_section" in it["flags"] for k in it["keys"] if k not in asked}, key=lambda k: int(k[1:]))


def default_required(items: list[dict]) -> list[dict]:
    """A qualification with no section after its escalation is required, flagged: with no cue, "required" is the default
    (build 7.5, the research)."""
    return [it if it["section"] in sections.SECTIONS else {**it, "section": "required", "flags": it["flags"] + ["no_section_default_required"]}
            for it in items]


def extract(conn: sqlite3.Connection, job_id: int | None, *, jd: str, previous: list[dict] = (), escalation: bool | None = None,
            core_votes: int | None = None, cap: int | None = None, used: set = frozenset(), lines_mode: str | None = None) -> dict:
    """One posting's requirement list (§2.6, build 7.5). Returns {items, before, view, calls, llm_call_ids, model,
    escalation_model, prompt_hash}: `items` the list after escalation, each {id, text, section, heading, lead_in, kind,
    alternatives, type, core, core_reason, flags, source}; `before` the list the line votes alone gave (the eval's first
    mode); `view` the lines, votes, final roles, escalations and flags, stored on the posting. `lines_mode`, the policy's
    requirement_lines_mode if None: full, three votes on every line, or lean (issue 152)."""
    pol = llm.policy()
    escalation = llm.requirement_escalation(pol) if escalation is None else escalation
    lean = (llm.requirement_lines_mode(pol) if lines_mode is None else lines_mode) == "lean"
    core_votes = llm.requirement_core_votes(pol) if core_votes is None else core_votes
    ls = sections.lines(jd)
    if not ls:
        raise ValueError("the posting has no text to extract requirements from (§2.6)")
    calls = Calls(conn, job_id, EXTRACT_CALLS if cap is None else cap)
    keys = [line["key"] for line in ls]
    at = {line["key"]: line for line in ls}
    block = "\n".join(f"{line['key']}: {line['text']}" for line in ls)
    seed = text_hash(block)
    view: dict = {"lines": [{"key": line["key"], "text": line["text"]} for line in ls], "votes": {k: [] for k in keys},
                  "escalations": [], "flags": [], "final": {}, "vote_variants": []}
    wordings = llm.variants("requirement_lines") or [None]
    raw = llm.load("requirement_lines")[0]

    def vote(n: int, asked: list[str]) -> None:     # each vote in its own wording and its own line order (build 7.5)
        variant = wordings[(n - 1) % len(wordings)]
        entry = {"vote": n, "variant": variant,
                 "prompt_hash": llm.variant_hash(raw, variant, lean, brief=llm.brief_wanted("requirement_lines"))}   # (#133)
        view["vote_variants"].append(entry)
        lost = len(calls.unanswered)
        got = calls.keyed("requirement_lines", LeanLinesReply if lean else LinesReply, asked, wording=variant, lines=block,
                          order=", ".join(seeded(asked, seed + "L", n)), **({"lean": True} if lean else {}))
        for a in got.fields["items"]:
            view["votes"][a["key"]].append({**{k: a[k] for k in ("role", "section", "section_quote", "question", "reason") if k in a},
                                            "vote": n, "variant": variant})
        if lean:                                     # a line the vote left out is its "text", section "none" (issue 152)
            entry["listed"] = [a["key"] for a in got.fields["items"]]
            unanswered = {u["key"] for u in calls.unanswered[lost:]}
            for k in asked:
                if k not in entry["listed"] and k not in unanswered:
                    view["votes"][k].append({"role": "text", "section": "none", "section_quote": "", "question": "", "reason": "",
                                             "vote": n, "variant": variant, "left_out": True})

    third: list[str] = []
    if lean:                                         # two votes; a third, wording 3, only where they differ or either is unsure
        view["lines_mode"] = "lean"
        for n in range(1, LEAN_VOTES + 1):
            vote(n, keys)
        third = [k for k in keys if not unanimous(view["votes"][k], LEAN_VOTES)]
        view["third"] = third
        if third:
            vote(LEAN_VOTES + 1, third)
    else:
        for n in range(1, VOTES + 1):
            vote(n, keys)

    def decided(k: str) -> bool:
        """Unanimous over three votes, or in lean mode two agreeing votes no third was asked for."""
        return unanimous(view["votes"][k]) or (lean and k not in third)

    # Before escalation: each line's majority, guarded so no list is dropped.
    before_final, flags_of = {}, {}
    for k in keys:
        before_final[k], flags_of[k] = (majority(view["votes"][k]), []) if decided(k) else guarded(view["votes"][k])
    split = [k for k in keys if not decided(k)]
    final = dict(before_final)
    escalated: set = set()

    def escalate(asked: list[str], why: str) -> None:
        cases = "\n".join(case_text(at[k], view["votes"][k]) for k in asked)
        try:
            got = calls.keyed("requirement_lines_check", CheckReply, asked, lines=block, cases=cases, order=", ".join(asked))
        except UNPARSED:
            got = None
        answered = {a["key"]: a for a in (got.fields["items"] if got else [])}
        for k in asked:
            a = answered.get(k)
            view["escalations"].append({"kind": "line", "why": why, "key": k, "text": at[k]["text"], "votes": view["votes"][k],
                                        "questions": [v["question"] for v in view["votes"][k] if v.get("question")],
                                        "answer": None if a is None else {x: a[x] for x in ("role", "section", "section_quote")},
                                        "reason": None if a is None else a.get("reason") or None})
            if a is not None:
                final[k] = {x: a[x] for x in ("role", "section", "section_quote")}
                flags_of[k] = []
                escalated.add(k)
            else:
                flags_of[k] = sorted(set(flags_of[k]) | {"escalation_failed"})

    if escalation and split:
        escalate(split, "split")
    items = sections.build(ls, final)
    if escalation and not any(it["section"] == "required" for it in items):   # no required item: every line, once
        escalate(keys, "no_required")
        items = sections.build(ls, final)
    if not any(it["section"] == "required" for it in items):
        view["flags"].append("no_required")
    if escalation and (unsectioned := no_section(items, escalated)):   # a qualification line with no section: its section asked
        escalate(unsectioned, "no_section")
        items = sections.build(ls, final)

    splits: dict = {}
    items = default_required(expand(calls, items, at, splits, view))
    before = default_required(expand(calls, sections.build(ls, before_final), at, splits, view, record=False))
    check = sections.complete(ls, final, items)
    if check["missing"] or check["twice"]:
        view["flags"].append({"incomplete": check})
    for k in keys:
        if flags_of[k]:
            view["flags"].append({"line": k, "flags": flags_of[k]})
    view["final"] = final

    items = judge_items(calls, items, jd, core_votes, escalation, view)
    items = sections.assign_ids(items, list(previous), used)
    view["unanswered"] = calls.unanswered
    model = llm.knob(pol, "models", "requirement_lines")
    hashed = {p: llm.variant_hash(llm.load(p)[0], None, brief=p in llm.BRIEF_PROMPTS and llm.brief_wanted(p, pol))
              for p in llm.EXTRACT_PROMPTS}                  # a brief wording's hash apart (#133)
    if lean:                                         # a lean list's hash differs from a full one's; a full one's stays as it was
        hashed["requirement_lines_mode"] = "lean"
    phash = hashlib.sha256(json.dumps(hashed, sort_keys=True).encode()).hexdigest()[:12]
    return {"items": items, "before": [{k: it[k] for k in ("text", "section", "heading", "lead_in", "kind", "alternatives")} for it in before],
            "view": view, "calls": calls.made, "llm_call_ids": calls.ids, "model": model,
            "escalation_model": llm.knob(pol, "models", "requirement_lines_check"), "prompt_hash": phash}


def expand(calls: Calls, items: list[dict], at: dict, splits: dict, view: dict, record: bool = True) -> list[dict]:
    """Each item_multi placeholder replaced by its verbatim pieces (requirement_split), every piece checked word for
    word in its line; a sentence of the line no piece covers asked alone, then flagged (§2.6). `splits` caches each
    line's split, so the list before escalation reuses it."""
    out = []
    for it in items:
        if not it.get("multi"):
            out.append(it)
            continue
        key = it["keys"][0]
        line = at[key]["text"]
        if key not in splits:
            splits[key] = split_line(calls, line)
        pieces, flags, answers = splits[key]
        if record:
            view.setdefault("splits", {})[key] = {"pieces": pieces, "flags": flags, "answers": answers}
        if not pieces:                               # the split found nothing: the line stays one item, flagged
            out.append({**{k: v for k, v in it.items() if k != "multi"}, "flags": it["flags"] + flags + ["split_empty"]})
            continue
        for n, piece in enumerate(pieces):
            # A piece whose own words make it wholly optional takes preferred, its quote verified in the piece as for a
            # line, the line's section the base (the fix round: 6761's "… is a plus." sentence).
            answer = answers.get(piece) or {}
            section, own_flags = (sections.section_of({"text": piece}, answer, it["section"])
                                  if it.get("section") in sections.SECTIONS else (it.get("section"), []))
            if not (answer.get("section_quote") or "").strip():   # no quote, nothing failed to verify: no flag
                own_flags = [f for f in own_flags if f != "section_quote_unverified"]
            out.append({**{k: v for k, v in it.items() if k != "multi"}, "text": piece, "keys": it["keys"] if n == 0 else [],
                        "section": section, "flags": it["flags"] + flags + own_flags, "source": "split"})
    return out


def split_line(calls: Calls, line: str) -> tuple[list[str], list[str], dict]:
    """A line's verbatim pieces, flags, and each piece's own section answer ({piece: {section, section_quote}}): pieces not
    in the line dropped and flagged; each sentence no piece covers asked alone, its pieces kept when verbatim, else
    flagged. A reply stopped at its length is one that can't be read (issue 2322): the whole line's asks nothing more, so
    the line stays one item, and a sentence's leaves that sentence flagged. Every other stop parks the job."""
    flags: list[str] = []
    answers: dict = {}
    cut = False                                      # the last reply was stopped at its length

    def ask(text: str) -> list[str]:
        nonlocal cut
        try:
            got = calls.ask("requirement_split", SplitReply, line=text)
        except UNPARSED:
            flags.append("split_unparsed")
            return []
        except jobs.NeedsInput as stop:
            if stop.reason != "max_tokens":          # a cap, the budget, a refusal: the job parks
                raise
            cut = True
            flags.append("split_unparsed")
            return []
        kept = [p["text"] for p in got.fields["items"] if sections.verbatim(p["text"], text)]
        for p in got.fields["items"]:
            if p["text"] in kept and p.get("section"):
                answers.setdefault(p["text"], {"section": p["section"], "section_quote": p.get("section_quote") or ""})
        if len(kept) < len(got.fields["items"]):
            flags.append("piece_not_verbatim")
        return kept

    pieces = ask(line)
    if cut:
        return pieces, flags, answers
    for sentence in sections.sentences(line):
        if not sections.covered(sentence, pieces):
            more = ask(sentence)
            if more:
                pieces += [p for p in more if p not in pieces]
            else:
                flags.append("sentence_uncovered")
    return pieces, flags, answers


def judge_items(calls: Calls, items: list[dict], jd: str, core_votes: int, escalation: bool, view: dict) -> list[dict]:
    """Each item's type and core, asked in a shuffled order, core `core_votes` times (1 or 3), a split core escalated once
    (§2.6). An item no reply answered keeps type None, flagged."""
    if not items:
        return items
    keys = [f"I{n}" for n in range(1, len(items) + 1)]
    listing = "\n".join(f"{k}: [{it.get('section') or 'required'}] {it['text']}" + (f" (under: {it['lead_in']})" if it.get("lead_in") else "")
                        + (f" (alternatives: {'; '.join(it['alternatives'])})" if it.get("alternatives") else "")
                        for k, it in zip(keys, items))
    seed = text_hash(listing)
    answers: dict = {k: [] for k in keys}
    for vote in range(1, core_votes + 1):
        got = calls.keyed("requirement_items", ItemsReply, keys, posting=jd, items=listing, order=", ".join(seeded(keys, seed + "I", vote)))
        for a in got.fields["items"]:
            answers[a["key"]].append(a)
    view["core_votes"] = {k: [{"core": a["core"], "reason": a["core_reason"]} for a in v] for k, v in answers.items()}
    split = [k for k in keys if core_votes > 1 and len({a["core"] for a in answers[k]}) > 1]
    decided: dict = {}
    if escalation and split:
        cases = "\n".join(f"{k}: [{items[keys.index(k)].get('section') or 'required'}] {items[keys.index(k)]['text']}\n  votes: " + "; ".join(f"{a['core']}: {a['core_reason']}" for a in answers[k])
                          for k in split)
        try:
            got = calls.keyed("requirement_core_check", CoreReply, split, posting=jd, cases=cases, order=", ".join(split))
            decided = {a["key"]: a for a in got.fields["items"]}
        except UNPARSED:
            decided = {}
        for k in split:
            a = decided.get(k)
            view["escalations"].append({"kind": "core", "why": "split", "key": k, "text": items[keys.index(k)]["text"],
                                        "votes": view["core_votes"][k], "questions": [],
                                        "answer": None if a is None else {"core": a["core"]}, "reason": None if a is None else a["core_reason"]})
    out = []
    for k, it in zip(keys, items):
        got = answers[k]
        if not got:
            out.append({**it, "type": None, "core": None, "core_reason": "", "flags": it["flags"] + ["type_unanswered"]})
            continue
        types = [a["type"] for a in got]
        kind = max(sorted(set(types)), key=types.count)
        if k in decided:
            core, reason = decided[k]["core"], decided[k]["core_reason"]
        else:
            cores = [a["core"] for a in got]
            core = cores.count(True) * 2 > len(cores)
            reason = next(a["core_reason"] for a in got if a["core"] == core)
        closed, closed_flags = closed_answers(got[0], it)
        never = core and it.get("section") != "required"   # a preferred item is never core (Robin, Nov 8), whatever the votes
        out.append({**it, "type": kind, "core": False if never else core, "core_reason": reason, **closed,
                    "flags": it["flags"] + (["core_split"] if k in split and k not in decided else []) + closed_flags
                    + (["preferred_never_core"] if never else [])})
    return out


# The words that name each degree level and a clearance: a finite vocabulary a field's quote must hold (the fix round).
DEGREE_WORDS = {"bachelor": r"bachelor|\bB\.?[AS]c?\b|undergraduate", "master": r"master|\bM\.?S\.?c?\b|\bM\.?Eng\b",
                "phd": r"ph\.?\s?d|doctora"}
CLEARANCE_WORDS = r"clearance|\bTS/SCI\b|top secret|\bsecret\b"
# The words an experience kind's quote must hold (the fix round of 0122): a quote that says no kind reads "any".
EXPERIENCE_WORDS = {"industry": r"\bindustry\b|\bprofessional|\bcommercial|\bproduction\b|\bfull-time\b",
                    "research": r"\bresearch"}


def review_score_words(text: str) -> list[str]:
    from jobagent.verify import review_score
    return review_score.words(text or "")


def closed_answers(a: dict, item: dict) -> tuple[dict, list[str]]:
    """The items call's closed answers for years, education and knockouts (build 7.6), each verified in the item's own
    words (the fix round): a hard minimum needs its quote in the item; a years skill must be the item's words; a
    preferred number must stand alone in it; a degree floor needs its quote in the item, naming that degree; a degree
    in progress needs its quote in the item; a clearance floor needs its quote in the item, naming a clearance. A field
    whose words fail is dropped and flagged, never kept, and its check reads unread: a failed years skill never turns
    the item into general years (`years_skill_unverified` stays on the item for the years check and the knockouts).
    With a hard minimum, the degree quote must overlap or share a clause with the minimum's quote ("Bachelor's degree
    required; PhD preferred" never makes PhD the floor); an in-progress quote must hold words beyond the degree quote."""
    text = " ".join(x for x in (item.get("lead_in"), item.get("text"), *(item.get("alternatives") or [])) if x)
    flags = []
    held = lambda quote: sections.verbatim(quote or "", text)
    hard = bool(a.get("hard_minimum"))
    quote = a.get("minimum_quote") or ""
    if hard and not held(quote):
        hard, quote = False, ""
        flags.append("minimum_quote_unverified")
    skill = (a.get("years_skill") or "").strip()
    if skill and not held(skill):
        skill = ""
        flags.append("years_skill_unverified")
    preferred = a.get("preferred_years") or 0
    if preferred and not re.search(rf"(?<!\d){preferred}(?!\d)", text):
        preferred = 0
        flags.append("preferred_years_unverified")
    floor, degree_quote = a.get("degree_floor") or "none", a.get("degree_quote") or ""
    if floor != "none" and not (held(degree_quote) and re.search(DEGREE_WORDS[floor], degree_quote, re.I)):
        floor, degree_quote = "none", ""
        flags.append("degree_floor_unverified")
    if floor != "none" and hard and not sections.same_clause(degree_quote, quote, text):
        floor, degree_quote = "none", ""            # a preferred degree beside a required one is never the floor
        flags.append("degree_floor_not_minimum")
    in_progress, progress_quote = bool(a.get("in_progress_ok")), a.get("in_progress_quote") or ""
    beyond = set(review_score_words(progress_quote)) - set(review_score_words(a.get("degree_quote") or ""))
    if in_progress and not (held(progress_quote) and beyond):   # its own words, beyond the degree quote
        in_progress, progress_quote = False, ""
        flags.append("in_progress_unverified")
    kind, clearance_quote = a.get("floor_kind") or "none", a.get("clearance_quote") or ""
    if kind == "clearance" and not (held(clearance_quote) and re.search(CLEARANCE_WORDS, clearance_quote, re.I)):
        kind, clearance_quote = "none", ""
        flags.append("clearance_unverified")
    experience, experience_quote = a.get("experience_kind") or "any", a.get("experience_quote") or ""
    if experience != "any" and not (held(experience_quote) and experience in EXPERIENCE_WORDS
                                    and re.search(EXPERIENCE_WORDS[experience], experience_quote, re.I)):   # words saying its kind
        experience, experience_quote = "any", ""
        flags.append("experience_kind_unverified")
    return ({"hard_minimum": hard, "minimum_quote": quote if hard else "", "years_skill": skill, "preferred_years": preferred,
             "experience_kind": experience, "experience_quote": experience_quote if experience != "any" else "",
             "degree_floor": floor, "degree_quote": degree_quote if floor != "none" else "", "in_progress_ok": in_progress,
             "in_progress_quote": progress_quote if in_progress else "", "floor_kind": kind,
             "clearance_quote": clearance_quote if kind == "clearance" else ""}, flags)


def reverify(items: list[dict]) -> list[dict]:
    """A stored list's items with their closed fields checked again from their stored quotes, by today's rules (the fix
    round of 0122): a field that no longer verifies is dropped, its flag added once. An item stored before the closed
    fields keeps their defaults. Wherever stored items are read: calibrate-review --lists, eval-requirements --from, and
    a posting's stored list. A preferred item marked core is read as not core, flagged (Robin, Nov 8), however old."""
    out = []
    for it in items or []:
        if not isinstance(it, dict):
            out.append(it)
            continue
        if it.get("core") and it.get("section") != "required":
            it = {**it, "core": False, "flags": list(it.get("flags") or []) + [f for f in ["preferred_never_core"] if f not in (it.get("flags") or [])]}
        if not any(f in it for f in CLOSED_FIELDS):
            out.append(it)
            continue
        closed, flags = closed_answers(it, it)
        out.append({**it, **closed, "flags": list(it.get("flags") or []) + [f for f in flags if f not in (it.get("flags") or [])]})
    return out


CLOSED_FIELDS = ("hard_minimum", "minimum_quote", "years_skill", "preferred_years", "experience_kind", "experience_quote",
                 "degree_floor", "degree_quote", "in_progress_ok", "in_progress_quote", "floor_kind", "clearance_quote")


# ---------------------------------------------------------------- storage and the job


def with_ids(items: list[dict]) -> list[dict]:
    """A stored list's items with their IDs: a list stored before 7.5 has none, and its positions were its IDs."""
    return [{**it, "id": it.get("id") or f"R{n}"} for n, it in enumerate(items or [], 1)]


def store(conn: sqlite3.Connection, posting_id: int, result: dict) -> None:
    """The extracted list on the posting (§1, §2.6): the items with their IDs, the extraction's view, its model and the
    hash over its prompts, and the list it replaced."""
    with db.transaction(conn):
        old = db.get(conn, "posting", posting_id)
        db.update(conn, "posting", posting_id, {
            "requirement_list": result["items"], "requirement_list_source": "extractor", "requirement_list_model": result["model"],
            "requirement_list_prompt_hash": result["prompt_hash"],
            "requirement_extraction": {**result["view"], "calls": result["calls"], "escalation_model": result["escalation_model"]},
            "requirement_list_previous": old["requirement_list"] or []})


def extract_posting(conn: sqlite3.Connection, posting_id: int, job_id: int | None) -> list[dict]:
    """Extract a posting's list and store it, its previous list's IDs kept for the items that remain (§2.6)."""
    posting = db.get(conn, "posting", posting_id)
    errors = llm.extract_entry_errors(llm.policy())
    if errors:
        raise ValueError(f"policy lacks what requirement extraction needs: {', '.join(errors)} (§7)")
    result = extract(conn, job_id, jd=posting["jd_text"] or "", previous=with_ids(posting["requirement_list"]),
                     used=ids_ever(conn, posting))
    store(conn, posting_id, result)
    return result["items"]


REQUIREMENT_ID = re.compile(r'"(R\d+)"')
CITED_ID = re.compile(r'"requirement":\s*"(R\d+)"')   # a plan item's, in a stored tailor job's result


def ids_ever(conn: sqlite3.Connection, posting: dict, but_job: int | None = None) -> set:
    """Every requirement ID the posting has ever held: its current list's, its replaced list's, every ID its stored
    reviews name, and every ID its stored tailor plans cite, since a plan read from triage's rows numbers rows no list
    keeps (issue 2199), so no new item ever takes one (build 7.5). `but_job`, a job whose own plan is not counted."""
    used = {it["id"] for it in with_ids(posting["requirement_list"])} | {it["id"] for it in with_ids(posting["requirement_list_previous"])}
    for (review_,) in conn.execute("SELECT review FROM application WHERE posting_id = ?", (posting["id"],)):
        used |= set(REQUIREMENT_ID.findall(review_ or ""))
    for (result,) in conn.execute("SELECT result FROM job WHERE json_extract(payload, '$.posting_id') = ?"
                                  " AND kind IN ('tailor_resume', 'revise_resume') AND id IS NOT ?", (posting["id"], but_job)):
        used |= set(CITED_ID.findall(result or ""))
    return used


def scored(items: list[dict]) -> list[dict]:
    """The items the review reads: every item but a logistics or mission one, which are stored and listed as not scored
    (Robin, Nov 7), each with its stored ID."""
    return [it for it in with_ids(items) if it.get("type") not in NOT_SCORED]


def not_scored(items: list[dict]) -> list[dict]:
    return [it for it in with_ids(items) if it.get("type") in NOT_SCORED]
