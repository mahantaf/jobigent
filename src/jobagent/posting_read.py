"""The description read: what a posting's description says where its title alone cannot decide. Implements
docs/architecture.md §2.4 (The description read; issues 1694 and 1715, Fable's design of Dec 24,
docs/jev-titles/dec24/DESIGN.md sections 4 and 5) and §3 (posting_read.md).

One Claude Haiku call a posting answers three points: the years the description asks for, what the work mainly is, and
the open question: the one a block with a `read` line asks, else that of the title block that was unsure. This module
holds when each point is asked (`asked`), what the prompt is sent (`fields`), the reply's shape (`PostingRead`), the
checks on it (`verified`), the years as one number (`figure`), the one skip the read completes (`compare`, by the table
READS) and its words (`said`). It makes no call, and only `cli posting-read`, which measures it, calls it yet: `policy.title_read` and the triage job join it in the later
builds of issue 1677.

What is Python's here is exact: is a quote in the description, is a number in its quote, is the highest required number
6 or more. What the work mainly is and which side a question settles to are the model's named answers, taken as given:
no quote is read for its words, counted past one or weighed (Robin, Dec 1 and 13: "Python shouldn't decide"). A quote
not found, an empty answer or a broken reply never skips a posting.

`answers` is Jev's `{block id: probability}`; `unsure` is the block of jev_gate.md the title read leaned on, as
gate.lean gives it, or None; `reading` is gate.reads' answer, the block whose `read` line asks and the block whose
question it asks, or None. With both, `reading`'s question is the one asked, and `unsure`'s is not.
"""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict

from jobagent import gate

PROMPT = "posting_read"
LEAN = 0.50                                          # the middle: a title answer from here to gate.FLOOR leans to yes
CUTOFF = 6                                           # a Senior title is skipped at this many required years (Robin, Dec 24)
NONE = "none"                                        # the question and its two sides when no block has one
THIS = "this posting"                                # what the asked block's backticked field reads as in the question

# The three skips the read may complete, in the order they are tried: the part of the reply, the block of jev_gate.md
# whose title answer it completes, the answer that skips, and the gate 1 rule and label its reason is filed under. The
# `fact` row's four are the registry's (`question`).
READS = (
    {"part": "years", "block": "senior_title", "answer": CUTOFF, "rule": "off_target",
     "label": "senior, 6 or more years required"},
    {"part": "work", "block": "ml_role", "answer": "classic", "rule": "off_field",
     "label": "machine learning on classic models"},
    {"part": "fact", "block": None, "answer": None, "rule": None, "label": None},
)


class YearsEntry(BaseModel):
    """One quoted sentence that asks for years of experience: extraction only, nothing judged."""
    model_config = ConfigDict(extra="allow", strict=True)
    quote: str
    years: int
    required: bool
    degree: Literal["bachelor", "master", "doctorate", "any"]
    scope: Literal["overall", "skill"]


class Work(BaseModel):
    """What the person will do: the lines quoted, the reasoning, then the named answer."""
    model_config = ConfigDict(extra="allow", strict=True)
    quotes: list[str]
    reasoning: str
    mainly: Literal["llm", "classic", "both", "other", "unclear"]


class Fact(BaseModel):
    """The open question put to the description: the lines quoted, the reasoning, then the side."""
    model_config = ConfigDict(extra="allow", strict=True)
    quotes: list[str]
    reasoning: str
    side: Literal["yes", "no", "unclear"]


class PostingRead(BaseModel):
    """posting_read.md's reply, validated strictly: an answer that is none of the named ones is a broken reply, which
    skips nothing. `fact` is null when no question was open."""
    model_config = ConfigDict(extra="allow", strict=True)
    years: list[YearsEntry]
    work: Work
    fact: Fact | None = None


# ------------------------------------------------------------------- what is asked, and what is sent

def leaned(answers: dict, unsure: dict | None) -> bool:
    """Whether the unsure block's own answer is the one in the middle: from LEAN to under FLOOR for a block that skips
    at yes, over CLEAR_NO to LEAN for one that skips at a clear no. A block unsure only because its helper sat in the
    middle leaves the description nothing to settle, and a block that reads no title is never asked again."""
    if unsure is None or gate.field(unsure) != "title":
        return False
    value = answers.get(unsure["id"])
    if value is None:
        return False
    if unsure["meta"].get("skip") == "yes":
        return LEAN <= value < gate.FLOOR
    return unsure["meta"].get("skip") == "no" and gate.CLEAR_NO < value <= LEAN


