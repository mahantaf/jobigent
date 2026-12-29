"""The Jev gate's registry and Python's reading of its answers (issue 526). Implements docs/architecture.md §2.4 (Jev reads
the queue), §3 (Decisions: a prompt of blocks) and §7 (policy.title_read, read only by `title_read`).

`jev_gate.md`, among the prompts, is the registry: one block per category, each one noul question about one field of
a posting's state, `{company, title, location}` or, for the second call, `{description}`, with the key lines Python
reads (what a yes or a clear no skips, the gate 1 rule its reason is filed under, its label, where it comes from).
Nothing else lists the categories, and nothing is generated from the file. A new category to filter is one block added to it, never a word list in Python (Robin, Nov 23, 1:14 PM).
The words a block's `except_title` lists are the registry's own, read here (issue 1658).

There is no model call here: `llm.decide` asks Jev, and this module reads what came back. `problems` is the guard a
block's wording must pass before anything is asked; `read` decides from the answers, and `lean` says which block a
title it rejected nothing for is unsure of (issue 1689); `reads` says whether a block that never skips sends the
description to be read (issue 1690); `score` sets Jev's decisions against Robin's blind labels (§2.4, The blind test
of Jev; issue 530).

Two calls a posting (issue 551, §2.4, Jev reads the description): the first asks every block about `{company, title,
location}`, and the second, only when the first rejects nothing, asks the blocks that name `description` about the
posting's description alone (`described`: cleaned as the other fields, cut by position past WHOLE characters). A block
that reads the description decides by default, as a block of the title or the location does (Robin, Nov 24: "Enable by
default"); `policy.jev_gate` may set one to `report`, where its answer is only kept, or raise its threshold (`adding`,
issue 612).

The regression set measured (issue 602, §2.4, On by default): `filler_problems` checks the long cases' assembly from
Fable's filler, `regression_requests` builds what `cli jev-regression run` sends, `bars` reads Fable's first two bars
from its values, and `report_rows` lists what bar 3 asks Robin to read from a jev-test file. The title rows measured
(issue 1699, §2.4, The title rows): `title_problems` checks them, `title_requests` builds what `run --titles` sends, and
`title_bars` reads each row's outcome from `read`, `leaning` and `reads`. No call here either."""

import re

from jobagent import ats, db, llm, roles

PROMPT = "jev_gate"
FLOOR = 0.90                                         # a yes skip fires at or above it, never under (§2.4)
CLEAR_NO = 0.10                                      # a no skip, and an `unless`, at or under it (§2.4)
LEAN = 0.50                                          # the middle: `lean` reads the answers again at it (§2.4; issue 1689)
FIELDS = ("company", "title", "location", "description")   # the state each block asks about (§2.4)
FIRST = ("company", "title", "location")             # the first call's state; `description` is the second's (issue 551)
DESCRIPTION = "description"
WHOLE = 16_000                                       # a description this long or shorter is sent whole (issue 551)
HEAD = 6_000                                         # past WHOLE: its first HEAD characters, CUT, then its last TAIL
TAIL = 10_000
CUT = " [...] "
MODES = ("report", "add")                            # policy.jev_gate's modes for a description block; absent is add (issue 612)
TITLE_READS = ("off", "report", "decide")            # policy.title_read; absent is off (§7; issue 1688)
NOT_STATED = "not stated"                            # an empty location as the state says it: never outside the US
KEYS = ("skip", "rule", "label", "python", "unless", "with", "read", "except_company", "except_title", "helps", "group",
        "kind", "since", "weight")
RULE_ORDER = ("citizenship", "outside_us", "short_term", "off_target", "not_engineering", "off_field")   # gate 1's (§2.4)
OPENERS = ("Is", "Does", "Do", "Are")
NEGATIONS = re.compile(r"\b(?:not|no|never|none|without|except|unless|neither|nor)\b|n't\b", re.I)
EXAMPLES = re.compile(r'^Examples: (".+")\.$')
QUOTED = re.compile(r'"([^"]+)"')
MOST_WORDS = 30                                      # an instruction's words at most
MOST_SENT = 1200                                     # a block's sent text, characters at most


def categories() -> list[dict]:
    """The registry's blocks, in the file's order (llm.decision_blocks)."""
    return llm.decision_blocks(PROMPT)


def state(posting: dict, company: str | None) -> dict:
    """A posting's state as Jev reads it: the company, the title and the location as gate 1 reads them, invisible
    characters removed and spacing collapsed, an empty location `not stated` (§2.4)."""
    return {"company": clean(company), "title": clean(posting.get("title")),
            "location": clean(posting.get("location")) or NOT_STATED}


def clean(text: str | None) -> str:
    """A field as Jev reads it: invisible characters removed and spacing collapsed to single spaces (§2.4)."""
    return " ".join(ats.visible(text or "").split())


def described(text: str | None) -> tuple[str, dict]:
    """The description as the second call sends it (issue 551, §2.4, Jev reads the description), and its record
    {cut, length}: cleaned as the other fields; WHOLE characters or fewer sent whole; longer, its first HEAD, then CUT,
    then its last TAIL, the head's end moved back and the tail's start moved forward to the nearest space, so no word
    is split. Position only: no word or heading chooses what is sent. `length` is the cleaned length."""
    whole = clean(text)
    if len(whole) <= WHOLE:
        return whole, {"cut": False, "length": len(whole)}
    head = whole[:HEAD]
    if whole[HEAD] != " " and " " in head:          # the head back to its last space
        head = head[:head.rindex(" ")]
    start = len(whole) - TAIL
    tail = whole[start:]
    if whole[start - 1] != " " and " " in tail:      # the tail forward past its first space
        tail = tail[tail.index(" ") + 1:]
    return head.rstrip() + CUT + tail.lstrip(), {"cut": True, "length": len(whole)}


