"""
Turns a recruiter review into a score, a verdict and the fixes. Implements
docs/architecture.md §2.6 ("After the layers").

Moved from tools/score_review.py in step 8a; that script now wraps this
module, and agents/review.py calls it from step 8b. The model never scores (CLAUDE.md);
this does, from the extracted fields, with the weights in §2.6. They are a
first guess. After about 30 applications, compare scores with replies and
re-weight. gut_call is returned beside the score and never enters it.

item_rows unpacks a joined reply into the review_item rows of §1, one per item the
reply answered, each quote checked against the page as printed (build 7.1).
"""

import hashlib
import re

WEIGHTS = {            # sums to 100
    "coverage": 30,    # required items proven in a bullet (summary/skills: half)
    "impact": 15,      # bullets with a measured result and clear context
    "title": 10,       # information only: full points, since tailoring can't change a title
    "level": 10,       # only a posting above the level the page reads as costs anything
    "clarity": 10,     # bullets the hiring manager could explain back
    "ownership": 10,   # evidence of running something live (3 quotes = full)
    "traits": 10,      # through-line traits a cold reader found
    "context": 5,      # unknown employers/projects given their scale
}
LEVELS = ["junior", "mid", "senior", "staff"]
CREDIT = {"bullet": 1.0, "summary": 0.5, "skills": 0.5}   # a scored item's credit by where the page proves it; missing earns 0
LEVEL_PARTS = {0: 1.0, 1: 0.5}   # steps the posting sits above the page's level -> its part; more, or a level not in LEVELS, earns 0
OWNERSHIP_FULL = 3     # quotes of running something live that earn ownership's full points
ERROR_PENALTY, ERROR_CAP = 4, 12
DOUBT_PENALTY, DOUBT_CAP = 2, 8
SEND, REVISE = 75, 60


def item_text(item: dict) -> str:
    """An item as the review reads it, its own verbatim lines joined (build 7.5): a sub-item of a lead_in_each after its
    lead-in, a lead_in_one's lead-in before its alternatives; any other item its text."""
    if item.get("kind") == "each" and item.get("lead_in"):
        return f"{item['lead_in']} {item['text']}"
    if item.get("kind") == "one" and item.get("alternatives"):
        return f"{item['text']} {'; '.join(item['alternatives'])}"
    return item["text"]


def item_ids(items) -> list[str]:
    """Each listed item's ID: its stored one (build 7.5: stable, never renumbered), else its place, R1 first, as a list
    stored before 7.5 kept them."""
    return [item.get("id") or f"R{i}" for i, item in enumerate(items, 1)]


def join_requirements(reply, items):
    """The reply with each requirement's text and section joined back from the posting's list:
    the reader says only where each item is proven. ValueError unless the reply has every
    listed ID exactly once: it can't add, drop or reword one (§2.6)."""
    rows = reply.get("requirements", [])
    ids = [row.get("id") for row in rows]
    wanted = item_ids(items)
    if sorted(ids) != sorted(wanted):
        raise ValueError(f"the review must answer each of {wanted} exactly once, and answered {ids}")
    named = sorted({rid for fix in reply.get("fixes", []) for rid in fix.get("requirements", [])} - set(wanted))
    if named:                                        # a fix names only listed items (§2.6)
        raise ValueError(f"a fix names requirements not on the list: {named}")
    by_id = {row["id"]: row for row in rows}
    joined = [{"id": rid, "text": item_text(item), "kind": item["section"], "evidence": by_id[rid].get("evidence", ""),
               "where": by_id[rid]["where"], "bank_id": by_id[rid].get("bank_id", "")} for rid, item in zip(wanted, items)]
    return {**reply, "requirements": joined}


def bullet_keys_problem(reply, page):
    """The missing, extra and repeated keys of the reply's bullets against the page's, as one sentence, or None."""
    keys = [row.get("id") for row in reply.get("bullets", [])]
    wanted = [b["key"] for b in page]
    missing = [k for k in wanted if k not in keys]
    extra = [k for k in dict.fromkeys(keys) if k not in wanted]
    repeated = [k for k in dict.fromkeys(keys) if keys.count(k) > 1]
    said = [f"{name} {', '.join(map(str, ks))}" for name, ks in (("missing", missing), ("extra", extra), ("repeated", repeated)) if ks]
    return "; ".join(said) or None


def join_bullets(reply, page):
    """The reply with each bullet read's bank ID and first six words joined back from the page's bullets, in print
    order. ValueError unless the reply has every key exactly once: it can't skip, add or repeat a bullet, so impact
    and clarity are shares of the page's bullets (§2.6)."""
    problem = bullet_keys_problem(reply, page)
    if problem:
        raise ValueError(f"the review must read each of the page's {len(page)} bullets once by its key: {problem}")
    by_key = {row["id"]: row for row in reply.get("bullets", [])}
    joined = [{**by_key[b["key"]], "bullet_id": b["id"], "start": " ".join(b["text"].split()[:6])} for b in page]
    return {**reply, "bullets": joined}


def scored_reply(review: dict | None) -> dict:
    """The reply a stored review's score was computed from: `corrected` from build 7.2, the checks in code having
    corrected the model's `reply`; the reply itself for a review stored before (§2.6)."""
    review = review or {}
    return review.get("corrected") or review.get("reply") or {}


CORRECTED_ENGINES = ("v2", "typed")                 # engines whose `reply` holds only votes, their v1 view in `corrected`


