"""
The typed review's score. Implements docs/architecture.md §2.6 ("The review, typed", build 7.6).

Python's, never the model's: 100 minus deductions, using Robin's values (TYPED_VALUES), from the posting's extracted
list (build 7.5: each item's type, section, core and stable ID) and the review's corrected answers.

  typed_status   one vote on a technical, domain, scale or track-record item as code corrects it: never raised
  typed_score    the score, its cautious and hopeful readings, each deduction and bonus in words, and the blocks
  years_check    a years item against the record (verify/record.py): 2 per whole year short, nothing under a year
  education_check an education item against the profile's degrees

Checks by type: technical, domain, scale and track record are asked (shown, named or missing); years and education are
code's; soft and mixed are read once from the whole page; logistics and mission are never scored.
"""

import re

from jobagent.verify import plain, record, review_checks

TYPED_VALUES = {
    "core_miss": 18.0,          # each core item missing
    "required_pool": 25.0,      # the other required items share it ...
    "required_cap": 8.0,        # ... at most this much each
    "named": 0.10,              # "named" costs this share of a miss, and earns this share of a bonus
    "soft_pool": 3.0,           # soft and mixed items share it
    "preferred_bonus": 2.5,     # preferred items share it, as a bonus; the shown score is at most 100, the real one kept
    "years_per_year": 2.0,      # per whole year short, from a year short; under a year costs nothing; no cap
    "repeat": 10.0,             # each pair of bullets repeating each other, and a must-revise fix
    "summary_copy": 3.0,        # each summary sentence copying a bullet's numbers or wording
    "unclear": 1.0,             # each unclear bullet ...
    "unclear_cap": 5.0,         # ... at most this much in all
}
# What the extraction's core flag does (Robin, Nov 9):
#   "park"  core judged and scored (5e54a3c): a core miss costs 18 and, under the core park rule, parks the page;
#   "off"   core ignored (07:24, d9d3f57): every required item counts the same, and the park decision is the score rule;
#   "flag"  must-haves flag, never park (08:09): scored as "off", and a required core item missing with no counted fix
#           proving it is a must-have gap, stored on the verdict: a page with a gap is revise, never send and never
#           parked for it; he makes the park call.
CORE_MODES = ("off", "park", "flag")
CORE_MODE = "flag"


def judged_core(item: dict) -> bool:
    """Is this item scored as core (the 18-point miss, out of the required pool): only under CORE_MODE "park"."""
    return CORE_MODE == "park" and bool(item.get("core"))


def core_flag(item: dict) -> bool:
    """The extraction's core flag where a must-have is read (a gap, the summary rule, the view): never under "off"."""
    return CORE_MODE != "off" and bool(item.get("core"))


def summary_rule_texts(items: list[dict]) -> list[str]:
    """The item texts a summary may name its tools from (the summary rule, Robin, Nov 8): the core items' (Robin, Nov 9,
    08:09: core read again), or every required item's under CORE_MODE "off", all of them counting the same."""
    from jobagent.verify import review_score
    return [review_score.item_text(it) for it in items
            if (core_flag(it) if CORE_MODE != "off" else it.get("section") == "required")]


SEND_TYPED, PARK_TYPED = 75.0, 60.0                  # the send line stays 75 until his labels hold at least 8 sends (Robin, Nov 8)
ASKED = ("technical", "domain", "scale", "track_record")   # the types the requirements question asks
SOFT = ("soft", "mixed")                             # read once from the whole page, at low weight
CODE = ("years", "education")                        # computed by code from the record, never asked
NOT_SCORED = ("logistics", "mission")                # never scored
ORDER = ("missing", "named", "shown")                # worst first, for the cautious and hopeful readings
READINGS = {"score": "plain", "pessimistic": "cautious", "optimistic": "hopeful"}
BLOCK_OF = {"number": "inflated_number", "metric_values": "inflated_number", "date_conflict": "date_conflict",
            "duration": "date_conflict", "duplicate_result": "duplicate", "duplicate_metric": "duplicate", "spelling": "spelling"}


def typed_status(model: str, quote: str | None, printed: list[dict], type_: str | None = None) -> dict:
    """One vote as code corrects it (§2.6, The review, typed): "shown" stands only when its quote verifies inside a bullet;
    a quote found only in the skills, summary or header makes it "named"; a quote found nowhere makes it "missing"; a
    "named" vote needs its quote found somewhere. Code never raises an answer: nothing turns a hedge into "shown"
    because of where its quote sits (v2-c2: 49 over-credits came from that). A track-record item is shown too by a quote
    in the publications line or list (the plan, and the codebook)."""
    places = review_checks.quote_places(quote, printed)
    bullets = sorted({p["at"] for p in places if p["kind"] == "bullet"})
    published = type_ == "track_record" and any(p["kind"] == "publication" for p in places)
    if model == "shown" and (bullets or published):
        status = "shown"
    elif model in ("shown", "named") and places:
        status = "named"
    else:
        status = "missing"
    return {"status": status, "model": model, "places": places, "bullets": bullets if status == "shown" else []}