def question(answers: dict, unsure: dict | None, reading: dict | None) -> dict | None:
    """Whose open question the posting is asked, and what its answer completes, or None: `reading`'s first, then the
    unsure block's when its own answer leaned. {block, answer, rule, label}: the block whose skip it is, with its rule
    and label, and the side that skips, which is the skipping side of the block whose question is asked. For `reading`
    those are two blocks: a Member of Technical Staff that names no work is asked builds_software_or_research's
    question, and skipped on its `no` under its own rule and label."""
    if reading is not None:
        blocks = {b["id"]: b for b in gate.categories()}
        own, asks = blocks[reading["block"]], blocks[reading["asks"]]
    elif leaned(answers, unsure):
        own = asks = unsure
    else:
        return None
    return {"block": own["id"], "answer": asks["meta"]["skip"], "rule": own["meta"]["rule"],
            "label": own["meta"]["label"]}


def asked(answers: dict, unsure: dict | None, reads=READS, *, reading: dict | None = None) -> list[str]:
    """Which parts of the reply this posting is asked for, in the table's order, [] for no call: `years` when
    senior_title is LEAN or above; `work` when ml_role is a clear yes and ai_named is not; `fact` when a block's `read`
    line asks, or the title read is unsure on a block whose own answer leaned (`question`). A missing
    answer asks for nothing. For a posting no title block rejected, the caller's to know."""
    senior, ml, ai = (answers.get(k) for k in ("senior_title", "ml_role", "ai_named"))
    wanted = {"years": senior is not None and senior >= LEAN,
              "work": ml is not None and ai is not None and ml >= gate.FLOOR > ai,
              "fact": question(answers, unsure, reading) is not None}
    return [row["part"] for row in reads if wanted[row["part"]]]


def fields(posting: dict, unsure: dict | None, *, reading: dict | None = None) -> dict:
    """posting_read.md's fields: the title, the description as the gate cuts it, and one block's instruction and two
    criteria as the open question, its backticked field written as `this posting`: the block `reading` asks for, else
    the unsure block, each the word none with neither."""
    texts = (NONE,) * 3
    block = unsure if reading is None else next(b for b in gate.categories() if b["id"] == reading["asks"])
    if block is not None:
        named = f"`{gate.field(block)}`"
        texts = [t.replace(named, THIS)
                 for t in (block["instructions"], block["criteria"]["true"], block["criteria"]["false"])]
    return {"title": gate.clean(posting.get("title")), "description": gate.described(posting.get("jd_text"))[0],
            **dict(zip(("question", "yes", "no"), texts))}


# ------------------------------------------------------------------- the checks, all exact