def model_reply(review: dict | None) -> dict:
    """The reply a stored review's fixes and bullets are read from: a v1 review's own `reply`; a v2 or typed review's
    `corrected`, which holds them in v1's shape (`as_v1_shape`, `review_typed.as_v1`), its `reply` holding the votes
    (build 7.3; a typed review's, Robin, Nov 12)."""
    review = review or {}
    return (review.get("corrected") if review.get("engine") in CORRECTED_ENGINES else review.get("reply")) or {}


def scored_alike(a: dict | None, b: dict | None) -> bool:
    """Were two stored reviews scored the same way: both through the checks in code, or both before them, and
    neither one whose page couldn't be read to score it (`unscored`) (§2.6)."""
    a, b = a or {}, b or {}
    return (("corrected" in a) == ("corrected" in b) and not a.get("unscored") and not b.get("unscored")
            and a.get("engine", "v1") == b.get("engine", "v1"))   # and by one engine: v1 and v2 never compare (build 7.3)


def measured(bullet):
    """Does this bullet count for impact: a measured result with clear context?"""
    return bullet.get("result") == "measured" and bullet.get("number_context") == "clear"


def clear(bullet):
    """Does this bullet count for clarity: the reviewer read it as clear?"""
    return bullet.get("clear") is True


def scored_requirements(listed):
    """The items coverage scores: the required ones, or the preferred ones when none is required (§2.6)."""
    return [q for q in listed if q.get("kind") == "required"] or [q for q in listed if q.get("kind") == "preferred"]


def level_gap(level):
    """Steps the posting's level sits above the page's, 0 at or below it; None for a level not in LEVELS. A posting
    whose level the checks in code found none for (posting None, from build 7.2) sits above nothing: 0. For a range they
    read, `posting` is its low end, so a page inside or above it costs nothing (§2.6)."""
    if "posting" in level and level["posting"] is None and level.get("page_reads_as") in LEVELS:
        return 0
    try:
        return max(0, LEVELS.index(level.get("posting")) - LEVELS.index(level.get("page_reads_as")))   # triage already accepted a lower one
    except ValueError:
        return None


def frac(items, ok):
    items = list(items)
    return sum(1 for x in items if ok(x)) / len(items) if items else None


def score(r):
    listed = r.get("requirements", [])
    # A posting that lists only preferred items is measured on those (§2.6).
    reqs = scored_requirements(listed)
    bullets = r.get("bullets", [])
    parts = {
        "coverage": (sum(CREDIT.get(q.get("where"), 0.0) for q in reqs) / len(reqs)) if reqs else 1.0,
        "impact": frac(bullets, measured),
        "title": 1.0,
        "level": LEVEL_PARTS.get(level_gap(r.get("level", {})), 0.0),
        "clarity": frac(bullets, clear),
        "ownership": min(len(r.get("ownership", {}).get("evidence", [])), OWNERSHIP_FULL) / OWNERSHIP_FULL,
        "traits": frac(r.get("traits", []), lambda t: bool(t.get("evidence"))),
        "context": frac(r.get("unknown_names", []), lambda u: bool(u.get("context"))),
    }
    parts = {k: (1.0 if v is None else v) for k, v in parts.items()}
    errors, doubts = len(r.get("errors", [])), len(r.get("credibility", []))
    penalty = min(ERROR_PENALTY * errors, ERROR_CAP) + min(DOUBT_PENALTY * doubts, DOUBT_CAP)
    total = round(sum(WEIGHTS[k] * v for k, v in parts.items()) - penalty, 1)
    verdict = "send" if total >= SEND else "revise" if total >= REVISE else "park"
    return {"score": total, "verdict": verdict, "parts": parts, "weights": WEIGHTS, "penalty": penalty,
            "errors": errors, "doubts": doubts,
            "missing": [q["text"] for q in reqs if q.get("where") == "missing"],
            "skills_only": [q["text"] for q in reqs if q.get("where") in ("skills", "summary")],
            "fixes": r.get("fixes", []), "gut_call": r.get("gut_call", {})}


# ---------------------------------------------------------------- the call log (§1, §2.6, build 7.1)


QUOTE_GAP = re.compile(r"\.{3,}|…")                  # where a quote skips words, within one place
QUOTE_PLACES = ";"                                   # where a quote joins words from different places on the page
# left out of the public code: the working candidate's own material
WORD = re.compile(r"[^\W_](?:[^\W_]|[#+])*")
THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")    # 4,000 reads as 4000
PAGE_MARK = re.compile(r"^--- page \d+ ---$")         # review_inputs' page break: added text, never the page
BULLET_MARK = "•"
NOT_COMPARED = re.compile(r"[^0-9a-z]+")
HASH_CHARS = 16                                      # review_item.item_hash and page_hash, and llm_call.schema_hash: 16 hex characters of SHA-256 (§1)


def words(text: str) -> list[str]:
    """Text as the quote check reads it: its words, case gone, × read as x, a thousands comma gone (§1, §2.6)."""
    return WORD.findall(THOUSANDS.sub("", text.replace("×", "x")).casefold())


def compared(text: str) -> str:
    """Text with case, spacing, punctuation and line breaks gone, × read as x: how a frozen page is matched to a labelled one."""
    return NOT_COMPARED.sub("", text.replace("×", "x").casefold())


TYPOGRAPHIC = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "×": "x"})


def strict(text: str) -> str:
    """Text as two copies of one bullet must agree (build 7.4): spacing and case aside, typographic quotes, dashes and ×

left out of the public code: the working candidate's own material
"""
    return " ".join(text.translate(TYPOGRAPHIC).casefold().split())


def strict_equal(page_text: str, bank_text: str) -> bool:
    """Is a printed item the bank's text, strictly (strict), reading a word the PDF broke at a line's end ("re- quests")
    joined or with its hyphen kept, as the printed text may hold either?"""
    want = strict(bank_text)
    got = strict(page_text)
    joined = re.sub(r"(?<=\w)- (?=\w)", "", got)
    kept = re.sub(r"(?<=\w)- (?=\w)", "-", got)
    return want in (got, joined, kept)