def description_state(posting: dict) -> tuple[dict | None, dict]:
    """The second call's state, `{description}`, and its record {read, cut, length}; (None, {read: false, ...}) when
    the description is empty after cleaning, so no call is made and nothing is decided (issue 551)."""
    text, said = described(posting.get("jd_text"))
    return ({DESCRIPTION: text} if text else None), {"read": bool(text), **said}


def calls(blocks: list[dict] | None = None) -> tuple[list[str], list[str]]:
    """(the first call's block ids, the second's), in the file's order: a block whose instruction names `description`
    is the second call's, every other block the first's (issue 551)."""
    blocks = categories() if blocks is None else blocks
    second = [b["id"] for b in blocks if field(b) == DESCRIPTION]
    return [b["id"] for b in blocks if b["id"] not in second], second


def adding(pol: dict | None = None, blocks: list[dict] | None = None) -> dict:
    """{block id: its threshold} for each description block that decides (issues 551 and 612, §7 policy.jev_gate): every
    one, by default at FLOOR (Robin, Nov 24: "Enable by default"), unless its entry sets `mode: report`, where its
    answer is only kept; an entry's `threshold` raises it, never under FLOOR. A block that reads the title or the
    location takes no entry and decides as before."""
    pol = llm.policy() if pol is None else pol
    entries = pol.get("jev_gate") or {}
    blocks = categories() if blocks is None else blocks
    out = {}
    for b in blocks:
        if field(b) != DESCRIPTION:
            continue
        entry = entries.get(b["id"]) if isinstance(entries, dict) else None
        entry = entry if isinstance(entry, dict) else {}
        if entry.get("mode", "add") != "add":         # report: only kept
            continue
        threshold = entry.get("threshold", FLOOR)
        out[b["id"]] = max(threshold if type(threshold) in (int, float) else FLOOR, FLOOR)
    return out


def policy_errors(pol: dict) -> list[str]:
    """policy.jev_gate's errors, in the start check's words (§7, issues 551 and 612): each entry names a block of
    jev_gate.md that reads the description and is a mapping of `mode` (report or add, absent add) and `threshold` (a
    number from 0.90 to 1, absent 0.90). There is no `hash`: a block decides until his profile sets it to report, a
    reworded one too (issue 612)."""
    entries = pol.get("jev_gate")
    if not isinstance(entries, dict):
        return []                                    # absent, or the wrong type, which knob_errors names
    try:
        blocks = {b["id"]: b for b in categories()}
    except ValueError:
        blocks = {}
    out = []
    for name, entry in entries.items():
        said = f"jev_gate.{name}"
        if name not in blocks or field(blocks[name]) != DESCRIPTION:
            out.append(f"{said} (no block of {PROMPT}.md that reads the description)")
        if not isinstance(entry, dict):
            out.append(f"{said} (a mapping of mode and threshold)")
            continue
        out += [f"{said}.{k} (not mode or threshold)" for k in entry if k not in ("mode", "threshold")]
        if entry.get("mode", "add") not in MODES:
            out.append(f"{said}.mode ({entry.get('mode')!r}, not one of {', '.join(MODES)})")
        threshold = entry.get("threshold", FLOOR)
        if type(threshold) not in (int, float) or not FLOOR <= threshold <= 1:
            out.append(f"{said}.threshold ({threshold!r}, not a number from {FLOOR:.2f} to 1)")
    return out


def title_read_errors(pol: dict) -> list[str]:
    """policy.title_read's error in the start check's words, [] when absent or one of TITLE_READS (§7; issue 1688). A
    value that is no word is llm.knob_errors' own to name, by its type."""
    value = pol.get("title_read", "off")
    if not isinstance(value, str) or value in TITLE_READS:
        return []
    return [f"title_read ({value!r}, not one of {', '.join(TITLE_READS)})"]


def title_read(pol: dict | None = None) -> str:
    """policy.title_read, absent being off: the one place it is read (§7; issue 1688). Whatever follows the switch asks
    this function and nothing else. A value that is not one of TITLE_READS raises, naming it: never a default for a
    value that is wrong (rule 6)."""
    pol = llm.policy() if pol is None else pol
    value = pol.get("title_read", "off")
    if value not in TITLE_READS:
        raise ValueError(f"policy.title_read ({value!r}, not one of {', '.join(TITLE_READS)}; absent is off)")
    return value


def field(block: dict) -> str | None:
    """The one state field a block's instruction names in backticks, or None."""
    named = [f for f in re.findall(r"`([^`]+)`", block["instructions"]) if f in FIELDS]
    return named[0] if len(named) == 1 else None


def examples(text: str) -> list[str] | None:
    """The quoted examples on a criteria's last line, `Examples: "...", "...".`, or None when it has none."""
    m = EXAMPLES.match(text.strip().splitlines()[-1])
    return QUOTED.findall(m[1]) if m else None


def helped(block: dict) -> list[str]:
    """The blocks a block's `helps` line names, separated by commas, [] with none (issue 1690)."""
    return [name.strip() for name in block["meta"].get("helps", "").split(",") if name.strip()]