LIST_HEADER, ITEMS_HEADER = "== The posting's requirement list ==", "== The page's items, keyed, in print order =="


def block_list(block: str) -> dict:
    """{id: text} of a page block's requirement list, its 'R1 [required] text' lines."""
    part = block.split(LIST_HEADER, 1)[1].split(ITEMS_HEADER, 1)[0] if LIST_HEADER in block else ""
    return {m[1]: m[2] for m in (re.match(r"^(\S+) \[(?:required|preferred)\] (.*)$", ln) for ln in part.strip().splitlines()) if m}


def check_block(block: str, items: list[dict], page: str) -> None:
    """The guard before any typed call (Robin, Nov 8): every asked item's ID is in the block's requirement list with its
    exact text, and the list holds no other ID. ValueError naming the page and the first differing ID; nothing is sent."""
    from jobagent.verify import review_score
    got = {k: " ".join(v.split()) for k, v in block_list(block).items()}
    want = {q["id"]: " ".join(review_score.item_text(q).split()) for q in items}   # whitespace collapsed, as the block writes it
    for rid in [*want, *got]:
        if got.get(rid) != want.get(rid):
            raise ValueError(f"{page}: the block's requirement list differs from the asked items at {rid} "
                             f"(block {got.get(rid)!r}, asked {want.get(rid)!r}); nothing sent")