def printed_blocks(page_text: str) -> list[str]:
    """The page as printed, its PDF text, cut into its blocks (§1, §2.6): each bullet with its wrapped lines,
    each run of unbroken lines (a role line with its titles beneath, the summary, the skills lines), a
    blank line ending one. The page-break line review_inputs adds is not the page, so it is left out."""
    blocks, lines, bullet = [], [], False

    def close():
        if lines:
            blocks.append("\n".join(lines))
        lines.clear()

    for raw in page_text.splitlines():
        line = raw.rstrip()
        if not line.strip() or PAGE_MARK.match(line.strip()):
            close()                                  # a blank line, or the added page break, ends a block
            bullet = False
        elif line.lstrip().startswith(BULLET_MARK):
            close()                                  # a bullet starts its own block
            lines.append(line.lstrip()[len(BULLET_MARK):].strip())
            bullet = True
        elif bullet and not line[:1].isspace():
            close()                                  # an unindented line after a bullet starts the next block
            lines.append(line.strip())
            bullet = False
        else:
            lines.append(line.strip())               # a wrapped line, or the next line of the same block
    close()
    return blocks


def block_readings(block: str) -> list[list[str]]:
    """A block's words two ways: its lines joined as printed, and with a word hyphenated at a line's end
    joined again, so "re-" and "quests" read as "requests" too."""
    joined = block.replace("\n", " ")
    unbroken = re.sub(r"(?<=[^\W\d_])-\n(?=[^\W\d_])", "", block).replace("\n", " ")
    return [words(joined)] if unbroken == joined else [words(joined), words(unbroken)]


def in_order(pieces: list[list[str]], reading: list[str]) -> bool:
    """Do the pieces appear in `reading` whole and in order, each after the last?"""
    start = 0
    for piece in pieces:
        n = len(piece)
        found = next((i for i in range(start, len(reading) - n + 1) if reading[i:i + n] == piece), None)
        if found is None:
            return False
        start = found + n
    return True


def place_found(place: str, blocks: list[str]) -> bool:
    """One place of a quote: its pieces, split where it skips words, in order within one printed block."""
    pieces = [w for w in (words(piece) for piece in QUOTE_GAP.split(place)) if w]
    return any(in_order(pieces, reading) for block in blocks for reading in block_readings(block))


def quote_verified(quote: str | None, blocks: list[str]) -> int | None:
    """1 when the quote is on the page as printed, 0 when it isn't, None with no words to check (§1, §2.6).

left out of the public code: the working candidate's own material
"""
    places = [place for place in (quote or "").split(QUOTE_PLACES) if words(place)]
    if not places:
        return None
    return int(all(place_found(place, blocks) for place in places))


def text_hash(text: str | None) -> str | None:
    """An item's text as review_item.item_hash holds it, spacing aside: a changed bullet is a new item (§1)."""
    return hashlib.sha256(" ".join(text.split()).encode()).hexdigest()[:HASH_CHARS] if text else None


def page_hash(page_text: str) -> str:
    """The page as printed, exactly, as review_item.page_hash holds it (§1)."""
    return hashlib.sha256(page_text.encode()).hexdigest()[:HASH_CHARS]


YES, NO = "yes", "no"                                # a yes-or-no answer, stored as text (§1)


def years_text(years) -> str:
    """The relevant years as review_item.answer holds them (§1): a number in its shortest form, so 5 and 5.0 are
    both "5" and 5.5 is "5.5"; text, such as "5+", as the reply wrote it, trimmed."""
    if isinstance(years, bool) or not isinstance(years, (int, float)):
        return str(years).strip()
    return f"{years:.10g}"


def yes_no(value: bool) -> str:
    return YES if value else NO


# The factors a v1 review's rows name (§1, §2.6), in the order item_rows writes them.
V1_FACTORS = ("title_read", "title_match", "relevant_years", "requirement", "knockout", "context", "level_posting", "level_page",
              "level_raises", "level_lowers", "result", "number_context", "relevance", "clear", "order", "progression",
              "ownership", "doubt", "trait", "error", "gut_call")