def problems(blocks: list[dict] | None = None) -> list[str]:
    """Every way the registry breaks its grammar, as sentences; [] when it is sound (§2.4, The Jev gate's registry).
    Nothing is asked while this is not empty."""
    try:
        blocks = categories() if blocks is None else blocks
    except ValueError as e:
        return [f"{PROMPT}.md: {e}"]
    if not blocks:
        return [f"{PROMPT}.md has no block"]
    out, labels, ids = [], {}, {b["id"]: b for b in blocks}
    last_rule = 0
    for b in blocks:
        name, meta, said = b["id"], b["meta"], f"block {b['id']!r}"
        out += [f"{said}: unknown key {k!r}" for k in meta if k not in KEYS]
        line = b["instructions"]
        if "\n" in line or line.count("?") != 1 or not line.rstrip().endswith("?"):
            out.append(f"{said}: the instruction is one line holding one question")
        if line.split(" ", 1)[0] not in OPENERS:
            out.append(f"{said}: the instruction opens with {', '.join(OPENERS)}")
        if len(line.split()) > MOST_WORDS:
            out.append(f"{said}: the instruction holds more than {MOST_WORDS} words")
        if field(b) is None:
            out.append(f"{said}: the instruction names exactly one of {', '.join(FIELDS)} in backticks")
        if NEGATIONS.search(line) or re.search(r"\band\b", line, re.I):
            out.append(f"{said}: the instruction holds a negation or an and")
        sides = {side: examples(text) for side, text in b["criteria"].items()}
        for side, found in sides.items():
            if not found or len(found) < 2:
                out.append(f"{said}: its {side} criteria ends with a line of two or more examples")
        if sides["true"] and sides["false"] and set(sides["true"]) & set(sides["false"]):
            out.append(f"{said}: an example is on both sides")
        sent = line + b["criteria"]["true"] + b["criteria"]["false"]
        if len(sent) > MOST_SENT:
            out.append(f"{said}: its sent text is over {MOST_SENT} characters")
        if "{" in sent or "}" in sent:
            out.append(f"{said}: a brace in its sent text")
        if not any(k in meta for k in ("skip", "read", "helps", "group", "kind", "weight")):
            out.append(f"{said}: it neither skips, reads, helps, groups nor kinds")
        if "skip" in meta and "read" in meta:
            out.append(f"{said}: a block skips or reads, never both")
        if "read" in meta:
            if "skip" not in ids.get(meta["read"], {}).get("meta", {}):
                out.append(f"{said}: read {meta['read']!r} must name a block that skips")
            if field(b) != "title":
                out.append(f"{said}: read is for a block that reads `title`")
        if "skip" in meta or "read" in meta:
            if meta.get("skip", "yes") not in ("yes", "no"):
                out.append(f"{said}: skip is yes or no")
            missing = [k for k in ("rule", "label", "python", "since") if k not in meta]
            if missing:
                out.append(f"{said}: a block that {'skips' if 'skip' in meta else 'reads'} names its {', '.join(missing)}")
            rule = meta.get("rule")
            if rule is not None and rule not in RULE_ORDER:
                out.append(f"{said}: rule {rule!r} is none of gate 1's ({', '.join(RULE_ORDER)})")
            elif rule is not None:
                if RULE_ORDER.index(rule) < last_rule:
                    out.append(f"{said}: its rule comes before the rule of a block above it, out of gate 1's order")
                last_rule = max(last_rule, RULE_ORDER.index(rule))
            if "label" in meta:
                if meta["label"] in labels:
                    out.append(f"{said}: its label is block {labels[meta['label']]!r}'s too")
                labels[meta["label"]] = name
        else:
            out += [f"{said}: only a block that skips or reads has {k}"
                    for k in ("unless", "except_company", "rule", "label") if k in meta]
        if "skip" not in meta:
            out += [f"{said}: only a block that skips has {k}" for k in ("with", "except_title") if k in meta]
        if "except_title" in meta:
            words = [w.strip() for w in meta["except_title"].split(",")]
            if field(b) != "title":
                out.append(f"{said}: except_title is for a block that reads `title`")
            if not all(w.isascii() and w.isalpha() for w in words) or len({w.casefold() for w in words}) != len(words):
                out.append(f"{said}: except_title lists single words of letters, separated by commas, none twice")
        out += [f"{said}: {k} {meta[k]!r} must name a block that helps it" for k in ("unless", "with")
                if k in meta and (meta[k] not in ids or name not in helped(ids[meta[k]]))]
        for other in helped(b) or ([""] if "helps" in meta else []):
            its = ids.get(other, {}).get("meta", {})
            if name not in (its.get("unless"), its.get("with")):
                out.append(f"{said}: helps {other!r} must name a block whose unless names it, or whose with does")
        if meta.get("group") not in (None, *roles.ROLE_GROUPS):
            out.append(f"{said}: group {meta['group']!r} is none of roles.ROLE_GROUPS")
        if meta.get("kind") not in (None, *roles.ROLE_KINDS):
            out.append(f"{said}: kind {meta['kind']!r} is none of roles.ROLE_KINDS")
    return out