WORDS = {w: i for i, w in enumerate(
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen twenty".split(), 1)}
_UNITS = "|".join(list(WORDS)[:9])
_TENS = "twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
# A number in a quote: digits, or a word from one to twenty. `twenty-five` is taken whole and is no number here, so
# neither of its halves is read as one.
NUMBER = re.compile(rf"(?<![\w.])(?P<digits>\d+(?:\.\d+)?)(?!\d)|(?<!\w)(?P<over>(?:{_TENS})[- ](?:{_UNITS}))(?!\w)"
                    rf"|(?<!\w)(?P<word>{'|'.join(sorted(WORDS, key=len, reverse=True))})(?!\w)", re.I)
YEAR = re.compile(r"(?<![^\W\d_])(?:years?|yrs?)(?![^\W_])", re.I)          # `6yrs` says it, `yearly` doesn't
# What stands between a range's two ends: `5 to 8`, `4-6`, `five (5) to eight (8)`, `5 years to 8 years`; and `and` only
# after `between`.
_AFTER = r"\s*\)?\s*\+?\s*(?:(?:years?|yrs?)\s*)?"
RANGE = re.compile(rf"{_AFTER}(?:[-\s]*(?:and\s+)?(?:up\s+)?to[-\s]*|through\s*|[-\u2010-\u2014\u2212]\s*)", re.I)
RANGE_AND = re.compile(rf"{_AFTER}and\s*", re.I)
BETWEEN = re.compile(r"(?<!\w)between\s+(?:\w+\s*\()?\s*$", re.I)


def found(quote: str, description: str) -> bool:
    """Whether a quote is in the description sent, word for word, whitespace and letter case aside. It starts and ends
    where a word does, so `6 years` is not found in `16 years`; an empty quote is found nowhere."""
    text = gate.clean(quote).casefold()
    if not text:
        return False
    before = r"(?<!\w)" if text[0].isalnum() else ""
    after = r"(?!\w)" if text[-1].isalnum() else ""
    return re.search(before + re.escape(text) + after, gate.clean(description).casefold()) is not None


def number(entry: dict) -> int | None:
    """The years an entry states, by its own quote: its number when the quote holds it, as digits or a word from one to
    twenty, and says year, years, yr or yrs; the range's lower end when the quote gives that number as the upper end;
    None when the quote doesn't hold it."""
    quote = entry["quote"]
    if not YEAR.search(quote):
        return None
    said = [(int(float(m["digits"])) if m["digits"] else WORDS.get((m["word"] or "").lower()), m.start(), m.end())
            for m in NUMBER.finditer(quote)]
    if entry["years"] not in [value for value, _, _ in said]:
        return None
    lows = [low for (low, at, end), (high, start, _) in zip(said, said[1:])
            if high == entry["years"] and low is not None and low < high
            and (RANGE.fullmatch(quote, end, start)
                 or (RANGE_AND.fullmatch(quote, end, start) and BETWEEN.search(quote[:at])))]
    return min(lows, default=entry["years"])


def verified(reply: dict, description: str) -> dict:
    """A reply (PostingRead's fields) checked against the description that was sent: `{years, work, fact}`, each with
    `sound`. `years` holds its entries, each with the number its quote states (`figure`, None when unverified), and is
    sound when every entry is verified, an empty list too. `work` and `fact` keep their answer and reasoning, each quote
    marked found or not, and are sound with at least one quote and every quote found."""
    entries = []
    for e in reply["years"]:
        inside = found(e["quote"], description)
        entries.append({**e, "found": inside, "figure": number(e) if inside else None})
    out = {"years": {"sound": all(e["figure"] is not None for e in entries), "entries": entries}}
    for part, answer in (("work", "mainly"), ("fact", "side")):
        said = reply.get(part) or {"quotes": [], "reasoning": "", answer: None}
        quotes = [{"quote": q, "found": found(q, description)} for q in said["quotes"]]
        out[part] = {"sound": bool(quotes) and all(q["found"] for q in quotes), "quotes": quotes,
                     "reasoning": said["reasoning"], answer: said[answer]}
    return out


# ------------------------------------------------------------------- the comparison

def applying(entries: list[dict]) -> list[dict]:
    """The checked entries that ask something of him, who holds a master's degree: the required ones tied to a master's
    or to no degree, and those tied to a bachelor's only when none is tied to a master's. Never a doctorate's."""
    required = [e for e in entries if e["required"]]
    degrees = {"any", "master"} if any(e["degree"] == "master" for e in required) else {"any", "bachelor"}
    return [e for e in required if e["degree"] in degrees]


def figure(entries: list[dict]) -> int | None:
    """The years a description requires: the highest number among the entries that apply, None when none does. The one
    place Python compares, and what it compares is a number."""
    return max((e["figure"] for e in applying(entries)), default=None)


def compare(checked: dict | None, answers: dict, unsure: dict | None, reads=READS, *,
            reading: dict | None = None) -> dict | None:
    """The one skip the read completes, the first of the table's, or None (no reply that parsed is None too). Only a
    part the posting was asked for is read. `years`: senior_title a clear yes, every entry verified, the figure CUTOFF
    or more. `work`: sound, and its answer the row's. `fact`: sound, and its side the one `question` skips at.
    {part, block, rule, label, value (Jev's), answer, quote (the one that decided, or the first), quotes, reasoning}."""
    if not checked:
        return None
    wanted = asked(answers, unsure, reads, reading=reading)
    for row in reads:
        part = row["part"]
        got = checked[part]
        if part not in wanted or not got["sound"]:
            continue
        if part == "years":
            highest = figure(got["entries"])
            if answers[row["block"]] < gate.FLOOR or highest is None or highest < row["answer"]:
                continue
            quotes, reasoning, answer = [e["quote"] for e in got["entries"]], None, highest
            quote = next(e["quote"] for e in applying(got["entries"]) if e["figure"] == highest)
        else:
            if part == "fact":
                row = {**row, **question(answers, unsure, reading)}
            answer = got["mainly" if part == "work" else "side"]
            if answer != row["answer"]:
                continue
            quotes, reasoning = [q["quote"] for q in got["quotes"]], got["reasoning"]
            quote = quotes[0]
        return {"part": part, "block": row["block"], "rule": row["rule"], "label": row["label"],
                "value": answers[row["block"]], "answer": answer, "quote": quote, "quotes": quotes,
                "reasoning": reasoning}
    return None


def said(skip: dict) -> str:
    """A skip in plain words: the label, the sentence it rests on, then Jev's value of the title. The rule's own words
    (db.GATE_1_RATIONALES) are not in it, as they are not in gate.read's rationale."""
    by = "" if skip["part"] == "years" else ", by the description"
    return f'{skip["label"]}{by}: "{gate.clean(skip["quote"])}" (Jev {skip["value"]:.2f})'