def item_rows(reply: dict, page: list[dict], blocks: list[str]) -> list[dict]:
    """Every item a joined recruiter_review reply answered, as review_item rows without their call:
    {factor, item_key, item_hash, answer, quote, quote_verified, reason, bullet_id}, in V1_FACTORS' order.
    A bullet's read is one row per field it answers, keyed by its bank ID, or its page key where the ID is
    unknown. Every quote is checked against `blocks`, the page as printed, and a verified quote held by one
    printed bullet names that bullet's bank ID in bullet_id (§1, §2.6)."""
    rows = []
    texts = {b["key"]: b for b in page}
    bullets = [(b["id"], [b["text"]]) for b in page if b.get("id") and b["id"] != b["key"]]   # a bank ID, never a page key

    def row(factor, key, item_text, answer, quote=None, reason=None):
        quote = quote or None
        verified = quote_verified(quote, blocks)
        holders = [bid for bid, text in bullets if quote_verified(quote, text) == 1] if verified == 1 else []
        holder = holders[0] if len(holders) == 1 else None                 # held by exactly one printed bullet
        rows.append({"factor": factor, "item_key": key, "item_hash": text_hash(item_text), "answer": answer, "quote": quote,
                     "quote_verified": verified, "reason": reason or None, "bullet_id": holder})

    skim = reply.get("skim", {})
    if skim:
        row("title_read", "skim", skim.get("title_read"), skim.get("title_read"), skim.get("title_evidence"))
        row("title_match", "skim", skim.get("title_read"), skim.get("title_match"), skim.get("title_evidence"))
    if skim.get("relevant_years") is not None:
        row("relevant_years", "skim", None, years_text(skim["relevant_years"]))
    for i, q in enumerate(reply.get("requirements", []), 1):
        row("requirement", q.get("id") or f"R{i}", q.get("text"), q.get("where"), q.get("evidence"), q.get("reason"))
    for k in reply.get("knockouts", []):
        row("knockout", k.get("text"), k.get("text"), yes_no(k.get("on_page")), k.get("evidence"), k.get("note"))
    for u in reply.get("unknown_names", []):
        row("context", u.get("name"), u.get("name"), yes_no(bool(u.get("context"))), u.get("context"))
    level = reply.get("level", {})
    if level:
        row("level_posting", "posting", None, level.get("posting"))
        row("level_page", "page", None, level.get("page_reads_as"))
        for quote in level.get("raises", []):
            row("level_raises", None, quote, YES, quote)
        for quote in level.get("lowers", []):
            row("level_lowers", None, quote, YES, quote)
    for b in reply.get("bullets", []):
        printed = texts.get(b.get("id"), {})
        key, text = b.get("bullet_id") or printed.get("id") or b.get("id"), printed.get("text")
        row("result", key, text, b.get("result"))
        row("number_context", key, text, b.get("number_context"))
        row("relevance", key, text, b.get("relevance"))
        row("clear", key, text, yes_no(b.get("clear") is True), reason=b.get("unclear_because"))
    for o in reply.get("order", []):
        row("order", o.get("role"), o.get("role"), str(o.get("position")), o.get("most_relevant"))
    progression = reply.get("progression", {})
    for quote in progression.get("evidence", []):
        row("progression", None, quote, YES, quote, progression.get("read"))
    if progression and not progression.get("evidence"):
        row("progression", None, progression.get("read"), NO, reason=progression.get("read"))
    for quote in reply.get("ownership", {}).get("evidence", []):
        row("ownership", None, quote, YES, quote)
    for missing in reply.get("ownership", {}).get("missing", []):
        row("ownership", None, missing, NO, reason=missing)
    for d in reply.get("credibility", []):
        row("doubt", None, d.get("quote"), YES, d.get("quote"), d.get("concern"))
    for t in reply.get("traits", []):
        row("trait", t.get("trait"), t.get("trait"), yes_no(bool(t.get("evidence"))), t.get("evidence"))
    for e in reply.get("errors", []):
        row("error", None, e.get("quote"), e.get("problem"), e.get("quote"))
    gut = reply.get("gut_call", {})
    if gut:
        row("gut_call", "page", None, gut.get("interview"), reason=gut.get("reason"))
    return rows


# ---------------------------------------------------------------- the v2 engine's score (§2.6, The review, v2; build 7.3)

# Robin's reweighting (Nov 5 and 6): the title a screen at 0, so the most a page scores is 90 and the lines are 65 and
# 50; the other weights are v1's until 7.4 chooses them from candidate sets by agreement with his labels.
WEIGHTS_V2 = {"coverage": 30, "impact": 15, "title": 0, "level": 10, "clarity": 10, "ownership": 10, "traits": 10, "context": 5}
MOST_V2 = sum(WEIGHTS_V2.values())                   # 90
SEND_V2, PARK_V2 = 65, 50                            # send from 65 with no gate; park under 50; on the reading policy.review_reading names
ELSEWHERE_CREDIT = 0.5                               # met elsewhere on the page: provisional until 7.4 sets it from the labels
CREDIT_V2 = {"shown": 1.0, "named": 0.5, "elsewhere": ELSEWHERE_CREDIT, "missing": 0.0}
YEARS_PENALTY, YEARS_CAP = 2, 6                      # per whole year short of the posting's years, from a year; provisional until 7.4
YES_GOOD = {"yes": 1.0, "no": 0.0}                   # outcome, clear, ownership, a trait: yes earns the item
YES_BAD = {"yes": 0.0, "no": 1.0}                    # a doubt, a listed pair: yes costs the page
# A doubt's and a pair's concern when its vote gave no reason, the brief wording's (#133): what code knows, in words.
DOUBTED = "The reviewer doubts these words."
PAIRED = {"contradict": "These two items contradict each other.", "repeat": "These two items repeat each other."}
V2_FACTORS = ("requirement", "trait", "consistency", "outcome", "clear", "ownership", "doubt", "fix")
# A missing required item is no gate (Robin, Nov 6: "It should say that you miss it and decrease the score that's it,
# there will be no block label on that"): the review names it and coverage lowers the score. ALL_GATES keeps it for a
# calibration that weighs the old rule (build 7.4).
GATES = ("inflated_number", "date_conflict", "duplicate", "spelling", "core_doubt")
ALL_GATES = ("missing_requirement", *GATES)
GATE_OF = {"number": "inflated_number", "metric_values": "inflated_number", "date_conflict": "date_conflict",
           "duration": "date_conflict", "duplicate_result": "duplicate", "duplicate_metric": "duplicate", "spelling": "spelling"}
READINGS = ("point", "low", "high")                  # the score, the pessimistic and the optimistic reading of every tally
# policy.review_reading's words for them, the reading a v2 verdict reads (Robin, Nov 7: plain unless chosen).
VERDICT_READINGS = {"plain": "score", "cautious": "pessimistic", "hopeful": "optimistic"}