def read(answers: dict, posting_state: dict, threshold: float = FLOOR, blocks: list[dict] | None = None,
         added: dict | None = None, *, own: bool = False) -> dict | None:
    """The first block, in the file's order, that rejects the posting from Jev's answers, or None (§2.4). A `skip: yes`
    block fires at or above `threshold`, never under FLOOR; a `skip: no` block at or under CLEAR_NO; with `unless`, only
    when that block's answer is at or under CLEAR_NO too; with `with`, only when that block's is at or above FLOOR as
    well (issue 1689); with `except_company`, never at a company it lists; with
    `except_title`, never on a title holding one of its words, a whole word in any case, a final s allowed (issue 1658;
    no block of the registry holds one since issue 1690); never on an empty field, so no location is never outside the
    US. A block with a `read` line never fires here (`reads`). A block that reads the description fires only when
    `added` (`adding()`'s, read from the policy when None) holds it, at its threshold there (issue 551). With `own`, a
    posting he added or brought back himself, no block that reads the title or the description rejects it, nor one whose
    `with` names such a block (`spares_own`; issues 1682 and 1696); the location's still does. A missing
    answer decides nothing, and is never a 0 or a 1. {block, rule, label, value, unless_value, with_value, rationale}:
    the rationale is gate 1's words for the rule with the label and Jev's values, `outside the US (Jev 0.97, 0.03)`."""
    blocks = categories() if blocks is None else blocks
    for b in blocks:
        if own and spares_own(b, blocks):
            continue
        if _rejects(b, answers, posting_state, blocks, added, yes=max(threshold, FLOOR), no=CLEAR_NO, sure=FLOOR):
            meta = b["meta"]
            found = {"block": b["id"], "rule": meta["rule"], "label": meta["label"], "value": answers[b["id"]],
                     "unless_value": answers[meta["unless"]] if "unless" in meta else None,
                     "with_value": answers[meta["with"]] if "with" in meta else None}
            return {**found, "rationale": f"{meta['label']} ({_values(found)})"}
    return None


def lean(answers: dict, posting_state: dict, blocks: list[dict] | None = None) -> dict | None:
    """The block a posting `read` rejected nothing for is unsure of, or None when the title is sure (§2.4, The lean;
    issue 1689): the first title rule, in the file's order, that would reject it with LEAN in place of FLOOR and of
    CLEAR_NO alike, for a yes, a clear no, an `unless` and a `with`. A title rule is a block that reads the title, or
    one whose `with` does (`title_rule`); no other block makes a title unsure. The block as the registry gives it, which
    is what `posting_read` takes as `unsure`. Asked only when `read` returned None: it says nothing of a clear skip."""
    return next(iter(leaning(answers, posting_state, blocks)), None)


def leaning(answers: dict, posting_state: dict, blocks: list[dict] | None = None) -> list[dict]:
    """Every title rule that would reject the posting at LEAN, in the file's order: `lean` is the first (issue 1732)."""
    blocks = categories() if blocks is None else blocks
    return [b for b in blocks if title_rule(b, blocks)
            and _rejects(b, answers, posting_state, blocks, None, yes=LEAN, no=LEAN, sure=LEAN)]


def reads(answers: dict, posting_state: dict, blocks: list[dict] | None = None) -> dict | None:
    """The first block with a `read` line, in the file's order, whose own answer sends the description to be read, or
    None (§2.4; issue 1690): at FLOOR or above, its `unless` at CLEAR_NO or under, off its `except_company`, never on an
    empty field. It skips nothing: `asks` names the block whose question is put to the description. A missing answer
    asks nothing. {block, asks, value, unless_value}."""
    blocks = categories() if blocks is None else blocks
    for b in blocks:
        meta, value = b["meta"], answers.get(b["id"])
        if "read" not in meta or value is None or value < FLOOR:
            continue
        if not (posting_state.get(field(b) or "") or "").strip() or _excepted(meta, posting_state):
            continue
        other = answers.get(meta["unless"]) if "unless" in meta else None
        if "unless" in meta and (other is None or other > CLEAR_NO):
            continue
        return {"block": b["id"], "asks": meta["read"], "value": value, "unless_value": other}
    return None


def _excepted(meta: dict, posting_state: dict) -> bool:
    """Whether the posting's company is one the block's `except_company` lists, letter case aside."""
    company = (posting_state.get("company") or "").strip().casefold()
    return bool(company) and company in {c.strip().casefold() for c in meta.get("except_company", "").split(",")}


def _rests_on(block: dict, blocks: list[dict], fields: tuple[str, ...]) -> bool:
    """Whether a block reads one of `fields`, or its `with` names a block that does."""
    return field(block) in fields or any(b["id"] == block["meta"].get("with") and field(b) in fields for b in blocks)


def title_rule(block: dict, blocks: list[dict]) -> bool:
    """Whether a block's skip rests on the title: it reads the title, or its `with` names a block that does (Fable,
    BUILD.md, build 7: a skip that needs senior_title is a title rule)."""
    return _rests_on(block, blocks, ("title",))


def spares_own(block: dict, blocks: list[dict]) -> bool:
    """Whether a block never rejects a posting he added or brought back himself: its skip rests on the title or on the
    description (issue 1696; Robin, Dec 24: "never skipped by a title rule or a description read")."""
    return _rests_on(block, blocks, ("title", DESCRIPTION))