def answer_of(votes: dict, reading: str) -> str:
    """An item's answer on a reading from its votes ({answer: count}): plain its majority, else the middle answer;
    cautious the worst any vote gave when the votes split, hopeful the best."""
    given = sorted((a for a, n in votes.items() for _ in range(n)), key=ORDER.index)
    if not given:
        return "missing"
    split = len(set(given)) > 1
    if reading == "cautious" and split:
        return given[0]
    if reading == "hopeful" and split:
        return given[-1]
    top = max(votes.items(), key=lambda kv: kv[1])
    return top[0] if 2 * top[1] > len(given) else given[(len(given) - 1) // 2]


def years_check(item: dict, ctx: dict) -> dict:
    """A years item against the record: its minimum read from its text by code (review_checks.experience_years), its skill
    the extraction's `years_skill`; the shortfall, the cost (2 per whole year short, nothing under a year, no cap), and
    whether a higher preferred number (`preferred_years`) is met. Unread when the item states no number."""
    if "years_skill_unverified" in (item.get("flags") or []):   # its skill's words failed: unread, never general years
        return {"read": False, "cost": 0.0, "why": "its skill's words aren't the item's"}
    found = review_checks.experience_years(item.get("text") or "")
    years = [y for y in found if y["unit"] == "year"]
    if not years:
        return {"read": False, "cost": 0.0, "why": "states no number of years"}
    minimum = years[0]["low"]
    skill = (item.get("years_skill") or "").strip()
    kind = item.get("experience_kind") if item.get("experience_kind") in record.EXPERIENCE_KINDS else "any"
    if skill:                                        # Robin's own figure from the skills block, or unread (Nov 8)
        listed = record.skill_years(skill, ctx["claims"])
        if listed is None:
            return {"read": False, "cost": 0.0, "skill": skill, "flag": "years_skill_not_listed",
                    "why": f"{skill} isn't in the skills block"}
        months, absent = round(listed["years"] * 12), False
    else:
        months, absent = record.record_months(ctx["claims"], kind, ctx.get("today"))["months"], False
    short = max(0, minimum * 12 - months)
    cost = 0.0 if short < 12 else TYPED_VALUES["years_per_year"] * (short // 12)
    preferred = item.get("preferred_years")
    return {"read": True, "minimum": minimum, "skill": skill or None, "kind": None if skill else kind, "months": months,
            "absent": absent, "short_months": short,
            "cost": cost, "preferred": preferred, "preferred_met": bool(preferred) and preferred > minimum and months >= preferred * 12}


def education_check(item: dict, ctx: dict) -> dict:
    """An education item against the profile's degrees: met when his highest degree reaches the extraction's
    `degree_floor` (a degree in progress counting when `in_progress_ok`); unread with no floor."""
    floor = item.get("degree_floor")
    if floor not in record.DEGREES:
        return {"read": False, "met": None, "why": "names no degree floor"}
    if ctx.get("profile") is None:
        raise ValueError("an education item needs config/profile.yaml's record block (§7, rule 6)")
    have = record.highest_degree(ctx["profile"]["degrees"], in_progress=bool(item.get("in_progress_ok")))
    return {"read": True, "floor": floor, "met": have >= record.DEGREES.index(floor)}


TYPES_READ = ASKED + SOFT + CODE                     # every type the score reads; any other is asked as technical


def scored_items(items: list[dict]) -> tuple[list[dict], bool]:
    """(the items the score reads, logistics and mission left out; whether the preferred ones stand in as required): when
    a posting lists no required item at all, its preferred items count as required (the old fallback, Robin, Nov 8). An
    item the extraction gave no type (`type_unanswered`) is asked as technical, `type_unknown` set, never left free."""
    kept = [it if it.get("type") in TYPES_READ else {**it, "type": "technical", "type_unknown": True}
            for it in items if it.get("type") not in NOT_SCORED]
    # A preferred item is never core (Robin, Nov 8): one the extraction marked core is read as not core, flagged.
    kept = [{**it, "core": False, "core_preferred": True} if it.get("core") and it.get("section") != "required" else it
            for it in kept]
    if kept and not any(it.get("section") == "required" for it in kept):
        return [{**it, "section": "required"} for it in kept], True
    return kept, False


def page_findings(found) -> list[dict]:
    """A page deduction's findings, each {targets: [{key, id, text}]}: the bullets or summary sentence it is about, which
    a fix must target to take it back; a count stands for that many findings with no target."""
    return [dict(x) for x in found] if isinstance(found, (list, tuple)) else [{"targets": []} for _ in range(int(found or 0))]


def typed_score(items: list[dict], answers: dict, soft: dict, ctx: dict, *, repeats=0, summary_copies=0,
                unclear=0, blocks: list[dict] = (), values: dict | None = None, checks: dict | None = None) -> dict:
    """The typed score (§2.6, The review, typed): 100 minus deductions plus the preferred bonus, on each reading.
    `answers` {item id: {answer: votes}} for the asked types; `soft` {item id: present|missing} for soft and mixed;
    `ctx` {claims, profile, research, today} for years and education. Returns the plain score (`score`, at most 100,
    `score_raw` the real value), the cautious (`pessimistic`) and hopeful (`optimistic`) readings, each deduction and
    bonus with its item and points, the blocks, and each item's check."""
    v = {**TYPED_VALUES, **(values or {})}
    kept, fallback = scored_items(items)
    required = [it for it in kept if it.get("section") == "required"]
    preferred = [it for it in kept if it.get("section") != "required"]
    pool = [it for it in required if it.get("type") not in SOFT + ("years",) and not judged_core(it)]
    softs = [it for it in required if it.get("type") in SOFT]
    per_pool = min(v["required_pool"] / len(pool), v["required_cap"]) if pool else 0.0
    per_soft = v["soft_pool"] / len(softs) if softs else 0.0
    stored, checks = checks or {}, {}                 # a stored run's checks, reused by a rescore with no record read
    for it in kept:
        if it["id"] in stored and it.get("type") in CODE:
            checks[it["id"]] = stored[it["id"]]
        elif it.get("type") == "years":
            checks[it["id"]] = years_check(it, ctx)
        elif it.get("type") == "education":
            checks[it["id"]] = education_check(it, ctx)
    bonus_entries = preferred + [it for it in required if it.get("type") == "years" and checks[it["id"]].get("preferred")]
    per_bonus = v["preferred_bonus"] / len(bonus_entries) if bonus_entries else 0.0

    def state(it: dict, reading: str) -> str:
        """shown, named or missing for one item on a reading, whoever answers it."""
        if it.get("type") in ASKED:
            return answer_of(answers.get(it["id"]) or {}, reading)
        if it.get("type") in SOFT:
            return "named" if soft.get(it["id"]) == "present" else "missing"   # an inferred trait is named (Robin, Nov 8)
        if it.get("type") == "education":
            c = checks[it["id"]]
            return "shown" if not c["read"] or c["met"] else "missing"
        return "shown"

    shown = [{"id": it["id"], "text": it.get("text")} for it in kept
             if it.get("type") != "years" and state(it, "plain") == "shown"]   # what the page proves: the rollback reads it
    out = {}
    for key, reading in READINGS.items():
        lines, gained = [], []
        for it in required:
            if it.get("type") == "years":
                c = checks[it["id"]]
                if c.get("cost"):
                    lines.append({"id": it["id"], "what": "years", "points": c["cost"],
                                  "why": f"{c['short_months'] // 12} whole years short of {c['minimum']}" + (f" in {c['skill']}" if c.get("skill") else "")})
                if c.get("preferred_met"):
                    gained.append({"id": it["id"], "what": "preferred years", "points": per_bonus})
                continue
            s = state(it, reading)
            if s == "shown":
                continue
            base = per_soft if it.get("type") in SOFT else v["core_miss"] if judged_core(it) else per_pool
            points = base * (v["named"] if s == "named" else 1.0)
            lines.append({"id": it["id"], "what": "soft" if it.get("type") in SOFT else "core" if judged_core(it) else "required",
                          "status": s, "points": round(points, 3), "why": it.get("text"), "core": core_flag(it)})
        for it in preferred:
            if it.get("type") == "years":
                c = checks[it["id"]]
                s = "shown" if c.get("read") and not c.get("short_months") else "missing"
            else:
                s = state(it, reading)
            if s != "missing":
                gained.append({"id": it["id"], "what": "preferred", "status": s, "points": per_bonus * (v["named"] if s == "named" else 1.0)})
        extras = [{"what": "repeat", "points": v["repeat"], "targets": f.get("targets") or []} for f in page_findings(repeats)]
        extras += [{"what": "summary_copy", "points": v["summary_copy"], "targets": f.get("targets") or []}
                   for f in page_findings(summary_copies)]
        left = v["unclear_cap"]                      # 1 each, at most 5 in all
        for f in page_findings(unclear):
            if left > 0:
                extras.append({"what": "unclear", "points": min(v["unclear"], left), "targets": f.get("targets") or []})
                left -= v["unclear"]
        lost = sum(x["points"] for x in lines + extras)
        bonus = sum(x["points"] for x in gained)
        raw = round(100.0 - lost + bonus, 2)
        out[key] = {"raw": raw, "shown": round(max(0.0, min(100.0, raw)), 1), "deductions": lines + extras, "bonus": gained}
    return {"engine": "typed", "score": out["score"]["shown"], "score_raw": out["score"]["raw"],
            "pessimistic": out["pessimistic"]["shown"], "optimistic": out["optimistic"]["shown"],
            "deductions": out["score"]["deductions"], "bonus": out["score"]["bonus"], "readings": out,
            "blocks": list(blocks), "checks": checks, "preferred_as_required": fallback, "values": v, "shown": shown,
            "core_preferred": [it["id"] for it in kept if it.get("core_preferred")],
            "verdict": provisional_verdict(out["score"]["shown"], blocks)}


def provisional_verdict(score: float, blocks) -> str:
    """The verdict before the fixes are known: send with no block and a plain score at or above SEND_TYPED; park under
    PARK_TYPED; else revise. typed_verdict replaces it once the fixes are in (build 7.6)."""
    if not blocks and score >= SEND_TYPED:
        return "send"
    return "park" if score < PARK_TYPED else "revise"


PAGE_FIXABLE = ("repeat", "unclear")                 # what a revise of the page itself can take back; a summary copy never:
                                                     # no fix rewrites the summary (the second fix round)
ITEM_FIXABLE = ("core", "required", "soft")          # an item's miss, when a fix names it; years and education never


def counted_fixes(fixes: list[dict], bank=(), rewrite_ok=lambda fix: False) -> list[dict]:
    """The fixes the reachable score counts (the plan): an add or swap that brings a bank bullet (`with` in `bank`), or a
    rewrite whose ledger check passes (`rewrite_ok`); never a drop, a move, a trim or a gap."""
    return [f for f in fixes if (f.get("action") in ("add", "swap") and f.get("with") in bank)
            or (f.get("action") == "rewrite" and rewrite_ok(f))]


def targets(fix: dict, found: dict) -> bool:
    """Does a fix target this bullet or sentence: its `target` is its page key or bank ID, or the opening of its words."""
    target = " ".join(str(fix.get("target") or "").lower().split()).strip(". ")
    text = " ".join(str(found.get("text") or "").lower().split())
    return bool(target) and (target in {str(found.get("key") or "").lower(), str(found.get("id") or "").lower()}
                             or (len(target) > 3 and text.startswith(target)))


def reachable(computed: dict, fixes: list[dict], *, bank=(), rewrite_ok=lambda fix: False) -> dict:
    """The score a revise could reach, on each reading (§2.6, The review, typed), from the counted fixes (counted_fixes):
    an item miss a counted fix names (its `requirements`) taken back, and a repeat, summary copy or unclear bullet taken
    back only when a counted fix targets that bullet or sentence; years and education never come back. At most 100
    shown. {plain, cautious, hopeful}."""
    counted = counted_fixes(fixes, bank, rewrite_ok)
    covered = {r for f in counted for r in f.get("requirements") or []}
    # A repeat's own must-revise drop, targeting one bullet of the pair, takes that repeat back; nothing else of it counts.
    drops = [f for f in fixes if f.get("must_revise") and f.get("action") == "drop"]
    taken = lambda d: any(targets(f, t) for f in counted for t in d.get("targets") or []) or (
        d["what"] == "repeat" and any(targets(f, t) for f in drops for t in d.get("targets") or []))
    out = {}
    for key, reading in READINGS.items():
        r = computed["readings"][key]
        back = sum(d["points"] for d in r["deductions"]
                   if (d["what"] in PAGE_FIXABLE and taken(d))
                   or (d["what"] in ITEM_FIXABLE and d.get("id") in covered))
        out[reading] = round(max(0.0, min(100.0, r["raw"] + back)), 1)
    return out


PARK_RULES = ("score", "core")
PARK_RULE = "core"                                   # the live rule: Robin approved it, Nov 8 (23:28); "score" stays an option


def uncovered_core(computed: dict, fixes: list[dict], bank=(), rewrite_ok=lambda fix: False) -> list[str]:
    """The required core items missing on the page (the plain reading) that no counted fix proves (counted_fixes): under
    CORE_MODE "park" they park the page, under "flag" they are its must-have gaps (Robin, Nov 9, 08:09), under "off"
    none. Soft and mixed items never count, core or not (their deductions are "soft"); a preferred item is never core."""
    if CORE_MODE == "off":                           # core off (Robin, Nov 9): nothing is a must-have
        return []
    covered = {r for f in counted_fixes(fixes, bank, rewrite_ok) for r in f.get("requirements") or []}
    what = ("core",) if CORE_MODE == "park" else ("required",)   # "flag": scored as required, its core flag kept on the line
    return [d["id"] for d in computed["readings"]["score"]["deductions"]
            if d["what"] in what and d.get("core") and d.get("status") == "missing" and d["id"] not in covered]


def typed_verdict(computed: dict, reach: dict, must_revise: bool, *, park_rule: str = PARK_RULE, uncovered: list[str] = ()) -> dict:
    """The verdict (§2.6, The review, typed): send with no block, no must-revise fix and a plain score at or above
    SEND_TYPED; park only when the reachable score is under PARK_TYPED on the plain reading and the hopeful one (a
    reachable score borderline at the park line revises); else revise, saying whether the reachable score reaches the
    send line. A park is never revised automatically: the loop revises only a revise. `park_rule` "core" parks first a
    page with a required core item missing that no counted fix proves (`uncovered`), else reads as "score" does."""
    if park_rule not in PARK_RULES:
        raise ValueError(f"park rule {park_rule!r}: one of {', '.join(PARK_RULES)}")
    if CORE_MODE != "park":                          # "off" and "flag" (Robin, Nov 9): the park decision is the score rule
        park_rule = "score"
    if CORE_MODE == "off":
        uncovered = ()
    score_park = reach["plain"] < PARK_TYPED and reach["hopeful"] < PARK_TYPED
    if park_rule == "core" and uncovered:
        verdict = "park"
    elif CORE_MODE == "flag" and score_park:         # a score park comes before the gap: a gap never saves a page from it
        verdict = "park"
    elif CORE_MODE == "flag" and uncovered:          # a must-have gap: revise, never send, never parked for it (08:09)
        verdict = "revise"
    elif not computed["blocks"] and not must_revise and computed["score"] >= SEND_TYPED:
        verdict = "send"
    elif score_park:
        verdict = "park"
    else:
        verdict = "revise"
    return {"verdict": verdict, "reachable": reach, "reachable_reaches_send": reach["plain"] >= SEND_TYPED,
            "borderline_park": reach["plain"] < PARK_TYPED <= reach["hopeful"], "must_revise": must_revise,
            "park_rule": park_rule, "uncovered_core": list(uncovered), "core_mode": CORE_MODE}


HELD_BLOCKS = {"inflated_number": "a number block", "date_conflict": "a date block", "duplicate": "a repeat block",
               "spelling": "a spelling block"}   # each block's name in the held line (issue 1003)


def held(computed: dict | None) -> str | None:
    """Why a page at or above SEND_TYPED reads revise, in words, or None (issue 1003, §2.6, The review, typed: Held over
    the send line): typed_verdict sends only with no block, no must-revise fix and no must-have gap, so a page over the
    line with any of them is revise by design. Each block by its name and its words; the repeated pair's must-revise
    drop only when no repeat block already names it; the must-have gaps by count, their words in the must-have lines.
    A revise over the line with none of them recorded says so: that would be a fault, never a design."""
    c = computed or {}
    score = c.get("score")
    if c.get("engine") != "typed" or c.get("verdict") != "revise" or score is None or score < SEND_TYPED:
        return None
    blocks = c.get("blocks") or []
    why = list(dict.fromkeys(f"{HELD_BLOCKS.get(b.get('block'), 'a block')}, {str(b.get('said') or '').strip().rstrip('.')}"
                             for b in blocks))
    if c.get("must_revise") and not any(b.get("block") == "duplicate" for b in blocks):
        why.append("two bullets repeat one achievement, and dropping one is a must-revise fix")
    if gaps := len(c.get("uncovered_core") or []):
        why.append(f"{plain.count(gaps, 'must-have item')} missing with no fix to prove {'it' if gaps == 1 else 'them'}")
    head = f"Over the send line, {score:g} of {SEND_TYPED:g}, and still revise: "
    if not why:
        return head + "the review records no block, repeat or must-have gap, which no verdict should hold."
    return head + "a page is never sent with " + "; ".join(why) + "."


def fixes_matter(computed: dict, must_revise: bool) -> bool:
    """Can the fixes change this page's verdict (issue #153, §2.6)? No only when all four hold: no block, a plain score at
    or above SEND_TYPED, no repeated pair (`must_revise`), and no required core item missing on the page (uncovered_core
    with no fix). Then typed_verdict reads send whatever the fixes say: a fix only ever shrinks the gaps, and the
    reachable score is never under the score, so no park. The live review asks `review_fixes` only when this is true."""
    return bool(computed["blocks"]) or must_revise or computed["score"] < SEND_TYPED or bool(uncovered_core(computed, []))


NOT_ASKED = "not asked"                              # what a reachable score reads before the fixes are asked (issue 300)


def unasked(verdict: dict) -> dict:
    """The verdict of a review whose fixes weren't asked under policy.fixes_mode ask (issue 300, §2.6, The review, typed:
    Fixes on request): a page that reads send stays send, as typed_verdict has it; any other reads revise, never park,
    since a park needs the reachable score the fixes give, and its reachable score reads as not asked. Pure."""
    if verdict["verdict"] == "send":
        return verdict
    return {**verdict, "verdict": "revise", "reachable": None, "reachable_reaches_send": None, "borderline_park": None,
            "reachable_said": NOT_ASKED}


def awaits_fixes(stored: dict | None) -> bool:
    """Is this a review run under fixes_mode ask whose fixes haven't been asked yet (issue 300)? Its verdict is unasked's."""
    stored = stored or {}
    return stored.get("fixes_mode") == "ask" and stored.get("fixes_asked") is False


def repeat_fixes(pairs: list[dict], bank_id: dict, text_of: dict | None = None) -> list[dict]:
    """A must-revise fix per repeated pair of bullets (§2.6, The review, typed): drop the later one, by its bank ID, in
    v1's Fix shape; a pair whose later bullet has no bank ID gets none, its deduction standing. Its `serves` names the
    two bullets by their words (`text_of`, key -> printed text), never by their keys (Robin, Nov 12)."""
    out = []
    for p in pairs:
        later = max(p["keys"], key=lambda k: int("".join(ch for ch in k if ch.isdigit()) or 0))
        if bid := bank_id.get(later):
            one, other = plain.Names(page=text_of or {}).pair(p["keys"][0], p["keys"][1])
            out.append({"rank": 0, "action": "drop", "target": bid, "with": "", "requirements": [], "factors": ["doubts"],
                        "serves": f"{plain.capital(one)} and {other} repeat one achievement: keep one", "must_revise": True})
    return out


def ruled_two(keys, bank_id: dict, ruled) -> bool:
    """Is this pair of page keys a pair Robin ruled two achievements (`ruled`, ledger.two_achievements: frozensets of
    bank IDs; issue 221)? Only when both keys print a bank bullet."""
    ids = frozenset(bank_id.get(k) for k in keys)
    return len(ids) == 2 and None not in ids and ids in ruled


# Why a repeat on a pair never counts (§2.6, The review, typed), as the stored pair's `dropped` says it.
DROPPED = {"ruled_two": "ruled two achievements by Robin (meta.two_achievements)",
           "credential": "a credential line (meta.credential_lines) lists credentials with no result, so it repeats none"}


def excused(keys, bank_id: dict, ruled=frozenset(), credential=frozenset()) -> str | None:
    """Why a repeat on this pair of page keys never counts, or None (§2.6, The review, typed): "ruled_two", a pair Robin
    ruled two achievements (ledger.two_achievements; issue 221), or "credential", a pair with a credential line
    (ledger.credential_lines, G10 and G10b) on either side (issue 953). Only when both keys print a bank bullet, so a
    summary copy is neither."""
    ids = [bank_id.get(k) for k in keys]
    if len(ids) != 2 or None in ids or ids[0] == ids[1]:
        return None
    if frozenset(ids) in ruled:
        return "ruled_two"
    return "credential" if set(ids) & set(credential) else None


def excused_view(view: dict, ruled=frozenset(), credential=frozenset()) -> dict:
    """A stored review's page view with every repeated pair `excused` gives a reason for marked as a fresh review marks
    it (issue 953): kept, not counted, `dropped` with why (and `ruled_two` for a ruled pair); and when a pair it counted
    is dropped, its must-revise fixes made again from the pairs still counted (repeat_fixes), every other fix kept as it
    was. Pure: `view` itself is not changed."""
    page_ids = {b.get("key"): b.get("id") for b in view.get("bullets") or []}
    text_of = {b.get("key"): b.get("text") or "" for b in view.get("bullets") or []}
    pairs, changed = [], False
    for p in view.get("pairs") or []:
        why = p.get("kind") == "repeat" and excused(p.get("keys") or [], page_ids, ruled, credential)
        if not why:
            pairs.append(p)
            continue
        changed = changed or bool(p.get("counted"))
        pairs.append({**p, "counted": False, "tally": {"answer": "no"}, "unanimous": False,
                      "dropped": {"why": why, "said": DROPPED[why]}, **({"ruled_two": True} if why == "ruled_two" else {})})
    out = {**view, "pairs": pairs}
    if changed:
        still = [p for p in pairs if p.get("counted") and not p.get("summary")]
        out["fixes"] = repeat_fixes(still, page_ids, text_of) + [f for f in view.get("fixes") or [] if not f.get("must_revise")]
    return out


SPELLING_SAID = re.compile(r"^'(.+)' is in no word list\.$")   # a spelling block's words (review_checks.spelling_findings)


def spelled_today(block: dict, spelled) -> bool:
    """Is this a spelling block whose word today's lists pass (`spelled`, a word -> bool, or None for none): a word the
    skills rows print from the `skills:` block before the check read that block (issue 1003)."""
    m = SPELLING_SAID.match(str(block.get("said") or "")) if block.get("block") == "spelling" else None
    return bool(m and spelled and spelled(m.group(1)))


def rescored(entry: dict, core: dict, bank=(), park_rule: str = PARK_RULE, ruled=frozenset(), credential=frozenset(),
             spelled=None) -> dict:
    """A stored typed review scored again with no call, each item's core replaced where `core` ({item id: bool}) gives
    one (the calibration's core recompute, Robin, Nov 8): the stored votes, soft reads, checks, page findings, blocks
    and fixes, read back; the score, the reachable score and the verdict computed again. A repeat on a pair in `ruled`
    (ledger.two_achievements, issue 221) is dropped as a fresh review drops it: no deduction, no duplicate block and no
    must-revise for it, the pair kept in `ruled_two`; and so is a repeat with a credential line in `credential`
    (ledger.credential_lines) on either side (issue 953), the pair kept in `credential_pairs`, the reachable score read
    from excused_view's fixes. A review whose fixes wait to be asked (awaits_fixes, issue 300)
    reads as `unasked` gives it. A spelling block whose word `spelled` (a word -> bool) passes today is dropped
    (issue 1003)."""
    computed, view = entry["computed"], entry.get("view") or {}
    items = [{**it, "core": core[it["id"]]} if it.get("id") in core else it for it in entry["items"]]
    answers, soft = {}, {}
    for q in view.get("requirements") or []:
        if q.get("type") in ASKED and q.get("votes"):
            answers[q["id"]] = q["votes"]
        elif q.get("type") in SOFT:
            soft[q["id"]] = "present" if q.get("answer") in ("named", "shown") else "missing"
    found = lambda what: [{"targets": d.get("targets") or []} for d in computed["readings"]["score"]["deductions"] if d["what"] == what]
    checks = dict(computed.get("checks") or {})
    for it in items:                                 # a years or education item with no stored check reads unread
        if it.get("type") in CODE and it.get("id") not in checks:
            checks[it["id"]] = {"read": False, "cost": 0.0, "met": None, "why": "no stored check"}
    ids_of = lambda f: {t.get("key"): t.get("id") for t in f["targets"]}
    why_of = lambda f: excused(list(ids_of(f)), ids_of(f), ruled, credential)
    repeats = [f for f in found("repeat") if not why_of(f)]
    newly = lambda why: [{"ids": [t.get("id") for t in f["targets"]], "texts": [t.get("text") or "" for t in f["targets"]]}
                         for f in found("repeat") if why_of(f) == why]
    page_ids = {b.get("key"): b.get("id") for b in view.get("bullets") or []}
    dropped_blocks = {f"Two bullets repeat one achievement: '{p.get('quote', '')}'." for p in view.get("pairs") or []
                      if p.get("kind") == "repeat" and excused(p.get("keys") or [], page_ids, ruled, credential)}
    blocks = [b for b in computed.get("blocks") or [] if not (b.get("block") == "duplicate" and b.get("said") in dropped_blocks)
              and not spelled_today(b, spelled)]
    out = typed_score(items, answers, soft, {}, repeats=repeats, summary_copies=found("summary_copy"),
                      unclear=found("unclear"), blocks=blocks, checks=checks)
    out["ruled_two"] = list(computed.get("ruled_two") or []) + newly("ruled_two")
    out["credential_pairs"] = list(computed.get("credential_pairs") or []) + newly("credential")
    fixes = excused_view(view, ruled, credential).get("fixes") or []
    stored_ledger = lambda fix: fix.get("ledger_ok") is True       # a rewrite's ledger check, as the live review stored it (0151)
    verdict = typed_verdict(out, reachable(out, fixes, bank=bank, rewrite_ok=stored_ledger),
                            must_revise=bool(computed.get("must_revise")) and bool(repeats),
                            park_rule=park_rule, uncovered=uncovered_core(out, fixes, bank, stored_ledger))
    out.update(unasked(verdict) if awaits_fixes(entry) else verdict)   # fixes not yet asked: never a park (issue 300)
    return out


def rollback(earlier: dict, revised: dict) -> dict | None:
    """Why a revise rolls back to the page it set out from (§2.6, The review, typed), or None when the revised page lands:
    it scores lower (the approved rule); it drops a requirement the earlier page proved, shown there and not on the
    revised page (the approved rule); or it brings a block the earlier page lacked (Claude's addition, pending Robin).
    {score_gap, dropped: [{id, text}], new_blocks, said}: what triggered it, in words for the Scorecard."""
    gap = round(earlier["score_raw"] - revised["score_raw"], 2)
    kept = {s["id"] for s in revised.get("shown") or []}
    dropped = [s for s in earlier.get("shown") or [] if s["id"] not in kept]
    new_blocks = sorted({b["block"] for b in revised.get("blocks") or []} - {b["block"] for b in earlier.get("blocks") or []})
    if gap <= 0 and not dropped and not new_blocks:
        return None
    said = ([f"scores {gap:g} lower"] if gap > 0 else []) + [f"drops '{s['text']}'" for s in dropped] \
        + [f"adds a {b.replace('_', ' ')} block" for b in new_blocks]
    return {"score_gap": gap, "dropped": dropped, "new_blocks": new_blocks,
            "said": "The revision was rolled back: it " + "; it ".join(said) + "."}


def rolled_back(earlier: dict, revised: dict) -> bool:
    """Does a revise roll back to the page it set out from (rollback)."""
    return rollback(earlier, revised) is not None


def blocks_of(checks: dict, unanimous_repeats: list[dict] = ()) -> list[dict]:
    """The factual blocks only: code's number, date, duplicate and spelling findings, and two bullets every vote lists as
    repeating each other (`duplicate`); never a doubt (dropped, build 7.6)."""
    errors = review_checks.errors_of(checks.get("findings", []), review_checks.ERRORS_V2)
    out = [{"block": BLOCK_OF[e["check"]], "said": e["problem"]} for e in errors if e["check"] in BLOCK_OF]
    out += [{"block": "duplicate", "said": f"Two bullets repeat one achievement: '{p.get('quote', '')}'."} for p in unanimous_repeats]
    return out


def as_v1(view: dict, computed: dict) -> dict:
    """A typed review as a v1 reply, so the Scorecard and Revise read it unchanged (§2.6): each scored item's `where` from
    its plain answer (bullet, skills or summary, missing), the bullets' clarity, the repeated pairs as credibility notes,
    code's errors, level and title from the checks. Impact, ownership and traits left the typed score: empty here."""
    checks = view["checks"]
    reqs = []
    for q in view["requirements"]:
        ans, places = q["answer"], q.get("places") or []
        where = {"shown": "bullet", "missing": "missing"}.get(ans) or ("skills" if any(p["kind"] == "skills" for p in places) else "summary")
        reqs.append({"text": q["text"], "kind": q["section"], "evidence": "; ".join(p["place"] for p in places), "where": where,
                     "bank_id": "", "uncertain": bool(q.get("uncertain")), "votes": q.get("votes") or {}})
    bullets = [{"id": b["key"], "bullet_id": b.get("id"), "start": " ".join(b["text"].split()[:6]), "result": "stated",
                "number_context": "none", "relevance": "high", "clear": (b.get("clear") or {}).get("answer") != "no",
                "unclear_because": b.get("clear_reason") or "", "credential": bool(b.get("credential"))} for b in view["bullets"]]
    errors = review_checks.errors_of(checks.get("findings", []), review_checks.ERRORS_V2)
    title = checks.get("title", {})
    return {"skim": {"pitch": "", "title_read": title.get("page_title") or "", "title_match": title.get("match") or "",
                     "title_evidence": title.get("page_title") or "", "relevant_years": (checks.get("years") or {}).get("page"), "missed": []},
            "requirements": reqs, "knockouts": [], "bullets": bullets, "order": [], "progression": {"read": "", "evidence": []},
            "unknown_names": [{"name": c["name"], "context": "scaled" if c.get("scaled") else ""} for c in checks.get("context", [])],
            "level": {"posting": checks["posting_level"]["level"], "posting_range": checks["posting_level"]["range"],
                      "page_reads_as": checks["page_level"]["level"], "raises": [], "lowers": [],
                      "basis": [b for b in (checks["posting_level"]["basis"], checks["page_level"]["basis"]) if b]},
            "ownership": {"evidence": [], "missing": []},
            "credibility": [{"quote": p["quote"], "concern": f"{p['kind']}: {p.get('reason') or ''}".strip()} for p in view["pairs"] if p["counted"]],
            "traits": [], "errors": [{"quote": e["quote"], "problem": e["problem"]} for e in errors],
            "readings": view.get("readings", []), "fixes": view.get("fixes", []), "gut_call": {}}