def lines(engine: str | None) -> tuple[float, float]:
    """(send, the line under which a page parks) for an engine: v1's 75 and 60, v2's 65 and 50 (§2.6)."""
    return (SEND_V2, PARK_V2) if engine == "v2" else (SEND, REVISE)


def tally(answers: list[str], credit: dict, full: int | None = None) -> dict:
    """One item's votes, each already corrected by code (§2.6, The review, v2): the majority answer (more than half the
    votes) or None; uncertain when the leader leads the next answer by one vote or less (2-1 after three, 3-2 after
    five), there is no majority, or it has fewer than three votes (a vote left unanswered, 2026-11-07); `unanswered`
    with none at all, an item every share leaves out (answered); and the item's credit three ways: `point` the
    majority's (the median credit with none), `low` the worst answer any vote gave when uncertain, `high` the best, a
    certain item's being its majority's. `full` is how many votes the item was asked, FULL_VOTES unless the typed
    review's adaptive votes settled it at two (policy.review_votes, issue 135): two agreeing votes, neither's quote
    failing, are then a whole tally, not one missing a vote."""
    counts = {}
    for a in answers:
        counts[a] = counts.get(a, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: -kv[1])
    n = len(answers)
    lead = ranked[0][1] if ranked else 0
    second = ranked[1][1] if len(ranked) > 1 else 0
    majority = ranked[0][0] if ranked and 2 * lead > n else None
    uncertain = majority is None or lead - second <= 1 or n < (FULL_VOTES if full is None else full)
    values = sorted(credit[a] for a in answers)
    point = credit[majority] if majority is not None else (values[(len(values) - 1) // 2] + values[len(values) // 2]) / 2 if values else 0.0
    return {"answer": majority, "votes": counts, "n": n, "uncertain": uncertain, "point": point, "unanswered": n == 0,
            "low": values[0] if uncertain and values else point, "high": values[-1] if uncertain and values else point}


FULL_VOTES = 3                                       # a tally of fewer votes is uncertain: one went unanswered (2026-11-07)


def answered(t: dict | None) -> bool:
    """Has an item's question a vote? An item left unanswered after its re-asks has an empty tally, or, a bullet's verdict,
    none: it counts in no share, never full credit and never zero (2026-11-07)."""
    return t is not None and t.get("n", 1) > 0


def credit_of(t: dict | None, reading: str, absent: float = 1.0) -> float:
    return absent if t is None else t[reading]


def _share(values: list[float]) -> float:
    return sum(values) / len(values) if values else 1.0


def years_penalty(checks: dict) -> float:
    """Points off for a page short of the posting's years: nothing under a year short, else YEARS_PENALTY per whole year,
    at most YEARS_CAP (§2.6, Robin's years rule)."""
    short = (checks.get("years") or {}).get("short_months") or 0
    return 0.0 if short < 12 else float(min(YEARS_PENALTY * (short // 12), YEARS_CAP))


def seniority(checks: dict) -> tuple[float, float]:
    """(the level part, the years penalty); see seniority_rule."""
    return seniority_rule(checks)


def seniority_rule(checks: dict) -> tuple[float, float]:
    """(the level part, the years penalty) for v2, one seniority gap charged once (§2.6, The review, v2): a posting one level
    above the page keeps half the level points, two or more none, at or below it all, a posting below the page flagged
    and never charged (Robin's B, as amended); a page short of the posting's years pays the years penalty; when the
    posting's level is above the page's, only the larger of the level's loss and the years penalty is charged. A page
    whose level can't be read, its work roles unread, keeps its level points and pays no years penalty, and is flagged
    (build 7.4: its years can't be read either)."""
    years = years_penalty(checks)
    steps = checks.get("level_steps")
    if steps is None:
        return 1.0, 0.0
    part = LEVEL_PARTS.get(max(0, steps), 0.0)
    if steps > 0:
        if years >= (1.0 - part) * WEIGHTS_V2["level"]:
            part = 1.0                               # the years shortfall is the larger charge
        else:
            years = 0.0                              # the level's loss is
    return part, years


def seniority_detail(checks: dict) -> dict:
    """How the seniority rule read this page, for the Scorecard (§2.6, §6): the steps the posting sits above the page
    (None when the page's level can't be read), the months short of its years, the level's loss and the years penalty
    the rule weighed, and which it charged: "level", "years" or "none"."""
    steps = checks.get("level_steps")
    part, years = seniority(checks)
    due = years_penalty(checks) if steps is not None else 0.0
    loss = (1.0 - LEVEL_PARTS.get(max(0, steps), 0.0)) * WEIGHTS_V2["level"] if steps is not None else 0.0
    charged = "years" if years else "level" if part < 1.0 else "none"
    return {"steps": steps, "unread": steps is None, "short_months": (checks.get("years") or {}).get("short_months") or 0,
            "posting_years": (checks.get("years") or {}).get("posting"), "level_loss": loss, "years_due": due, "charged": charged}


def scored_v2(requirements: list[dict]) -> list[dict]:
    """The items v2's coverage counts: the required ones, or the preferred ones when none is required, as v1."""
    return [q for q in requirements if q["kind"] == "required"] or [q for q in requirements if q["kind"] == "preferred"]


def votes_of(t: dict) -> list[str]:
    """A tally's votes back as a list of answers, to tally them again under other credits."""
    return [a for a, n in (t.get("votes") or {}).items() for _ in range(n)]


def reading_of(judged: dict, reading: str, credits: dict | None = None) -> dict:
    """One reading of a judged page: its factor parts and the items it counts against the page (§2.6). `credits` re-tallies
    each requirement's votes under other credits (build 7.4: --from scores under the scoring in force)."""
    checks = judged["checks"]
    credits = credits or CREDIT_V2
    reqs = [{**q, "tally": tally(votes_of(q["tally"]), credits)} if q["tally"].get("votes") else q for q in scored_v2(judged["requirements"])]
    bullets = judged["bullets"]
    measured_ = [b for b in bullets if not b.get("credential")]
    clear_items = bullets + judged.get("summary", [])
    # Each share over the items that question answered: an item left unanswered is in none of them (2026-11-07). A
    # factor whose question had items and answered none is unscored, read at 0 here in every reading (judged_factors).
    parts = {
        "coverage": _share([credit_of(q["tally"], reading, 0.0) for q in reqs if answered(q["tally"])]),
        "impact": _share([credit_of(b["outcome"], reading) for b in measured_ if answered(b.get("outcome"))]),
        "title": 1.0,
        "level": seniority(checks)[0],
        "clarity": _share([credit_of(b["clear"], reading) for b in clear_items if answered(b.get("clear"))]),
        "ownership": min(sum(credit_of(b["ownership"], reading, 0.0) for b in bullets if answered(b.get("ownership"))), OWNERSHIP_FULL) / OWNERSHIP_FULL,
        "traits": _share([credit_of(t["tally"], reading) for t in judged.get("traits", []) if answered(t["tally"])]),
        "context": _share([1.0 if c.get("scaled") else 0.0 for c in checks.get("context", [])]),
    }
    unscored = unscored_questions(judged)
    for factor in unscored:
        if factor in parts:
            parts[factor] = 0.0                      # a failed question never raises the shown score
    doubts = [d for d in clear_items if d.get("doubt") is not None and credit_of(d["doubt"], reading) < 1.0 and d.get("doubt_verified")]
    pairs = [p for p in judged.get("pairs", []) if credit_of(p["tally"], reading) < 1.0 and p.get("verified")]
    return {"parts": parts, "doubts": doubts, "pairs": pairs, "unscored": unscored}


# The factors a question scores, and the doubt question, which gates and costs but holds no part.
SCORED_QUESTIONS = ("coverage", "impact", "clarity", "ownership", "traits")


def unscored_questions(judged: dict) -> list[str]:
    """The questions that had items to judge and answered none of them, for this page: coverage (the scored
    requirements), impact (bullets that aren't credential lines), clarity (bullets and summary sentences), ownership
    (bullets), traits, and doubt (bullets and summary sentences). A question with no items to judge is not among them:
    a posting with no list costs nothing (Claude's rule under Robin's Nov 7 delegation of the verdict design)."""
    bullets = judged["bullets"]
    clear_items = bullets + judged.get("summary", [])
    asked = {
        "coverage": [q["tally"] for q in scored_v2(judged["requirements"])],
        "impact": [b.get("outcome") for b in bullets if not b.get("credential")],
        "clarity": [b.get("clear") for b in clear_items],
        "ownership": [b.get("ownership") for b in bullets],
        "traits": [t["tally"] for t in judged.get("traits", [])],
        "doubt": [b.get("doubt") for b in clear_items],
    }
    return [q for q, items in asked.items() if items and not any(answered(x) for x in items)]


def unanswered_items(judged: dict) -> list[dict]:
    """Every item a question left without a vote after its re-asks, {item, question}: requirements and traits by their
    tallies, each bullet and summary sentence by the questions it is asked (an outcome only of a bullet that isn't a
    credential line, ownership only of a bullet); left out of every share, and listed (2026-11-07)."""
    out = [{"item": q["id"], "question": "requirement"} for q in judged["requirements"] if not answered(q["tally"])]
    out += [{"item": t["key"], "question": "trait"} for t in judged.get("traits", []) if not answered(t["tally"])]
    for b in judged["bullets"]:
        asked = ([] if b.get("credential") else ["outcome"]) + ["clear", "ownership", "doubt"]
        out += [{"item": b.get("id") or b["key"], "question": f} for f in asked if not answered(b.get(f))]
    for s in judged.get("summary", []):
        out += [{"item": s["key"], "question": f} for f in ("clear", "doubt") if not answered(s.get(f))]
    return out


def scoring_v2(weights: dict | None = None, credits: dict | None = None, lines: tuple | None = None, gates: tuple | None = None,
               reading: str | None = None) -> dict:
    """The scoring a v2 score is computed under, today's where an argument is None (§2.6, build 7.4): the reading its
    verdict reads policy.review_reading's, plain when absent."""
    if reading is None:
        from jobagent import llm
        reading = llm.review_reading()
    if reading not in VERDICT_READINGS:
        raise ValueError(f"reading {reading!r}: one of {', '.join(VERDICT_READINGS)}")
    return {"weights": dict(weights or WEIGHTS_V2), "credits": dict(credits or CREDIT_V2), "lines": list(lines or (SEND_V2, PARK_V2)),
            "gates": list(GATES if gates is None else gates), "reading": reading}


def unanimous(t: dict) -> bool:
    """Did every vote of a tally answer yes, three of three?"""
    return t.get("n", 0) > 0 and (t.get("votes") or {}).get("yes", 0) == t["n"]


def score_v2(judged: dict, *, weights: dict | None = None, credits: dict | None = None, lines: tuple | None = None,
             gates: tuple | None = None, reading: str | None = None) -> dict:
    """The v2 score of a judged page, Python's, never the model's (§2.6, The review, v2): coverage by CREDIT_V2,
    impact over the bullets that aren't credential lines, clarity over every bullet and summary sentence, ownership,
    traits, context and level as v1 reads them, title a screen at 0; errors from code, spelling among them, -4 each
    at most 12, a verified doubt or a listed pair -2 each at most 8, the years shortfall; the score from each item's
    majority, the pessimistic and optimistic readings from each uncertain item's worst and best vote. Gates, read
    pessimistically: an error of the number, date, duplicate or spelling checks, a doubt on a summary sentence or on a
    bullet that is some required item's only proof, two bullets every vote lists as repeating each other (`duplicate`);
    a missing required item is named and lowers coverage, never a gate (Robin, Nov 6). send needs no gate and a score of
    SEND_V2 on the verdict's reading, park a score under PARK_V2 on it, else revise; the reading is plain unless
    policy.review_reading chooses the cautious or hopeful one, all three computed and kept either way (Robin, Nov 7).
    `borderline` tags a page whose cautious and hopeful scores fall on opposite sides of a line; it never changes the
    verdict. Each argument, given, replaces today's (`scoring_v2`): 7.4's --from and 7.6 score stored pages under
    candidate scorings."""
    from jobagent.verify import review_checks
    scoring = scoring_v2(weights, credits, lines, gates, reading)
    weights, credits, (send, park) = scoring["weights"], scoring["credits"], scoring["lines"]
    checks = judged["checks"]
    errors = review_checks.errors_of(checks.get("findings", []), review_checks.ERRORS_V2)
    error_pen = min(ERROR_PENALTY * len(errors), ERROR_CAP)
    years_pen = seniority(checks)[1]
    totals, read = {}, {}
    full = {}                                        # each reading with every unscored factor at full credit
    for reading in READINGS:
        r = read[reading] = reading_of(judged, reading, credits)
        doubts = len(r["doubts"]) + len(r["pairs"])
        penalty = error_pen + min(DOUBT_PENALTY * doubts, DOUBT_CAP) + years_pen
        totals[reading] = round(sum(weights.get(k, 0) * v for k, v in r["parts"].items()) - penalty, 1)
        full[reading] = round(totals[reading] + sum(weights.get(f, 0) for f in r["unscored"] if f in r["parts"]), 1)
    unscored = read["point"]["unscored"]
    reqs = scored_v2(judged["requirements"])
    gates = []
    if "missing_requirement" in scoring["gates"]:  # the old rule, only when a scoring asks for it
        for q in reqs:
            if q["kind"] == "required" and credit_of(tally(votes_of(q["tally"]), credits) if q["tally"].get("votes") else q["tally"], "low", 0.0) == 0.0:
                gates.append({"gate": "missing_requirement", "said": f"A required item may be missing: '{q['text']}'."})
    for e in errors:
        if GATE_OF[e["check"]] in scoring["gates"]:
            gates.append({"gate": GATE_OF[e["check"]], "said": e["problem"]})
    sole = {q["proof"][0] for q in reqs if q["kind"] == "required" and q.get("tally", {}).get("answer") == "shown" and len(q.get("proof") or []) == 1}
    for d in read["point"]["doubts"]:               # a majority doubt whose quote verifies (§2.6)
        if (d.get("kind") == "summary" or d.get("at") in sole) and "core_doubt" in scoring["gates"]:
            gates.append({"gate": "core_doubt", "said": f"A doubt about a core claim: '{d.get('doubt_quote') or d['text'][:80]}'."})
    bullet_keys = {b["key"] for b in judged["bullets"]}
    for p in judged.get("pairs", []):              # two bullets repeating each other, every vote agreeing: revised before it's sent
        if (p["kind"] == "repeat" and p.get("verified") and set(p["keys"]) <= bullet_keys and unanimous(p["tally"])
                and "duplicate" in scoring["gates"]):
            gates.append({"gate": "duplicate", "said": f"Two bullets repeat one achievement: '{p.get('quote', '')}'."})
    point = read["point"]
    pen_doubts = len(point["doubts"]) + len(point["pairs"])
    scores = {"score": totals["point"], "pessimistic": totals["low"], "optimistic": totals["high"]}
    at_full = {"score": full["point"], "pessimistic": full["low"], "optimistic": full["high"]}
    key = VERDICT_READINGS[scoring["reading"]]
    # Both bounds on the verdict's reading: send only as it stands with each unscored factor at 0, park only with each at
    # full credit; a page whose doubt question answered nothing is never sent, since a gate may have been missed.
    verdict = verdict_v2(scores[key], gates, (send, park), at_full=at_full[key], sendable="doubt" not in unscored)
    unread = checks.get("level_steps") is None and bool(checks.get("page_level"))
    flags = [f for f in (checks.get("title", {}).get("match") == "mismatch" and "title_mismatch", checks.get("level_flag"),
                         unread and "page_level_unread", bool(unscored) and "unscored") if f]
    uncertain = sum(1 for q in judged["requirements"] if q["tally"]["uncertain"])
    uncertain += sum(1 for b in judged["bullets"] + judged.get("summary", []) for f in ("outcome", "clear", "ownership", "doubt")
                     if b.get(f) is not None and b[f]["uncertain"])
    uncertain += sum(1 for t in judged.get("traits", []) if t["tally"]["uncertain"]) + sum(1 for p in judged.get("pairs", []) if p["tally"]["uncertain"])
    return {"engine": "v2", "score": totals["point"], "pessimistic": totals["low"], "optimistic": totals["high"], "verdict": verdict,
            "gates": gates, "parts": point["parts"], "weights": weights, "most": sum(weights.values()), "scoring": scoring,
            "reading": scoring["reading"], "borderline": straddles(totals["low"], totals["high"], (send, park)),
            "penalty": round(error_pen + min(DOUBT_PENALTY * pen_doubts, DOUBT_CAP) + years_pen, 1),
            "errors": len(errors), "doubts": pen_doubts, "years_penalty": years_pen, "uncertain": uncertain, "flags": flags,
            "seniority": seniority_detail(checks),
            "unanswered": unanswered_items(judged),
            "unscored": [{"question": q, "at_zero": totals["point"],
                          "at_full": round(totals["point"] + weights.get(q, 0), 1) if q in point["parts"] else totals["point"]}
                         for q in unscored],
            "at_full": at_full,
            "missing": [q["text"] for q in reqs if q["tally"]["answer"] == "missing"],
            "skills_only": [q["text"] for q in reqs if q["tally"]["answer"] == "named"],
            "elsewhere": [q["text"] for q in reqs if q["tally"]["answer"] == "elsewhere"],
            "fixes": judged.get("fixes", []), "gut_call": {}}


def verdict_v2(score: float, gates: list, lines: tuple = (SEND_V2, PARK_V2), *, at_full: float | None = None,
               sendable: bool = True) -> str:
    """send with no gate and a score of the send line or more; park with a score under the park line; else revise, the
    score the one policy.review_reading names, plain by default (§2.6, The review, v2; Robin, Nov 7). With unscored
    factors, `score` reads each at 0 and `at_full` each at full credit: send needs the first to send, park the second
    to park; `sendable` False (the doubt question answered nothing) never sends (Claude's rule under Robin's Nov 7
    delegation of the verdict design)."""
    send, park = lines
    at_full = score if at_full is None else at_full  # with nothing unscored, both bounds are the score
    if sendable and not gates and score >= send:
        return "send"
    return "park" if at_full < park else "revise"


def straddles(pessimistic: float, optimistic: float, lines: tuple = (SEND_V2, PARK_V2)) -> list[dict]:
    """The lines a page's cautious and hopeful scores fall on opposite sides of, each {line: send or park, at}: the
    borderline tag, a warning shown wherever the verdict shows, never a rule (Robin, Nov 7)."""
    return [{"line": name, "at": line} for name, line in zip(("send", "park"), lines) if pessimistic < line <= optimistic]


V2_WHERE = {"shown": "bullet", "named": None, "elsewhere": "elsewhere", "missing": "missing"}


def as_v1_shape(judged: dict, computed: dict) -> dict:
    """A v2 review as a v1 reply, so every reader of scored_reply and the Scorecard reads it unchanged (§2.6): each
    requirement's `where` (bullet, summary or skills by its place, elsewhere, missing) and quote from its majority, each
    bullet's result, number context and clarity from its verdicts, ownership's quotes, the counted doubts, traits,
    code's errors (spelling among them), level and title from the checks."""
    from jobagent.verify import review_checks
    checks = judged["checks"]
    reqs = []
    for q in judged["requirements"]:
        ans, pick = q["tally"]["answer"], q.get("pick") or {}
        where = V2_WHERE.get(ans, "missing") if ans else "uncertain"
        if ans == "named":
            where = "skills" if any(p["kind"] == "skills" for p in pick.get("places", [])) else "summary"
        reqs.append({"text": q["text"], "kind": q["kind"], "evidence": "; ".join(p["place"] for p in pick.get("places", [])),
                     "where": where, "bank_id": "", "uncertain": q["tally"]["uncertain"], "votes": q["tally"]["votes"]})
    yes = lambda t: t is not None and t["answer"] == "yes"
    bullets = [{"id": b["key"], "bullet_id": b.get("id"), "start": " ".join(b["text"].split()[:6]),
                "result": "measured" if yes(b.get("outcome")) else ("none" if b.get("outcome") is not None else "stated"),
                "number_context": "clear" if yes(b.get("outcome")) else "none", "relevance": "high",
                "clear": yes(b.get("clear")), "unclear_because": "" if yes(b.get("clear")) else (b.get("clear_reason") or ""),
                "credential": bool(b.get("credential"))} for b in judged["bullets"]]
    point = reading_of(judged, "point")
    doubts = [{"quote": d.get("doubt_quote") or d["text"], "concern": d.get("doubt_reason") or DOUBTED} for d in point["doubts"]]
    doubts += [{"quote": p["quote"], "concern": f"{p['kind']}: {p['reason']}" if p.get("reason") else PAIRED.get(p["kind"], p["kind"])}
               for p in point["pairs"]]
    errors = review_checks.errors_of(checks.get("findings", []), review_checks.ERRORS_V2)
    title = checks.get("title", {})
    return {"skim": {"pitch": "", "title_read": title.get("page_title") or "", "title_match": title.get("match") or "",
                     "title_evidence": title.get("page_title") or "", "relevant_years": (checks.get("years") or {}).get("page"), "missed": []},
            "requirements": reqs, "knockouts": [], "bullets": bullets, "order": [], "progression": {"read": "", "evidence": []},
            "unknown_names": [{"name": c["name"], "context": "scaled" if c.get("scaled") else ""} for c in checks.get("context", [])],
            "level": {"posting": checks["posting_level"]["level"], "posting_range": checks["posting_level"]["range"],
                      "page_reads_as": checks["page_level"]["level"], "raises": [], "lowers": [],
                      "basis": [b for b in (checks["posting_level"]["basis"], checks["page_level"]["basis"]) if b]},
            "ownership": {"evidence": [b["text"] for b in judged["bullets"] if yes(b.get("ownership"))], "missing": []},
            "credibility": doubts,
            "traits": [{"trait": t["trait"], "evidence": (t.get("pick") or {}).get("quote", "") if yes(t["tally"]) else ""} for t in judged.get("traits", [])],
            "errors": [{"quote": e["quote"], "problem": e["problem"]} for e in errors],
            "readings": judged.get("readings", []), "fixes": judged.get("fixes", []), "gut_call": {}}