def _rejects(block: dict, answers: dict, posting_state: dict, blocks: list[dict], added: dict | None, *, yes: float,
             no: float, sure: float) -> bool:
    """Whether one block rejects the posting, as `read` and `lean` both ask it, each at its own bars: `yes` for a
    `skip: yes` block, `no` for a `skip: no` block and an `unless`, `sure` for a `with`."""
    meta, value = block["meta"], answers.get(block["id"])
    if "skip" not in meta or value is None:
        return False
    asked = posting_state.get(field(block) or "") or ""
    if not asked.strip() or asked == NOT_STATED:
        return False
    if field(block) == DESCRIPTION:                  # on report only kept; with no entry it decides (issues 551, 612)
        added = adding(blocks=blocks) if added is None else added
        if block["id"] not in added:
            return False
        if yes >= FLOOR:                             # its raised threshold is a clear yes's, not the lean's
            yes = max(yes, added[block["id"]])
    if not (value >= yes if meta["skip"] == "yes" else value <= no):
        return False
    ids = {b["id"] for b in blocks}
    if "unless" in meta:
        other = answers.get(meta["unless"])
        if other is None or other > no or meta["unless"] not in ids:
            return False
    if "with" in meta:
        other = answers.get(meta["with"])
        if other is None or other < sure or meta["with"] not in ids:
            return False
    if _excepted(meta, posting_state):
        return False
    words = [w.strip() for w in meta.get("except_title", "").split(",") if w.strip()]
    return not (words and re.search(r"(?<!\w)(?:" + "|".join(map(re.escape, words)) + r")s?(?!\w)", asked, re.I))


def _values(found: dict) -> str:
    """The values that decided a skip, as its reason shows them: `Jev 0.97`, `Jev 0.97, 0.03` with its `unless`,
    `Jev 0.95, with 0.97` with its `with`."""
    unless, beside = found.get("unless_value"), found.get("with_value")
    return (f"Jev {found['value']:.2f}" + (f", {unless:.2f}" if unless is not None else "")
            + (f", with {beside:.2f}" if beside is not None else ""))


def reason(found: dict, posting_state: dict) -> str:
    """A Jev skip's rationale as gate 1 files one (db.GATE_1_RATIONALES, so the console's counts read it under its
    rule), then Jev's values (§2.4, Jev before triage; issue 528): `outside the US: London (Jev 0.98, 0.02)`,
    `short-term role: Software Engineer Intern (Jev 0.95)`, `off-target title: senior or above (Jev 0.97)`,
    `outside your field: QA or testing (Jev 0.99)`, `Skip: the title names no engineering or research work. (Jev 0.04)`.
    A rule only Jev decides (db.JEV_ONLY_RULES) reads in its block's label, which starts with the rule's words, so the
    facet still finds it: `requires US citizenship or permanent residency (Jev 0.97)` (issue 612). A block with a
    `with` shows its value too: `off-target title: senior, 6 or more years required (Jev 0.96, with 0.98)`."""
    values = _values(found)
    words = db.GATE_1_RATIONALES[found["rule"]]
    if found["rule"] in db.JEV_ONLY_RULES and found["label"].startswith(words):   # its block's own words (issue 612)
        return f"{found['label']} ({values})"
    named = {"outside_us": posting_state.get("location"), "short_term": posting_state.get("title")}.get(found["rule"],
                                                                                                       found["label"])
    said = f"{words}{named}" if words.endswith(": ") else words
    return f"{said} ({values})"


LABELS = ("keep", "never", "unsure")                 # Robin's blind answers (§2.4, The blind test of Jev; issue 530)


def score(rows: list[dict], labels: dict) -> dict:
    """Jev's decisions against Robin's blind labels (§2.4, The blind test of Jev; issue 530), no call: each row
    `{posting_id, rejected, ...}`, `rejected` gate.read's or None, each label `keep`, `never` or `unsure` under the
    posting's id as a string. {labelled, counts, wrong_rejects (Jev rejects, he'd keep: a role lost), misses (Jev
    keeps, he'd never), agree_rejects, agree_keeps, unsure, unlabelled, blocks: {block: {right, wrong}}}."""
    out = {"rows": len(rows), "labelled": 0, "counts": {k: 0 for k in LABELS}, "wrong_rejects": [], "misses": [],
           "agree_rejects": 0, "agree_keeps": 0, "unsure": 0, "unlabelled": 0, "blocks": {}}
    for row in rows:
        label = labels.get(str(row["posting_id"]))
        if label not in LABELS:
            out["unlabelled"] += 1
            continue
        out["labelled"] += 1
        out["counts"][label] += 1
        found = row.get("rejected")
        if label == "unsure":
            out["unsure"] += 1
            continue
        if found is not None:
            tally = out["blocks"].setdefault(found["block"], {"right": 0, "wrong": 0})
            tally["right" if label == "never" else "wrong"] += 1
        if found is not None and label == "keep":
            out["wrong_rejects"].append(row)
        elif found is None and label == "never":
            out["misses"].append(row)
        elif found is not None:
            out["agree_rejects"] += 1
        else:
            out["agree_keeps"] += 1
    return out


# ------------------------------------------------- the regression set measured (issue 602, §2.4, On by default)

REGRESSION = db.ROOT / "tests" / "fixtures" / "gate_regression.yaml"          # Fable's cases, block by block
FILLER = db.ROOT / "tests" / "fixtures" / "gate_regression_filler.yaml"       # Fable's filler for the long ones
EXCERPT = "excerpt"                                  # the item of a filler case's `order` the case's excerpt takes
LENGTH_SLACK = 0.02                                  # check 2: the cleaned length within 2% of `length`
AFTER_SLACK = 300                                    # check 3: the characters after the excerpt within 300 of `after`
TO_READ = 40                                         # bar 3: the postings at FLOOR or above Robin reads, the first 40
UNCLEAR_SHOWN = 20                                   # the first 20 of those between CLEAR_NO and FLOOR


def load_fixture(path) -> dict:
    """A regression or filler file, read as YAML."""
    return llm.load_yaml(path.read_text(encoding="utf-8")) or {}


def assemble(case: dict, parts: dict, excerpt: str) -> str:
    """A filler case's text by the filler file's rule (issue 602): its `order`, the item `excerpt` replaced by the
    case's excerpt and every other item by its part's text, joined by a blank line. Not yet cleaned or cut."""
    return "\n\n".join(excerpt if item == EXCERPT else parts[item] for item in case["order"])


def control(case: dict, parts: dict) -> str:
    """The same filler with the excerpt left out: the control, which should read as a no (Fable's recommendation)."""
    return "\n\n".join(parts[item] for item in case["order"] if item != EXCERPT)


def filler_problems(regression: dict, filler: dict, blocks: list[str]) -> list[str]:
    """Fable's checks 1 to 4 on the long cases' assembly (issue 602), one line each that fails, [] when all pass:
    1, the files' structure (every part an id and a text, ids unique; every filler case a case with a `position` of a
    measured block, and every such case a filler case; its `length` and `after` whole numbers, `cut` true or false, and
    its `order` naming parts and `excerpt` once); 2, the cleaned length within 2% of `length`; 3, the characters after
    the excerpt within 300 of `after`; 4, `described`'s `cut` as the case says, and the excerpt whole in the sent text
    once. A failing line means the build is wrong, never that Jev missed."""
    out = []
    raw_parts = filler.get("parts") if isinstance(filler, dict) else None
    raw_cases = filler.get("cases") if isinstance(filler, dict) else None
    if not isinstance(raw_parts, list) or not isinstance(raw_cases, list):
        return ["check 1: the filler file holds a list of parts and a list of cases"]
    parts = {}
    for p in raw_parts:
        if not isinstance(p, dict) or not isinstance(p.get("id"), str) or not isinstance(p.get("text"), str) \
                or not p["text"].strip():
            out.append(f"check 1: part {p!r:.60} is not an id and a text")
        elif p["id"] in parts or p["id"] == EXCERPT:
            out.append(f"check 1: part {p['id']!r} repeats an id, or takes the name {EXCERPT!r}")
        else:
            parts[p["id"]] = p["text"]
    positioned = {}
    for block in blocks:
        for c in regression.get(block) or []:
            if isinstance(c, dict) and c.get("position"):
                positioned[c.get("id")] = c
    seen = set()
    for c in raw_cases:
        if not isinstance(c, dict) or not isinstance(c.get("id"), str):
            out.append(f"check 1: filler case {c!r:.60} has no id")
            continue
        said = f"filler case {c['id']!r}"
        if c["id"] in seen:
            out.append(f"check 1: {said} is listed twice")
            continue
        seen.add(c["id"])
        if c["id"] not in positioned:
            out.append(f"check 1: {said} is no case with a position in {REGRESSION.name}")
            continue
        order = c.get("order")
        if type(c.get("length")) is not int or type(c.get("after")) is not int or type(c.get("cut")) is not bool:
            out.append(f"check 1: {said}: length and after are whole numbers, cut true or false")
            continue
        if not isinstance(order, list) or order.count(EXCERPT) != 1:
            out.append(f"check 1: {said}: its order names {EXCERPT!r} once")
            continue
        if unknown := [i for i in order if i != EXCERPT and i not in parts]:
            out.append(f"check 1: {said}: its order names {unknown[0]!r}, no part")
            continue
        excerpt = clean(positioned[c["id"]].get("excerpt"))
        joined = assemble(c, parts, positioned[c["id"]]["excerpt"])
        whole = clean(joined)
        if abs(len(whole) - c["length"]) > LENGTH_SLACK * c["length"]:
            out.append(f"check 2: {said}: cleaned length {len(whole):,}, not within 2% of {c['length']:,}")
        at = whole.find(excerpt)
        after = len(whole) - (at + len(excerpt)) if excerpt and at >= 0 else None
        if after is None or abs(after - c["after"]) > AFTER_SLACK:
            out.append(f"check 3: {said}: {after} characters after the excerpt, not within {AFTER_SLACK} of {c['after']:,}")
        sent, record = described(joined)
        if record["cut"] != c["cut"]:
            out.append(f"check 4: {said}: described() cut {record['cut']}, the case says {c['cut']}")
        if not excerpt or sent.count(excerpt) != 1:
            out.append(f"check 4: {said}: the excerpt is in the sent text {sent.count(excerpt) if excerpt else 0} "
                       f"times, not once whole")
    out += [f"check 1: the case {i!r} has a position and no filler case" for i in positioned if i not in seen]
    return out


def regression_requests(regression: dict, filler: dict, blocks: list[str]) -> list[dict]:
    """What `cli jev-regression run` sends (issue 602), in order: per block, each case alone as `{description}`,
    `described` as the second call sends a posting's; then each case with a position embedded in its filler; then
    each filler with the excerpt left out, the control. {block, id, kind (alone, embedded, control), expected,
    state, sent: {cut, length}}. Assumes filler_problems found nothing."""
    parts = {p["id"]: p["text"] for p in filler.get("parts") or []}
    fills = {c["id"]: c for c in filler.get("cases") or []}
    out = []
    for block in blocks:
        cases = [c for c in regression.get(block) or [] if isinstance(c, dict)]
        for kind in ("alone", "embedded", "control"):
            for c in cases:
                if kind == "alone":
                    text = c["excerpt"]
                elif c["id"] not in fills:
                    continue
                else:
                    text = (assemble(fills[c["id"]], parts, c["excerpt"]) if kind == "embedded"
                            else control(fills[c["id"]], parts))
                sent, record = described(text)
                out.append({"block": block, "id": c["id"], "kind": kind,
                            "expected": "no" if kind == "control" else c["expected"],
                            "state": {DESCRIPTION: sent}, "sent": record})
    return out


def bars(results: list[dict], repeat: int) -> dict:
    """Fable's first two bars on a run's results (issue 602, §2.4, On by default), per block: bar 1, every yes alone at
    FLOOR or above and every no alone under it; bar 2, every embedded long case at FLOOR or above; each repeat's value
    counted, so one low repeat fails a case. Each {result: passes, fails or incomplete, fails: [ids], missing: [ids]}:
    incomplete when nothing fails and a case lacks a value (a stopped run). The control is no bar: its values are
    returned beside bar 2, `{id: values}`, expected at CLEAR_NO or under."""
    out = {}
    for block in dict.fromkeys(r["block"] for r in results):
        mine = [r for r in results if r["block"] == block]
        got = {}
        for name, kind in (("bar_1", "alone"), ("bar_2", "embedded")):
            fails, missing = [], []
            for r in (x for x in mine if x["kind"] == kind):
                values = r.get("values") or []
                if any((v < FLOOR) if r["expected"] == "yes" else (v >= FLOOR) for v in values):
                    fails.append(r["id"])
                elif len(values) < repeat:
                    missing.append(r["id"])
            got[name] = {"result": "fails" if fails else "incomplete" if missing else "passes",
                         "fails": fails, "missing": missing}
        got["control"] = {r["id"]: r.get("values") or [] for r in mine if r["kind"] == "control"}
        out[block] = got
    return out


def report_rows(rows: list[dict], blocks: list[str]) -> dict:
    """Bar 3's reading of a jev-test file (issue 602, §2.4, On by default), no call, per block that reads the
    description: the rows whose description read is valued FLOOR or above, in the file's order, the first TO_READ (and
    how many in all); those valued above CLEAR_NO and under FLOOR, the wordings Jev finds unclear, their count and first
    UNCLEAR_SHOWN; and the rows with no description read, split into those the first call rejected (no `description`
    record) and those whose description was empty (`read` false)."""
    rejected = sum(1 for r in rows if "description" not in r)
    empty = sum(1 for r in rows if "description" in r and not (r["description"] or {}).get("read"))
    out = {"rows": len(rows), "first_rejected": rejected, "empty": empty, "blocks": {}}
    for block in blocks:
        read = [(r, r["answers"][block]) for r in rows if (r.get("description") or {}).get("read")
                and isinstance((r.get("answers") or {}).get(block), (int, float))]
        high = [(r, v) for r, v in read if v >= FLOOR]
        unclear = [(r, v) for r, v in read if CLEAR_NO < v < FLOOR]
        out["blocks"][block] = {"read": len(read), "high": len(high), "to_read": high[:TO_READ],
                                "unclear": len(unclear), "unclear_shown": unclear[:UNCLEAR_SHOWN]}
    return out


# ------------------------------------------------- the title rows measured (issue 1699, §2.4, The title rows)

TITLES = "titles"                                    # the regression file's rows for the first call, no block's own
TITLE_KEYS = ("id", "company", "title", "expected", "by", "values", "no_block_at_yes", "read", "must_hold", "plain", "why")
TITLE_EXPECTED = ("pass", "skip", "report")          # gate.read's outcome; a report row's values are only printed
SIDES = {"yes": lambda v: v >= FLOOR, "no": lambda v: v < FLOOR, "clear no": lambda v: v <= CLEAR_NO,
         "not clear no": lambda v: v > CLEAR_NO}     # what a row's `values` may ask of a block's answer
READ_ASKED = {"asked": True, "not asked": False}     # a row's `read`: whether the description is to be read
MOST_LEANS = 5                                       # pass rows unsure past this: the block goes back to Fable (bar 1)


def title_problems(regression: dict, blocks: list[dict] | None = None) -> list[str]:
    """Every way the title rows are built wrong, one line each, [] when sound: a wrong row is never read as a Jev miss
    (issue 1699). Each has its own id, a title, a company (empty where none is named) and an expected outcome; a skip
    row names in `by` the blocks that may skip it, and `values` and `by` name blocks the first call asks."""
    blocks = categories() if blocks is None else blocks
    rows = regression.get(TITLES) if isinstance(regression, dict) else None
    if not isinstance(rows, list) or not rows:
        return [f"{REGRESSION.name} has no list of {TITLES}"]
    first, out, seen = set(calls(blocks)[0]), [], set()
    skips = {b["id"] for b in blocks if "skip" in b["meta"]} & first
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            out.append(f"title row {row!r:.60} has no id")
            continue
        said = f"title row {row['id']!r}"
        if row["id"] in seen:
            out.append(f"{said} is listed twice")
        seen.add(row["id"])
        out += [f"{said}: unknown key {k!r}" for k in row if k not in TITLE_KEYS]
        if not isinstance(row.get("title"), str) or not clean(row["title"]) or not isinstance(row.get("company"), str):
            out.append(f"{said}: a title, and a company or an empty one")
        if row.get("expected") not in TITLE_EXPECTED:
            out.append(f"{said}: expected {row.get('expected')!r}, not one of {', '.join(TITLE_EXPECTED)}")
        by = row.get("by")
        if (row.get("expected") == "skip") != ("by" in row) or ("by" in row and (not isinstance(by, list) or not by)):
            out.append(f"{said}: a skip row, and no other, lists in by the blocks that may skip it")
        elif by and (wrong := [b for b in by if b not in skips]):
            out.append(f"{said}: by names {wrong[0]!r}, no block of the first call that skips")
        values = row.get("values", {})
        if not isinstance(values, dict):
            out.append(f"{said}: values is a mapping of blocks to answers")
        else:
            out += [f"{said}: values names {b!r}, no block of the first call" for b in values if b not in first]
            out += [f"{said}: {b} {v!r}, not one of {', '.join(SIDES)}" for b, v in values.items()
                    if not isinstance(v, str) or v not in SIDES]
        if row.get("read", "asked") not in READ_ASKED:
            out.append(f"{said}: read {row['read']!r}, not one of {', '.join(READ_ASKED)}")
        if row.get("no_block_at_yes", True) is not True:
            out.append(f"{said}: no_block_at_yes is true or left out")
    return out


def title_requests(regression: dict) -> list[dict]:
    """What `cli jev-regression run --titles` sends (issue 1699), in the file's order: each title row as the first call
    sends a posting's, `state` with no location, every block of that call asked. {block: titles, id, kind: title,
    expected, row, state}. Assumes title_problems found nothing."""
    return [{"block": TITLES, "id": row["id"], "kind": "title", "expected": row["expected"], "row": row,
             "state": state({"title": row["title"]}, row["company"])} for row in regression[TITLES]]


def _title_outcome(answers: dict, posting_state: dict, blocks: list[dict]) -> dict:
    """One repeat's outcome as the pipeline would take it: {skip, value: the block that rejects and its answer, leans: every
    unsure block, in the file's order, when none does, read: whether the description is then to be read}."""
    if found := read(answers, posting_state, blocks=blocks):
        return {"skip": found["block"], "value": found["value"], "leans": [], "read": False}
    return {"skip": None, "value": None, "leans": [b["id"] for b in leaning(answers, posting_state, blocks)],
            "read": reads(answers, posting_state, blocks) is not None}


def _title_misses(row: dict, answers: dict, got: dict, blocks: list[dict]) -> list[str]:
    """What one repeat got wrong on a pass or a skip row, in words, [] when it came out as written."""
    order = [b["id"] for b in blocks]
    sides = {b["id"]: b["meta"].get("skip") for b in blocks}
    at = lambda name: f"{name} {answers[name]:.2f}"   # noqa: E731
    out = []
    if row["expected"] == "pass" and got["skip"]:
        out.append(f"skipped by {at(got['skip'])}")
    if row["expected"] == "skip":
        if got["skip"] is None:
            out.append("not skipped")
        elif order.index(got["skip"]) > max(order.index(b) for b in row["by"]):
            out.append(f"skipped by {at(got['skip'])}, a block after {' and '.join(row['by'])}")
        if not any(SIDES["yes" if sides[b] == "yes" else "clear no"](answers[b]) for b in row["by"]):
            out.append(f"{' and '.join(at(b) for b in row['by'])}, short of a skip")
    out += [f"{at(b)}, expected {side}" for b, side in (row.get("values") or {}).items() if not SIDES[side](answers[b])]
    if row.get("no_block_at_yes"):
        out += [f"{at(b)}, expected no block at yes" for b in order if sides[b] == "yes" and answers.get(b, 0) >= FLOOR]
    if "read" in row and got["read"] != READ_ASKED[row["read"]]:
        out.append(f"the description read is {'asked' if got['read'] else 'not asked'}, expected {row['read']}")
    return out


def title_bars(results: list[dict], repeat: int) -> dict:
    """Bar 1 of the title rows on a run's results (issue 1699, §2.4, The title rows): every pass and skip row comes out
    as written on each repeat, so one repeat on the wrong side fails it. Each result is title_requests' own with
    `answers`, one mapping a repeat. {result: passes, fails or incomplete, fails: {id: [what was wrong, once]}, missing:
    [ids], leans: {id: [blocks]} (pass rows unsure on some repeat, which fail nothing), back: [the blocks leaned on when
    more than MOST_LEANS rows lean, which go back to Fable], outcomes: {id: [each repeat's]}, every row's}."""
    blocks = categories()
    fails, missing, leans, outcomes = {}, [], {}, {}
    for r in results:
        got = [(a, _title_outcome(a, r["state"], blocks)) for a in r.get("answers") or []]
        outcomes[r["id"]] = [o for _, o in got]
        if r["expected"] == "report":
            continue
        wrong = [w for a, o in got for w in _title_misses(r["row"], a, o, blocks)]
        if wrong:
            fails[r["id"]] = list(dict.fromkeys(wrong))
        elif len(got) < repeat:
            missing.append(r["id"])
        if r["expected"] == "pass" and (unsure := [b for _, o in got for b in o["leans"]]):
            leans[r["id"]] = list(dict.fromkeys(unsure))
    back = list(dict.fromkeys(b for named in leans.values() for b in named)) if len(leans) > MOST_LEANS else []
    return {"result": "fails" if fails else "incomplete" if missing else "passes", "fails": fails, "missing": missing,
            "leans": leans, "back": back, "outcomes": outcomes}
