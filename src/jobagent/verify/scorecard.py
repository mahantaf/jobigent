"""
left out of the public code: the working candidate's own material
with no model call. Implements docs/architecture.md §2.6 ("A fix's fields", "What a

left out of the public code: the working candidate's own material
"""

import datetime as dt
import itertools
import re
from dataclasses import dataclass, field

from jobagent.verify import clarity, ledger, review_checks, review_score, review_typed as typed
from jobagent.verify.plain import Names, capital, count, opening
from jobagent.verify import plain

SPREAD = 5                                           # two reviews of one page can differ by about this much; stands until the bench runs measure it (§2.6, §6)
BORDERLINE_NOTE = f"Two reviews of one page can differ by about {SPREAD} points."
WITHIN_SPREAD = "Within the usual spread between two reviews of one page, so it may not come from the change."
NO_SHARE = "—"                                       # a What changed row the measured effect found no share for (§6)
BULLET_WORDS = 12                                    # a fix row's Bullet: the first words of each (§6)
SCREENING_NOTE = "Requirements a recruiter can filter on, such as location, degree or years."
NO_REASON = "No reason recorded"
UNNAMED = "a line the review didn't quote"            # a review's key in a fix's why that nothing names (Robin, Nov 12)
UNQUOTED = "a bullet the review didn't quote"         # a fix's target that names no printed bullet: never its key or an ID (§6)
PAGE_KEY = re.compile(r"B\d+")                       # a review input's key for a printed bullet (review_inputs.page_bullets)
ID_LIKE = re.compile(rf"[BSX]\d+|{ledger.BULLET_ID}|{plain.ID.pattern}")   # a page key, a bank, fact or requirement ID (§6)
NO_EFFECT = "no change to the score"            # an expected effect of zero (§6)
DO = {"swap": "Swap", "move": "Move", "drop": "Drop", "add": "Add", "rewrite": "Rewrite", "trim": "Trim", "gap": "Gap"}
WHERE = {"bullet": "a bullet", "summary": "summary or skills only", "skills": "summary or skills only", "missing": "missing",
         "elsewhere": "met elsewhere on the page", "uncertain": "uncertain: the readings disagree"}   # the last two v2's (build 7.3)
PLACE = {"bullet": "in a bullet", "summary": "in the summary only", "skills": "in the skills only", "missing": "missing",
         "elsewhere": "elsewhere on the page", "uncertain": "uncertain"}   # a requirement's place, moved
CREDIT = review_score.CREDIT                         # score()'s own, never restated (§2.6)
FACTOR_NAMES = {"coverage": "Requirements in bullets", "impact": "Impact", "title": "Title (always full points)", "level": "Level",
                "clarity": "Clarity", "ownership": "Ownership", "traits": "Traits", "context": "Context"}
V2_FACTOR_NAMES = {**FACTOR_NAMES, "title": "Title (a screen, no points)"}   # the v2 engine's title row (build 7.3)
GATE_WORDS = {"inflated_number": "A number the record doesn't hold",
              "date_conflict": "Dates that don't fit", "duplicate": "One result counted twice", "spelling": "A spelling error",
              "core_doubt": "A doubt about a core claim"}   # why a v2 page can't be sent, in words (§6)
# A gate a v2 review stored before a later rule removed it (a0212cb: no missing-requirement gate, Robin, Nov 6). The stored
# verdict is never rescored; the Scorecard says the gate in words and that the review was made under earlier rules.
LEGACY_GATE_WORDS = {"missing_requirement": "A missing requirement (an earlier rule)"}
EARLIER_RULES = ("Made under earlier rules: its verdict counted a gate a later rule removed. The review is kept as it was "
                 "made, not rescored.")
VERDICT_WORDS = {"send": "send", "revise": "revise", "park": "hold"}   # a verdict in a line, as ui/src/kit/verdict.ts says it (§6)
FLAG_WORDS = {"title_mismatch": "The page's titles don't match the posting's title (flagged, no points).",
              "posting_below": "The posting asks for a lower level than the page reads as (flagged, no points).",
              "page_level_unread": "The page's level and years couldn't be read from its titles or dates, so neither is charged (flagged)."}
GAP_LINES = {                                        # why a fix is on the Gaps row (review.GAP_REASONS)
    "rewording_off": "{do} {bullet}: rewrites are off, so no pass can make this change. {why}",
    "not_offered": "{do} with a bullet the review wasn't offered, so no pass can use it. {why}",
    "selection": "{bullet} is a selection, which stays last in its role and is never moved or reworded.",
    "unmatched": "The review named {bullet}, which matches no bullet on the page, or more than one.",
    "past_limit": "{do} {bullet}: past the review's first five proposals. {why}",
    "second_version": "{do} {incoming}: another version of {other}, which {source}, so no pass can use it. {why}",
    "founding_pair": "{do} {incoming}: it never prints on one page with {other}, which {source}, so no pass can use it. {why}",
    "role_full": "Add {incoming}: {role} already prints {cap} bullets, the most a role prints, so it takes a swap, never an add. {why}",
    "pinned": "{bullet} always prints on this page, so no pass drops, swaps or rewords it.",
    "plan_page": "Not on a requirement-first page yet: {do} {bullet}. {why}",   # Revise there drops and swaps only (Robin, Nov 12)
    "summary": "The summary changes only in your own words, in Revise's change box: no review fix rewrites it. {why}",   # Robin, Nov 12
}
VERSION_SOURCE = {"page": "the page already prints", "fix": "an earlier fix brings in"}


QUESTION_WORDS = {"coverage": "requirements", "impact": "outcome", "clarity": "clarity", "ownership": "ownership",
                  "traits": "traits", "doubt": "doubt"}


def unscored(computed: dict | None) -> str | None:
    """The unscored flag in words, or None: each question that had items and answered none, its score at 0 (as shown)
    and at full credit, and that the verdict reads both; a doubt question that answered none never sends (Claude's rule
    under Robin's Nov 7 delegation of the verdict design)."""
    left = (computed or {}).get("unscored") or []
    if not left:
        return None
    said = []
    for u in left:
        name = QUESTION_WORDS.get(u["question"], u["question"])
        if u["question"] == "doubt":
            said.append(f"the {name} question answered none of its items, so the page is never sent")
        else:
            said.append(f"the {name} question answered none of its items: {u['at_zero']:g} with it at 0, {u['at_full']:g} at full credit")
    return "Unscored: " + "; ".join(said) + ". The verdict reads both bounds."


def borderline(score: float | None, computed: dict | None = None) -> str | None:
    """The hover sentence when a review score is within SPREAD of its engine's lines, v1's 75 or 60, else None (§2.6,
    §6). A v2 review is borderline when its cautious and hopeful scores fall on opposite sides of the send or the park
    line (`computed.borderline`): a warning beside the verdict, never a change to it (Robin, Nov 7)."""
    if score is None:
        return None
    if (computed or {}).get("engine") == "v2":
        crossed = computed.get("borderline") or []
        low, high = computed.get("pessimistic"), computed.get("optimistic")
        return (f"Split votes put it between {low} (cautious) and {high} (hopeful), across the "
                + " and the ".join(f"{verdict_word(c['line'])} line ({c['at']:g})" for c in crossed)
                + "; the verdict reads the " + {"plain": "plain score", "cautious": "cautious score", "hopeful": "hopeful score"}
                .get(computed.get("reading") or "plain", "plain score") + ".") if crossed else None
    near = any(abs(score - line) <= SPREAD for line in review_score.lines("v1"))
    return BORDERLINE_NOTE if near else None


def scored_items(listed: list[dict]) -> list[int]:
    """The indexes score() counts: review_score.scored_requirements's items, by place in the list."""
    scored = review_score.scored_requirements(listed)
    return [i for i, q in enumerate(listed) if any(q is r for r in scored)]


def requirement_words(text: str) -> str:
    return f"'{opening(text.rstrip('. '))}'"


def at_risk(fix: dict, reply: dict, out_text: str | None, in_text: str | None) -> tuple[float, list[str]]:
    """(points, the requirements' words) a swap or a drop could lose: each scored requirement proven in a
    bullet whose review quote is in the outgoing bullet and not in the incoming one, at score()'s own
    coverage share for it (§2.6)."""
    if fix.get("action") not in ("swap", "drop") or not out_text:
        return 0.0, []
    listed, w = reply.get("requirements", []), review_score.WEIGHTS
    scored = scored_items(listed)
    loss, named = 0.0, []
    for i in scored:
        q, quote = listed[i], flat(listed[i].get("evidence") or "")
        if q.get("where") == "bullet" and quote and quote in flat(out_text) and quote not in flat(in_text or ""):
            loss += CREDIT["bullet"] * w["coverage"] / len(scored)
            named.append(requirement_words(q["text"]))
    return loss, named


def effect(fix: dict, reply: dict, computed: dict, out_text: str | None = None, in_text: str | None = None) -> str:
    """'up to +N.N points' from score()'s own formula, 'no change to the score' at zero, or 'not estimated'
    for a fix from before UI 2; a swap or a drop taking out a requirement's quoted bullet adds what it
    could lose (§2.6)."""
    if "requirements" not in fix and "factors" not in fix or computed.get("engine") in ("v2", "typed"):
        return "not estimated"                       # v2 and typed effects are the projection's (build 7.7), on Fixes to send
    listed, parts, w = reply.get("requirements", []), computed.get("parts", {}), review_score.WEIGHTS
    scored = scored_items(listed)
    gain = 0.0
    for rid in dict.fromkeys(fix.get("requirements") or []):
        i = int(rid[1:]) - 1 if re.fullmatch(r"R\d+", rid) else -1
        if i in scored:
            gain += (1 - CREDIT.get(listed[i].get("where"), 0.0)) * w["coverage"] / len(scored)
    bullets = len(reply.get("bullets", [])) or 1
    shares = {"impact": w["impact"] / bullets, "clarity": w["clarity"] / bullets, "ownership": w["ownership"] / 3,
              "traits": w["traits"] / max(len(reply.get("traits", [])), 1),
              "context": w["context"] / max(len(reply.get("unknown_names", [])), 1)}
    errors, doubts = computed.get("errors", 0), computed.get("doubts", 0)
    for factor in dict.fromkeys(fix.get("factors") or []):
        if factor in shares and parts.get(factor, 1.0) < 1.0:
            gain += shares[factor]
        elif factor == "errors" and errors:
            gain += min(review_score.ERROR_PENALTY * errors, review_score.ERROR_CAP) - min(review_score.ERROR_PENALTY * (errors - 1), review_score.ERROR_CAP)
        elif factor == "doubts" and doubts:
            gain += min(review_score.DOUBT_PENALTY * doubts, review_score.DOUBT_CAP) - min(review_score.DOUBT_PENALTY * (doubts - 1), review_score.DOUBT_CAP)
    gain = min(gain, max(100 - computed.get("score", 0), 0))
    said = f"up to +{gain:.1f} points" if round(gain, 1) > 0 else NO_EFFECT
    loss, named = at_risk(fix, reply, out_text, in_text)
    if named:
        found = "isn't found in the new bullet" if fix["action"] == "swap" else "isn't found elsewhere on the page"
        if len(named) > 1:
            found = found.replace("isn't", "aren't")
        said += f"; up to -{loss:.1f} points if {plain.and_list(named)} {found}"
    return said


def words(text: str | None) -> str:
    return f"'{opening(text, BULLET_WORDS)}'" if text else ""


def full(out: str | None, came: str | None) -> list[dict]:
    """A Bullet cell's full text on a click: a swap's two bullets, going out and coming in, or the one bullet (§5, §6)."""
    if out and came:
        return [{"label": "Going out", "text": out}, {"label": "Coming in", "text": came}]
    return [{"label": "", "text": t} for t in (out, came) if t]


def pair(out: str | None, came: str | None) -> tuple[str, str]:
    """A bullet going out and one coming in, each by its first words, or by plain.apart() when those
    would read the same (§6)."""
    if not (out and came):
        return words(out), words(came)
    x, y = plain.apart(out, came, BULLET_WORDS)
    return f"'{x}'", f"'{y}'"


def keyed_target(target: str, reply: dict, find) -> str | None:
    """The printed bullet a review input key names ("B7", the page's 7th bullet, review_inputs.page_bullets): the bank ID
    its reply row resolved it to, else the one printed bullet its first words name; None for no such key (§6)."""
    row = next((b for b in reply.get("bullets") or [] if PAGE_KEY.fullmatch(str(b.get("id") or "")) and b["id"] == target.strip()), None)
    if row is None:
        return None
    return row.get("bullet_id") or (find(row["start"]) if row.get("start") else None)


SUMMARY_WHERE = "Summary"                            # a fix's Where for a summary sentence (Robin, Nov 12)


def page_roles(review: dict | None) -> dict[str, str]:
    """A review's page keys to the role line each bullet prints under, from its page view (§2.6)."""
    return {b["key"]: b.get("role") or "" for b in ((review or {}).get("view") or {}).get("bullets") or [] if b.get("key")}


def target_of(target: str, review: dict, names: Names, role_of=lambda b: None, find=lambda t: None, target_id: str | None = None) -> dict:
    """What a fix's target means, as every view shows it (Robin, Nov 12, issue #50): {id, text, where, shown}. A bank ID,
    or a review's key for a bullet (B1, X1), is its printed line under its role; an S key the summary's sentence, Where
    "Summary"; a fact or a requirement ID its words; a review's quote its bullet, or its own first words; a key or an ID
    that neither the review's view nor the bank names UNQUOTED, never itself. `names` knows the review's keys (with_review)."""
    t = (target or "").strip()
    bid = target_id if target_id in names.bullets else t if t in names.bullets else None
    if bid is None and t in names.page:
        if t.startswith("S"):
            return {"id": None, "text": names.page[t], "where": SUMMARY_WHERE, "shown": words(names.page[t])}
        found = find(names.page[t]) or keyed_target(t, review_score.scored_reply(review), find)
        if found in names.bullets:
            bid = found
        else:                                        # an unkeyed or rewritten line: as printed, under its view's role
            return {"id": None, "text": names.page[t], "where": names.role(page_roles(review).get(t)), "shown": words(names.page[t])}
    if bid is None and ID_LIKE.fullmatch(t):
        if t in names.facts or t in names.requirements:
            return {"id": None, "text": None, "where": "", "shown": names.replace(t)}
        return {"id": None, "text": None, "where": "", "shown": UNQUOTED}
    if bid is None and t:
        bid = find(t)
        if bid not in names.bullets:
            return {"id": None, "text": t, "where": "", "shown": words(t)}
    if bid is None:
        return {"id": None, "text": None, "where": "", "shown": UNQUOTED}
    return {"id": bid, "text": names.bullets[bid], "where": names.role(role_of(bid)), "shown": words(names.bullets[bid])}


def fix_row(fix: dict, review: dict, names: Names, role_of, find) -> dict:
    """One fix as the Scorecard's table shows it: {do, where, out, in, why, effect} (§6). `find` names the
    printed bullet a target means, `role_of` the role a bullet prints under. The target reads as target_of says: a
    bullet, a review's key or a summary sentence by its words; UNQUOTED only for what nothing names."""
    reply, computed = review_score.scored_reply(review), review.get("computed", {})   # what the score was computed from (§2.6)
    names = names.with_review(review, reply.get("requirements", []))
    action, target = fix["action"], fix["target"]
    got = target_of(target, review, names, role_of, find, fix.get("target_id")) if action != "add" else None
    target_id = got["id"] if got else None
    out = got["text"] if got else None
    unquoted = got is not None and out is None
    came = names.bullets.get(fix.get("with")) if action in ("swap", "add") else None
    where = (got or {}).get("where") or (names.role(role_of(fix.get("with"))) if fix.get("with") else None)
    out_text, in_text = out, came
    out, came = pair(out, came)
    out = got["shown"] if unquoted else out
    return {"do": DO.get(action, capital(action)), "where": where or (names.role(target) if action == "add" else ""),
            "out": out, "in": came, "bullet": f"{came} in place of {out}" if out and came else came or out,
            "full": full(out_text, in_text),
            "why": names.replace(fix.get("serves", ""), UNNAMED), "effect": effect(fix, reply, computed, out_text, in_text)}


def split_pairs(fixes: list[dict]) -> dict:
    """`split` value -> (the drop, the add) of each swap across roles whose halves are both in `fixes` (§2.6)."""
    halves = {}
    for f in fixes:
        if f.get("split") and f.get("action") in ("drop", "add"):
            halves.setdefault(f["split"], {})[f["action"]] = f
    return {k: (h["drop"], h["add"]) for k, h in halves.items() if len(h) == 2}


def whole_swap(drop: dict, add: dict) -> dict:
    """A split swap's two halves as the one swap the reviewer wrote: the drop's target, the add's bullet."""
    return {**{k: v for k, v in drop.items() if k != "split"}, "action": "swap", "with": add["with"]}


def fix_table(fixes: list[dict], review: dict, names: Names, role_of, find) -> tuple[list[dict], list[list[int]], list[bool]]:
    """Fixes to send (§6): (rows, the fix indexes each row's tick sends, each row's default tick). A swap across
    roles, its two halves paired by `split`, is one Swap row naming both roles, its why once and one expected effect
    for the whole swap, ticked like any swap; a plain drop starts unticked; every other fix is its own row, ticked."""
    pairs, rows, groups, ticked, seen = split_pairs(fixes), [], [], [], set()
    for i, f in enumerate(fixes):
        key = f.get("split")
        if key in pairs:
            if key in seen:
                continue
            seen.add(key)
            drop, add = pairs[key]
            row = fix_row(whole_swap(drop, add), review, names, role_of, find)
            to = names.role(role_of(add["with"]))
            row["where"] = f"from {row['where']} to {to}" if row["where"] else f"to {to}"
            rows.append(row)
            groups.append([fixes.index(drop), fixes.index(add)])
            ticked.append(True)
            continue
        rows.append(fix_row(f, review, names, role_of, find))
        groups.append([i])
        ticked.append(f["action"] != "drop")
    return rows, groups, ticked


def target_words(target: str, review: dict, names: Names) -> str:
    """A Gaps-row fix's target in words, as target_of reads it: a bullet's first words, a review's key through the
    review's own row or view, a summary sentence as "the summary's sentence '...'", and a key or an ID that nothing names
    UNQUOTED, never itself (§6)."""
    got = target_of(target, review, names)
    if got["where"] == SUMMARY_WHERE:
        return f"the summary's sentence '{opening(got['text'])}'"
    if got["id"]:
        return names.bullet(got["id"])
    return f"'{opening(got['text'])}'" if got["text"] else got["shown"]


def gap_line(fix: dict, reason: str, review: dict, names: Names) -> str:
    """One Gaps-row sentence: a gap names what nothing proves; any other says why no pass can act (§6)."""
    names = names.with_review(review, review_score.scored_reply(review).get("requirements", []))
    why = names.replace(fix.get("serves", ""), UNNAMED)
    if reason == "gap" or fix["action"] == "gap":   # a requirement quoted as written, never run into the sentence (Robin, Nov 12)
        named = [f"'{names.requirements[r]}'" for r in fix.get("requirements") or [] if r in names.requirements]
        return (f"Nothing on the page or in the bank proves {plain.or_list(named)}." if named
                else f"Nothing on the page or in the bank covers it: {why}")
    bullet = target_words(fix["target"], review, names)
    if reason == "plan_page" and fix["action"] == "add" and fix.get("with"):   # an add names its bullet in `with`, its role in `target`
        bullet = names.bullet(fix["with"])
    if reason == "second_version":
        do = "Swap in" if fix["action"] == "swap" else DO.get(fix["action"], capital(fix["action"]))
        incoming, other = names.pair(fix["with"], fix.get("version_of", ""))
        return GAP_LINES[reason].format(do=do, incoming=incoming, other=other,
                                        source=VERSION_SOURCE.get(fix.get("version_from"), VERSION_SOURCE["page"]), why=why).strip()
    if reason == "founding_pair":
        do = "Swap in" if fix["action"] == "swap" else DO.get(fix["action"], capital(fix["action"]))
        incoming, other = names.pair(fix["with"], fix.get("founding_with", ""))
        return GAP_LINES[reason].format(do=do, incoming=incoming, other=other,
                                        source=VERSION_SOURCE.get(fix.get("founding_from"), VERSION_SOURCE["page"]), why=why).strip()
    if reason == "role_full":
        return GAP_LINES[reason].format(incoming=names.bullet(fix["with"]), role=names.role(fix.get("full_role")),
                                        cap=clarity.MAX_PER_ROLE, why=why).strip()
    if reason == "pinned":
        return capital(GAP_LINES[reason].format(bullet=bullet))
    return GAP_LINES[reason].format(do=DO.get(fix["action"], capital(fix["action"])), bullet=bullet, why=why).strip()


def screening(reply: dict) -> list[dict]:
    """The screening filters (the review's knockouts): the requirement, Met or Not met, and the quote or the reason (§6)."""
    return [{"requirement": k["text"], "met": "Met" if k.get("on_page") else "Not met",
             "detail": f"'{k['evidence']}'" if k.get("evidence") else k.get("note") or NO_REASON}
            for k in reply.get("knockouts", [])]


def card(review: dict, names: Names, role_of, find) -> dict:
    """A review as the Scorecard shows it, every line and table built here (§6)."""
    reply, computed = review_score.scored_reply(review), review.get("computed") or {}   # the corrected reply, from build 7.2 (§2.6)
    parts = computed.get("parts") or {}
    listed = reply.get("requirements", [])
    required = [q for q in listed if q.get("kind") == "required"]
    shown = required or [q for q in listed if q.get("kind") == "preferred"]
    item = lambda q: {"requirement": q["text"], "where": WHERE.get(q.get("where"), q.get("where")),
                      "evidence": f"'{q['evidence']}'" if q.get("evidence") else ""}
    fixes = sorted(reply.get("fixes", []), key=lambda f: f.get("rank", 0))
    gut, skim, level = reply.get("gut_call", {}), reply.get("skim", {}), reply.get("level", {})
    v2 = computed.get("engine") == "v2"
    why = factor_detail(reply, computed)
    factor_names = V2_FACTOR_NAMES if v2 else FACTOR_NAMES
    years = f", {computed['years_penalty']:g} for years short" if v2 and computed.get("years_penalty") else ""
    return {
        "score": computed.get("score"), "verdict": computed.get("verdict"), "borderline": borderline(computed.get("score"), computed),
        "unscored": unscored(computed),
        "held": typed.held(computed),                # why a page over the send line reads revise (issue 1003)
        "engine": "v2" if v2 else "v1", "most": computed.get("most"),
        "factors": [{"factor": factor_names.get(k, k), "points": f"{parts[k] * w:.1f} of {w}", "detail": why.get(k)}
                    for k, w in (computed.get("weights") or {}).items() if k in parts],   # only the factors it scored (issue #71)
        "penalties": f"Penalties ({count(computed.get('errors', 0), 'error')}, {count(computed.get('doubts', 0), 'doubt')}{years}): -{computed.get('penalty', 0)}",
        **v2_lines(review, computed, names.with_review(review, listed)),
        "penalty_detail": penalty_detail(reply, computed, coded=bool(review.get("checks"))),
        "heading": "Required items" if required or not listed else "Preferred items (no required ones listed)",
        "required": [item(q) for q in shown], "preferred": [item(q) for q in listed if q.get("kind") == "preferred"] if required else [],
        "screening_note": SCREENING_NOTE, "screening": screening(reply),
        "fixes": [fix_row(f, review, names, role_of, find) for f in fixes if f["action"] != "gap"],
        "gaps": [gap_line(f, "gap", review, names) for f in fixes if f["action"] == "gap"],
        "title": title_line(skim),
        "checks": (review.get("checks") or {}).get("said"), "checks_detail": checks_detail(review.get("checks")),
        "rescored": rescored_line(review), "parked_on": None,
        "rollback": (review.get("rollback") or {}).get("said"),   # a typed revise rolled back, and why (build 7.6)
        "projected": projected_line(review),         # a revised page's projection beside its own review's score (build 7.7)
        "must_haves": must_have_lines(computed, {q.get("id"): q.get("text") for q in listed if q.get("id")}),
        "summary_copy": summary_copy_line(computed),
        "ruled_two": ruled_two_lines(computed),
        "level": (f"Level read: the posting is {asked_level(level)}" if level.get("posting") else "Level read: the posting names no level")
                 + f", the page reads as {level.get('page_reads_as') or 'no level'}",
        "gut": gut_line(gut) if not v2 else "",
    }


def projection_line(projected: dict) -> str:
    """The Scorecard's projection line over Fixes to send (build 7.7): the best combination's projection beside the
    page's as it stands, or why nothing starts ticked."""
    if not projected["chosen"]:
        return (f"Projected score: {projected['now']:g} as the page stands. No combination of these fixes projects higher, "
                "so none starts ticked.")
    return f"Projected score: {projected['score']:g} with the fixes ticked below, {projected['now']:g} as the page stands."


def projected_line(review: dict) -> str:
    """A revised page's projection beside the score its own review gave (build 7.7), or "" for a page no Revise
    projected."""
    projected, score = review.get("projected") or {}, (review.get("computed") or {}).get("score")
    if projected.get("score") is None or score is None:
        return ""
    return f"Projected before the revise: {projected['score']:g}. This page's review gave {score:g}."


def title_line(skim: dict) -> str:
    """The title the review read, not scored, or "" when it read none: a labelled line never prints empty (Robin, Nov 12)."""
    read, match = (skim.get("title_read") or "").strip(), (skim.get("title_match") or "").strip()
    if not read:
        return ""
    return f"Title, not scored: {read}" + (f" ({match})" if match else "")


def gut_line(gut: dict) -> str:
    """The gut call, not scored, or "" when the review gave none: a labelled line never prints empty (Robin, Nov 12)."""
    call, reason = (gut.get("interview") or "").strip(), (gut.get("reason") or "").strip()
    if not call:
        return ""
    return f"Gut call, not scored: {call}." + (f" {reason}" if reason else "")


MUST_HAVE = "missing must-have, nothing in your bank proves it"
DEAL_BREAKER = "possible deal-breaker"               # a must-have gap under CORE_MODE "flag" (Robin, Nov 9, 08:09)


def must_have_lines(computed: dict, texts: dict | None = None) -> list[str]:
    """Each item of `uncovered_core`, by its words: under CORE_MODE "park", why the core rule parked the page (0151),
    shown only on a core-rule park (0157); under "flag", each must-have gap as a possible deal-breaker, shown only beside
    a revise (Robin, Nov 9, 08:09), never beside a send or a park the score rule made. An item is named by its words,
    from its deduction or `texts` (its ID -> its text), never by its ID (Robin, Nov 12)."""
    deducted = {d.get("id"): d.get("why") for d in (computed.get("readings") or {}).get("score", {}).get("deductions") or []}
    why = lambda rid: deducted.get(rid) or (texts or {}).get(rid) or "an item of the posting's list"
    why = {rid: why(rid) for rid in computed.get("uncovered_core") or []}
    if computed.get("core_mode") == "flag":          # must-haves flag, never park: each gap beside a revise (08:09)
        if computed.get("verdict") != "revise":
            return []
        return [f"{DEAL_BREAKER}: {why[rid]}" for rid in computed.get("uncovered_core") or []]
    if computed.get("park_rule") != "core" or computed.get("verdict") != "park":
        return []
    return [f"'{why[rid]}': {MUST_HAVE}" for rid in computed.get("uncovered_core") or []]


RULED_TWO = "ruled two achievements by Robin"


def ruled_two_lines(computed: dict) -> list[str]:
    """Each repeat the review listed on a pair Robin ruled two achievements (meta.two_achievements, issue 221), by its
    words: shown, never counted, no fix and no block."""
    return [f"'{opening(a)}' and '{opening(b)}' were listed as repeating one achievement: {RULED_TWO}, so not counted."
            for a, b in (r.get("texts") or ["", ""] for r in computed.get("ruled_two") or [])]


def summary_copy_line(computed: dict) -> str | None:
    """A typed review's summary copies in words: their points never come back in the reachable score, since no fix
    rewrites the summary (the 7.6 fixes)."""
    copies = [d for d in computed.get("deductions") or [] if d.get("what") == "summary_copy"]
    if not copies:
        return None
    return (f"{count(len(copies), 'summary sentence')} copying a bullet cost {sum(d['points'] for d in copies):g} points, which no "
            "revise takes back: no fix rewrites the summary, so the reachable score keeps them.")


def v2_lines(review: dict, computed: dict, names: Names | None = None) -> dict:
    """The Scorecard's v2 lines (§6, build 7.3): why the page can't be sent (its gates), how many items the votes split
    on, the flags, and what the checks report without points (timeline gaps, generic phrasing). Empty for v1."""
    if computed.get("engine") != "v2":
        return {"gates": [], "uncertain": None, "flags": [], "reported": [], "earlier_rules": False}
    checks = review.get("checks") or {}
    gates = [f"{GATE_WORDS.get(g['gate']) or LEGACY_GATE_WORDS.get(g['gate'], g['gate'])}: {g['said']}" for g in computed.get("gates", [])]
    earlier = any(g["gate"] in LEGACY_GATE_WORDS for g in computed.get("gates", []))
    n = computed.get("uncertain", 0)
    uncertain = (f"{count(n, 'item')} where the votes split, counted against the page in the pessimistic score "
                 f"({computed.get('pessimistic')}) and for it in the optimistic one ({computed.get('optimistic')}).") if n else None
    reported = [g["said"] for g in checks.get("gaps", [])] + [g["said"] for g in checks.get("generic", [])]
    if skipped := review.get("not_scored"):          # logistics and mission: stored, never scored (Robin, Nov 7)
        reported.append("Not scored (logistics or mission): " + "; ".join(f"'{u['text']}'" for u in skipped) + ".")
    if left := computed.get("unanswered"):           # no vote after its re-asks: in no share, never full credit or zero
        said = (names or Names()).replace
        reported.append("Unanswered, left out of the score: " + ", ".join(f"{said(str(u['item']))} ({u['question']})" for u in left) + ".")
    s = computed.get("seniority") or {}
    if not s.get("years_due") and (said := years_said(s)):   # an uncharged shortfall; a charged one shows in the Level row only
        reported.insert(0, said)
    flags = [unscored(computed) if f == "unscored" else FLAG_WORDS.get(f, f) for f in computed.get("flags", [])] + ([EARLIER_RULES] if earlier else [])
    return {"gates": gates, "uncertain": uncertain, "flags": flags, "reported": reported, "earlier_rules": earlier}


# ---------------------------------------------------------------- why each factor scored what it did

IMPACT_WHY = {                                       # why a bullet doesn't count for impact: one phrase, by its result (§6)
    "none": "states no result",
    "stated": "states a result but doesn't measure it",   # whatever its number: a stated bullet's number measures something else
    "measured": "its number lacks context",               # measured, its number_context unclear or none
}
OLD_LIST = "From before the review read every printed bullet: these are the {n} the reviewer chose to list, not necessarily the page's."
SHARE = {1.0: "full points", 0.5: "half points", 0.0: "no points"}
CREDIT_WORDS = {1.0: "in full", 0.5: "half", 0.0: "nothing"}


def share(part: float) -> str:
    """A factor's part of its points in words: 'full points', 'half points', 'no points', else the fraction."""
    return SHARE.get(part, f"{part:g} of the points")


def detail(lines: list[str], cols: list[tuple[str, str]] = (), rows: list[dict] = (), note: str | None = None) -> dict:
    """One factor's why, as the console lays it out: lines, then a table, then a note (§5, §6)."""
    return {"lines": lines, "cols": [list(c) for c in cols], "rows": list(rows), "note": note}


def quoted(text: str | None) -> str:
    return f"'{text}'" if text else ""


def bullet_rows(reply: dict, counts, why) -> tuple[list[dict], int, str | None]:
    """Every bullet the review read, by its first words, with whether it counts and why not: (rows, counted, the
    note marking a review from before it read every printed bullet, else None)."""
    bullets = reply.get("bullets", [])
    rows = [{"bullet": f"'{b.get('start', '')}...'", "counts": "Yes" if counts(b) else "No", "why": "" if counts(b) else why(b)}
            for b in bullets]
    old = bool(bullets) and any("bullet_id" not in b for b in bullets)
    return rows, sum(counts(b) for b in bullets), OLD_LIST.format(n=count(len(bullets), "bullet")) if old else None


def level_rule(gap: int | None) -> str:
    """What the level factor earns for this gap, worded from review_score.LEVEL_PARTS."""
    if gap is None:
        return f"A level the score doesn't know: {share(0.0)}."
    part = review_score.LEVEL_PARTS.get(gap, 0.0)
    if gap == 0:
        return f"At or below the page's level: {share(part)}."
    if gap in review_score.LEVEL_PARTS:
        return f"{count(gap, 'step')} above the page's level: {share(part)}."
    return f"More than {count(max(review_score.LEVEL_PARTS), 'step')} above the page's level: {share(part)}."


def factor_detail(reply: dict, computed: dict | None = None) -> dict:
    """Why each factor scored what it did, worded from the stored reply by score()'s own rules, read from
    review_score and never restated: factor -> detail (§6). An empty list says what score() does with it. A v2
    review's coverage, impact and title read v2's rules (build 7.3). A review with no factor parts, a typed one's
    (build 7.6), has no factor to explain: {} (issue #71)."""
    if computed is not None and not computed.get("parts"):
        return {}
    listed = reply.get("requirements", [])
    scored = review_score.scored_requirements(listed)
    if (computed or {}).get("engine") == "v2":
        return v2_detail(reply, factor_detail({**reply, "requirements": []}), computed)
    if scored:
        kind = "required" if any(q.get("kind") == "required" for q in listed) else "preferred (no required ones listed)"
        places = [q.get("where") for q in scored]
        partial = [w for w in CREDIT if CREDIT[w] < CREDIT["bullet"]]
        out = {"coverage": detail(
            [f"Each {kind} item counts {CREDIT_WORDS.get(CREDIT['bullet'], CREDIT['bullet'])} when a bullet proves it and "
             f"{CREDIT_WORDS.get(CREDIT['summary'], CREDIT['summary'])} when only the summary or skills name it: "
             f"{places.count('bullet')} in a bullet, {sum(p in partial for p in places)} in the summary or skills only, "
             f"{sum(p not in CREDIT for p in places)} missing."],
            [("requirement", "Requirement"), ("where", "Proven"), ("quote", "Quote")],
            [{"requirement": q.get("text", ""), "where": WHERE.get(q.get("where"), q.get("where")), "quote": quoted(q.get("evidence"))}
             for q in scored])}
    else:
        out = {"coverage": detail([f"The review scored no listed items, so this factor takes {share(1.0)}."])}
    cols = [("bullet", "Bullet"), ("counts", "Counts"), ("why", "Why not")]
    no_impact = lambda b: IMPACT_WHY.get(b.get("result"), NO_REASON)
    for factor, counts, why, rule, after in (
            ("impact", review_score.measured, no_impact, "A bullet counts when it gives a measured result with clear context", ""),
            ("clarity", review_score.clear, lambda b: b.get("unclear_because") or NO_REASON,
             "A bullet counts when the reviewer reads it as clear", " Why not is in the reviewer's words.")):
        rows, n, note = bullet_rows(reply, counts, why)
        out[factor] = (detail([f"{rule}: {n} of {len(rows)} do.{after}"], cols, rows, note) if rows
                       else detail([f"The review read no bullets, so this factor takes {share(1.0)}."]))
    out["title"] = detail(["Always full points: tailoring can't change a title. The reader's take is below the table."])
    level = reply.get("level", {})
    out["level"] = detail([f"The posting asks for {asked_level(level) or 'no level'}; the page reads as {level.get('page_reads_as') or 'no level'}. "
                           f"{level_rule(review_score.level_gap(level))}"]
                          + [f"Read in code from {b}." for b in level.get("basis", [])],
                          [("way", "Way"), ("quote", "Quote")],
                          [{"way": "Raises it", "quote": quoted(q)} for q in level.get("raises", [])]
                          + [{"way": "Lowers it", "quote": quoted(q)} for q in level.get("lowers", [])])
    own = reply.get("ownership", {})
    found = len(own.get("evidence", []))
    out["ownership"] = detail([f"Full points take {count(review_score.OWNERSHIP_FULL, 'quote')} of running something live: "
                               f"the reviewer found {count(found, 'quote')}."],
                              [("what", "What"), ("text", "The reviewer's words")],
                              [{"what": "Quote", "text": quoted(q)} for q in own.get("evidence", [])]
                              + [{"what": "Missing", "text": m} for m in own.get("missing", [])])
    traits = reply.get("traits", [])
    out["traits"] = detail([f"A trait counts when the page shows evidence of it: {sum(bool(t.get('evidence')) for t in traits)} of {len(traits)} do."
                            if traits else f"No target traits were read: {share(1.0)}."],
                           [("trait", "Trait"), ("quote", "Evidence")],
                           [{"trait": t.get("trait", ""), "quote": quoted(t.get("evidence")) or "No evidence on the page"} for t in traits])
    names = reply.get("unknown_names", [])
    out["context"] = detail([f"Each name a reader may not know needs its scale on the page: {sum(bool(u.get('context')) for u in names)} of {len(names)} have it."
                             if names else f"No unknown names: {share(1.0)}."],
                            [("name", "Name"), ("quote", "Scale on the page")],
                            [{"name": u.get("name", ""), "quote": quoted(u.get("context")) or "No scale given"} for u in names])
    return out


def short_words(months: int) -> str:
    years, rest = divmod(months, 12)
    return " and ".join(p for p in (count(years, "year") if years else "", count(rest, "month") if rest else "") if p)


def years_said(s: dict) -> str | None:
    """The years shortfall in one line, whenever there is one, and whether it was charged as years or as level (§6)."""
    short = s.get("short_months") or 0
    if not short or s.get("unread"):                 # a page whose years can't be read is never charged for them
        return None
    head = f"The page's work falls {short_words(short)} short of the posting's {s.get('posting_years')}+ years"
    if s.get("charged") == "years":
        place = f", in place of the level's -{s['level_loss']:g}" if (s.get("steps") or 0) > 0 else ""
        return f"{head}: charged as years, -{s['years_due']:g}{place}."
    if s.get("charged") == "level" and s.get("years_due"):
        return f"{head}: charged as level, the larger charge (-{s['level_loss']:g} level points), not also as years (-{s['years_due']:g})."
    return f"{head}: under a year, not charged."


def level_said(s: dict) -> str | None:
    """The level factor's why under v2's seniority rule, or None where v1's rule says it (§6)."""
    if s.get("unread"):
        return "The page's level and years couldn't be read from its titles or dates, so neither is charged (flagged)."
    steps = s.get("steps") or 0
    if steps > 0 and s.get("charged") == "years":
        return (f"The posting is {count(steps, 'level')} above the page's; the years shortfall (-{s['years_due']:g}) is the larger "
                f"charge, so it is charged in the level's place and level keeps its points.")
    if steps < 0:
        return "The posting asks for a lower level than the page reads as: flagged, and level keeps its points."
    return None


def v2_detail(reply: dict, out: dict, computed: dict | None = None) -> dict:
    """v1's factor details, with v2's coverage (four places, CREDIT_V2), impact (credential lines not counted) and
    title (a screen) (§6, build 7.3)."""
    listed = reply.get("requirements", [])
    scored = review_score.scored_requirements(listed)
    c = review_score.CREDIT_V2
    by = {w: sum(q.get("where") == w for q in scored) for w in ("bullet", "summary", "skills", "elsewhere", "missing", "uncertain")}
    out["coverage"] = detail(
        [f"Each item counts {c['shown']:g} when a bullet shows it, {c['named']:g} when the page only names it, {c['elsewhere']:g} when "
         f"it is met elsewhere on the page, and nothing when missing: {by['bullet']} in a bullet, {by['summary'] + by['skills']} named only, "
         f"{by['elsewhere']} elsewhere, {by['missing']} missing" + (f", {by['uncertain']} uncertain." if by["uncertain"] else ".")],
        [("requirement", "Requirement"), ("where", "Proven"), ("quote", "Quote")],
        [{"requirement": q.get("text", ""), "where": WHERE.get(q.get("where"), q.get("where")), "quote": quoted(q.get("evidence"))} for q in scored]
    ) if scored else detail([f"The review scored no listed items, so this factor takes {share(1.0)}."])
    bullets = [b for b in reply.get("bullets", []) if not b.get("credential")]
    rows = [{"bullet": f"'{b.get('start', '')}...'", "counts": "Yes" if review_score.measured(b) else "No",
             "why": "" if review_score.measured(b) else IMPACT_WHY.get(b.get("result"), NO_REASON)} for b in bullets]
    skipped = len(reply.get("bullets", [])) - len(bullets)
    out["impact"] = detail([f"A bullet counts when it gives a measured result with clear context: {sum(r['counts'] == 'Yes' for r in rows)} of "
                            f"{len(rows)} do." + (f" {count(skipped, 'credential line')}, with no result to measure, not counted." if skipped else "")],
                           [("bullet", "Bullet"), ("counts", "Counts"), ("why", "Why not")], rows)
    out["title"] = detail(["A screen, not scored: the title match is shown below and a mismatch is flagged."])
    s = (computed or {}).get("seniority") or {}
    if said := level_said(s):                        # by the rule that scored it (build 7.3)
        out["level"] = {**out["level"], "lines": [said, *out["level"]["lines"][1:]]}
    if said := years_said(s):
        out["level"] = {**out["level"], "lines": [*out["level"]["lines"], said]}
    return out


CHECK_NAMES = {"number": "Number", "duplicate_result": "Same result twice", "duplicate_metric": "Same metric twice",
               "metric_values": "One metric, two values", "date_conflict": "Dates", "duration": "Duration",
               "summary_unbacked": "Summary", "requirement_unproven": "Requirement", "spelling": "Spelling",
               "number_unbacked": "Number, no bank bullet near"}


def asked_level(level: dict) -> str | None:
    """The posting's level as the Scorecard words it: one level, or a range the checks in code read, "senior to staff"."""
    span = level.get("posting_range")
    return f"{span[0]} to {span[1]}" if span and span[0] != span[1] else level.get("posting")


def verdict_word(verdict: str | None) -> str | None:
    """A review's verdict as a word in a line: send, revise, hold; any other value as it is (§6)."""
    return VERDICT_WORDS.get(verdict, verdict)


def day_said(day: str | None) -> str | None:
    """A stored day as the console writes dates, "Nov 2"; None when it can't be read."""
    try:
        when = dt.date.fromisoformat(day or "")
    except ValueError:
        return None
    return f"{when:%b} {when.day}"


def rescored_line(review: dict) -> str | None:
    """What a review rescored by migration 21 scored when it was stored, beside the score it has now (§1, §6)."""
    before, now = review.get("computed_before") or {}, review.get("computed") or {}
    if not review.get("rescored") or before.get("score") is None:
        return None
    day = day_said(review.get("rescored_on"))
    return (f"Rescored with the checks in code{f' on {day}' if day else ''}: {now.get('score')} ({verdict_word(now.get('verdict'))}); "
            f"{before.get('score')} ({verdict_word(before.get('verdict'))}) when it was stored.")


def checks_detail(checks: dict | None) -> dict | None:
    """The Checks row's why (§6): what the checks in code found, each with its sentence, then the title, level and
    context reads, then what they corrected in the review's reply. None for a review from before build 7.2."""
    if not checks:
        return None
    lines = [checks["title"]["said"]] + ([checks["years"]["said"]] if checks.get("years") else [])
    found = sum(f["check"] in review_checks.ERRORS for f in checks.get("findings", []))
    if found != len(checks.get("errors", [])):
        lines.append(f"{count(len(checks['errors']), 'error')} from {count(found, 'finding')}: findings about one fault count once.")
    rows = [{"check": CHECK_NAMES.get(f["check"], f["check"]), "points": "error" if f["check"] in review_checks.ERRORS else "none",
             "said": f["said"]} for f in checks.get("findings", [])]
    rows += [{"check": "Context", "points": "none", "said": c["said"]} for c in checks.get("context", [])]
    fixed = checks.get("corrections", [])
    note = (f"The review's reply was corrected in {count(len(fixed), 'place')} before it was scored: a quote not on the page counts as "
            "missing, and title, level and errors come from code." if fixed else None)
    return detail(lines, [("check", "Check"), ("points", "Points"), ("said", "Found")], rows, note)


def penalty_detail(reply: dict, computed: dict, coded: bool = False) -> dict:
    """The penalties' why: each error and doubt, quoted with the reviewer's concern, and the caps when they bite (§6).
    `coded`: the errors are the checks in code's (build 7.2), each with the check's own sentence."""
    errors, doubts = reply.get("errors", []), reply.get("credibility", [])
    if not errors and not doubts:
        return detail(["No errors or doubts: no penalty."])
    w = review_score
    lines = [f"Each error costs {w.ERROR_PENALTY} points, at most {w.ERROR_CAP}; each doubt costs {w.DOUBT_PENALTY}, at most {w.DOUBT_CAP}: "
             f"{count(len(errors), 'error')} and {count(len(doubts), 'doubt')}, -{computed.get('penalty', 0)}."]
    if w.ERROR_PENALTY * len(errors) > w.ERROR_CAP:
        lines.append(f"The cap holds the errors to -{w.ERROR_CAP}.")
    if w.DOUBT_PENALTY * len(doubts) > w.DOUBT_CAP:
        lines.append(f"The cap holds the doubts to -{w.DOUBT_CAP}.")
    return detail(lines, [("kind", "Kind"), ("quote", "Quote"), ("concern", "Why" if coded else "The reviewer's concern")],
                  [{"kind": "Error, found in code" if coded else "Error", "quote": quoted(e.get("quote")), "concern": e.get("problem", "")} for e in errors]
                  + [{"kind": "Doubt", "quote": quoted(d.get("quote")), "concern": d.get("concern", "")} for d in doubts])


# ---------------------------------------------------------------- what a revise changed, and why


UNLIKE = "Effect not measured: the two reviews weren't scored the same way, one of them before the checks in code."
UNSCORED = "Effect not measured: the earlier page couldn't be read to score its review the way the revised one is scored."
FACTORS_UNSCORED = "Factors not compared: the factors weren't scored on both reviews."   # a review with no parts, as a typed one (issue #71)
NO_EARLIER = "Effect not measured: this revise kept no earlier review."   # a revise from before UI 2 (§6)


def measured(earlier: dict | None, revised: dict | None) -> dict | None:
    """What moved between the two reviews of the posting's one list: each requirement whose place moved,
    with the new review's quote, each factor that moved, largest first, the penalty, and the line above What
    changed that says it all with both scores, and when the score moved less than SPREAD, so. None without
    both (§6). A review with no factor parts (a typed one's, build 7.6) compares what both have, the scores and
    the requirement moves without their points, and says FACTORS_UNSCORED (issue #71)."""
    if not earlier or not revised:
        return None
    if not review_score.scored_alike(earlier, revised):  # like with like, or nothing credited to the revise (§2.6)
        return {"moves": [], "factors": [], "unlike": True,
                "line": UNSCORED if earlier.get("unscored") or revised.get("unscored") else UNLIKE}
    old, new = review_score.scored_reply(earlier).get("requirements", []), review_score.scored_reply(revised).get("requirements", [])
    if [q["text"] for q in old] != [q["text"] for q in new]:
        return None
    before, after = earlier.get("computed") or {}, revised.get("computed") or {}
    a, b = before.get("parts") or {}, after.get("parts") or {}
    weighed = bool(a and b)                          # factors scored on both, never indexed blindly (issue #71)
    scored, w = scored_items(new), review_score.WEIGHTS
    moves = []
    for i in scored:
        p, q = old[i].get("where"), new[i].get("where")
        if p != q:
            points = f" ({(CREDIT.get(q, 0.0) - CREDIT.get(p, 0.0)) * w['coverage'] / len(scored):+.1f})" if weighed else ""
            moves.append({"said": f"{requirement_words(new[i]['text'])} was {PLACE.get(p, p)}, now {PLACE.get(q, q)}{points}",
                          "quote": new[i].get("evidence") or ""})
    moved = sorted(((k, (b[k] - a[k]) * w[k]) for k in w if k not in ("coverage", "title") and k in a and k in b),
                   key=lambda kv: -abs(kv[1])) if weighed else []   # the largest move first, either way
    factors = [f"{FACTOR_NAMES[k].lower()} {points:+.1f}" for k, points in moved if abs(points) >= 0.05]
    number = lambda v: isinstance(v, (int, float))
    if weighed and number(before.get("penalty")) and number(after.get("penalty")) and before["penalty"] != after["penalty"]:
        factors.append(f"errors and doubts {before['penalty'] - after['penalty']:+.1f}")
    said = [m["said"] for m in moves] + factors
    shown = lambda v: "none" if v is None else v      # left out of the public code: the working candidate's own material
    line = f"Score {shown(before.get('score'))} → {shown(after.get('score'))}." + (f" Moved: {'; '.join(said)}." if said else "")
    if not weighed:
        line += f" {FACTORS_UNSCORED}"
    if number(before.get("score")) and number(after.get("score")) and abs(after["score"] - before["score"]) < SPREAD:
        line += f" {WITHIN_SPREAD}"
    return {"moves": moves, "factors": factors, "line": line}


def flat(text: str) -> str:
    return " ".join(re.findall(r"[\w%+.]+", (text or "").casefold()))


def pair_ids(out: list[str], came: list[str], fixes=(), versions=()) -> tuple[list[tuple[str, str]], list[str], list[str]]:
    """(swaps, dropped, added) for one role's outgoing and incoming bullets: paired by the ticked fixes first,
    a ticked drop or add staying unpaired, then by version group, and only then by position (§2.6)."""
    left_out, left_in, pairs, alone_out, alone_in = list(out), list(came), [], set(), set()
    for f in fixes:
        a, target, into = f.get("action"), f.get("target_id"), f.get("with")
        if a == "swap" and target in left_out and into in left_in:
            pairs.append((target, into))
            left_out.remove(target), left_in.remove(into)
        elif a == "drop" and target in left_out:
            alone_out.add(target)
        elif a == "add" and into in left_in:
            alone_in.add(into)
    free_in = lambda: [c for c in left_in if c not in alone_in]
    for gone in [o for o in left_out if o not in alone_out]:
        kin = next((c for c in free_in() if any(gone in g["bullets"] and c in g["bullets"] for g in versions)), None)
        if kin is not None:
            pairs.append((gone, kin))
            left_out.remove(gone), left_in.remove(kin)
    for gone, kin in zip([o for o in left_out if o not in alone_out], free_in()):
        pairs.append((gone, kin))
        left_out.remove(gone), left_in.remove(kin)
    pairs.sort(key=lambda pr: out.index(pr[0]))
    return pairs, left_out, left_in


def repaired(changes: dict, fixes=(), versions=()) -> dict:
    """Stored changes with each role's swaps, drops and adds paired again by pair_ids, so a result stored
    before it pairs as a new one does (§2.6, §6)."""
    roles, text = {}, {}
    for c in changes.get("swapped", []):
        r = roles.setdefault(c["role"], ([], []))
        r[0].append(c["out"]), r[1].append(c["in"])
        text[c["out"]], text[c["in"]] = c["out_text"], c["in_text"]
    for kind, side in (("dropped", 0), ("added", 1)):
        for c in changes.get(kind, []):
            roles.setdefault(c["role"], ([], []))[side].append(c["id"])
            text[c["id"]] = c["text"]
    swapped, dropped, added = [], [], []
    for role, (out, came) in roles.items():
        pairs, gone, new = pair_ids(out, came, fixes, versions)
        swapped += [{"role": role, "out": o, "out_text": text[o], "in": i, "in_text": text[i]} for o, i in pairs]
        dropped += [{"role": role, "id": o, "text": text[o]} for o in gone]
        added += [{"role": role, "id": i, "text": text[i]} for i in new]
    for drop, add in split_pairs(list(fixes)).values():   # a swap across roles is one row (§6)
        gone = next((d for d in dropped if d["id"] == drop.get("target_id")), None)
        came = next((a for a in added if a["id"] == add.get("with")), None)
        if gone and came:
            dropped.remove(gone), added.remove(came)
            swapped.append({"role": gone["role"], "to_role": came["role"], "out": gone["id"], "out_text": gone["text"],
                            "in": came["id"], "in_text": came["text"]})
    return {**changes, "swapped": swapped, "dropped": dropped, "added": added}


def change_rows(changes: dict, names: Names | None = None) -> list[dict]:
    """page_changes' output as rows: what changed, by role (its title and employer), with the IDs each row stands for."""
    role = lambda c: (names or Names()).role(c["role"])
    swapped = lambda c: (lambda out, came: f"{came} in place of {out}")(*pair(c["out_text"], c["in_text"]))
    where = lambda c: f"from {role(c)} to {role({'role': c['to_role']})}" if c.get("to_role") else role(c)
    rows = [{"change": f"Swapped, {where(c)}", "bullet": swapped(c), "full": full(c["out_text"], c["in_text"]),
             "out": c["out"], "in": c["in"], "text": c["in_text"]} for c in changes.get("swapped", [])]
    rows += [{"change": f"Added, {role(c)}", "bullet": words(c["text"]), "full": full(None, c["text"]), "in": c["id"], "text": c["text"]}
             for c in changes.get("added", [])]
    rows += [{"change": f"Dropped, {role(c)}", "bullet": words(c["text"]), "full": full(c["text"], None), "out": c["id"], "text": ""}
             for c in changes.get("dropped", [])]
    rows += [{"change": f"Moved from {c['from']} to {c['to']}, {role(c)}", "bullet": words(c["text"]), "full": full(c["text"], None),
              "moved": c["id"], "text": ""} for c in changes.get("moved", [])]
    rows += [{"change": f"Rewritten, {role(c)}", "bullet": words(c["after"]), "moved": c["id"], "text": c["after"],
              "full": [{"label": "Before", "text": c["before"]}, {"label": "After", "text": c["after"]}]}
             for c in changes.get("rewritten", [])]
    rows += [{"change": "The summary changed", "bullet": "", "full": [], "text": ""}] * bool(changes.get("summary_changed"))
    rows += [{"change": "The skills rows changed", "bullet": "", "full": [], "text": ""}] * bool(changes.get("skills_changed"))
    return rows


def asked_for(row: dict, fix: dict, strict: bool) -> bool:
    """Did this ticked fix ask for this change? Strict: a swap matches both its bullets. Loose: either, since
    page_changes pairs a role's outgoing and incoming bullets in order."""
    a, target, came = fix["action"], fix.get("target_id"), fix.get("with")
    if "moved" in row:
        return a in ("move", "rewrite", "trim") and target == row["moved"]
    out, into = row.get("out"), row.get("in")
    if out and into:
        both = a == "swap" and target == out and came == into
        return both if strict else (a == "swap" and (target == out or came == into)) or (a == "drop" and target == out) \
            or (a == "add" and came == into)
    if into:
        return a in ("add", "swap") and came == into
    if out:
        return a in ("drop", "swap") and target == out
    return False


def planned_for(history: list[dict], row: dict) -> str | None:
    """The requirement the latest plan holding a changed row's bullet answers, as the brief wording's why (#133): what code
    knows of a change whose reason the reply left out. None when no plan names the bullet."""
    bullet = row.get("in") or row.get("moved")
    for e in reversed(history):
        for item in ((e.get("reply") or {}).get("plan") or []):
            if bullet and bullet in (item.get("bullets") or []) and (item.get("text") or "").strip():
                return f"The plan shows it for: {item['text'].strip()}"
    return None


def changed(result: dict, history: list[dict], earlier: dict | None, revised: dict | None, names: Names, role_of, find,
            versions=()) -> dict:
    """What a revise changed, and why: {rows, measured}, the measured effect's line shown above the rows (§6). Why is the first that applies: the ticked
    fix that asked for it, fitting the page, the tailor's own reason, else NO_REASON; a ticked fix the page
    doesn't show is a "Not done" row. A requirement's measured move also goes on the row whose incoming bullet
    holds the new review's quote for it; a row with no share reads NO_SHARE. The stored changes are paired
    again first (repaired)."""
    fix_names = names.with_requirements(review_score.scored_reply(earlier).get("requirements", [])) if earlier else names
    fixes, used, rows = result.get("fixes") or [], set(), []
    fits = [(e["pass"], f, s) for e in history for f in e.get("failures", []) for s in f.get("shorter") or []]
    reasons = [c for e in reversed(history) for c in e.get("changes") or []]
    found = measured(earlier, revised)
    unlike = found["line"] if found and found.get("unlike") else None
    found = None if unlike else found
    moves = list(found["moves"]) if found else []
    for row in change_rows(repaired(result.get("changes") or {}, fixes, versions), names):
        why = None
        for strict in (True, False):
            i = next((i for i, f in enumerate(fixes) if i not in used and asked_for(row, f, strict)), None)
            if i is not None:
                used.add(i)
                used.update(j for j, f in enumerate(fixes) if fixes[i].get("split") and f.get("split") == fixes[i]["split"])   # its why once
                why = f"Your fix: {fix_names.replace(fixes[i].get('serves', ''), UNNAMED)}"
                break
        if why is None and row.get("out") and row.get("in"):
            why = next((f"To fit the page: pass {n} ran about {count(f.get('over') or 0, 'line')} over"
                        for n, f, s in fits if s["for"] == row["out"] and s["use"] == row["in"]), None)
        if why is None:
            ids = {row.get("in"), row.get("out"), row.get("moved")} - {None}
            why = next((names.replace(c["why"]) for c in reasons if c.get("why") and (c.get("bullet") in ids or c.get("replaces") in ids)),
                       None) or planned_for(history, row) or NO_REASON   # a brief change has no why: the plan's item (#133)
        mine = [m for m in moves if m["quote"] and row["text"] and flat(m["quote"]) in flat(row["text"])]
        moves = [m for m in moves if m not in mine]
        rows.append({"change": row["change"], "bullet": row["bullet"], "full": row["full"], "why": why,
                     "effect": ("; ".join(m["said"] for m in mine) or NO_SHARE) if found else "not measured"})
    pairs = split_pairs(fixes)
    for i, f in enumerate(fixes):
        if i not in used:
            if f.get("split") in pairs:              # an undone swap across roles is one row
                drop, add = pairs[f["split"]]
                used.update((fixes.index(drop), fixes.index(add)))
                f = whole_swap(drop, add)
            shown = fix_row(f, earlier or {"reply": {}}, names, role_of, find)
            rows.append({"change": "Not done", "bullet": shown["bullet"], "full": shown["full"],
                         "why": f"Your fix: {shown['why']}", "effect": NO_SHARE if found else "not measured"})
    return {"rows": rows, "measured": found["line"] if found else unlike or NO_EARLIER}


# left out of the public code: the working candidate's own material


def job_view(job: dict, names: Names, role_of, find, versions=()) -> dict:
    """GET /api/jobs/:id's `shown`: each pass's headline, sentences beside the originals, page read and
    review; the landed line; What changed for a revise; the Scorecard for a parked review (§5, §6)."""
    result = job.get("result") or {}
    detail = result.get("detail") or {}
    passes = result.get("layers") or detail.get("passes") or []
    shown_passes = []
    for k, e in enumerate(passes):
        review = (e.get("review") or {}).get("computed")
        failed_read = any(f["layer"] == "page_read" for f in e.get("failures", []))
        said = e.get("warnings_said") or [None] * len(e.get("warnings", []))
        shown_passes.append({
            "headline": plain.headline(e, last=k == len(passes) - 1),
            "failures": [{"said": plain.failure(f, names) if f["layer"] == "revise_stopped" and "kept" in f else f.get("said"),   # worded on read (Nov 12)
                          "original": f"[{f['layer']}] {f['message']}"} for f in e.get("failures", [])],
            "warnings": [{"said": s, "original": w} for w, s in zip(e.get("warnings", []), said)],
            "fallbacks": [{"said": fb.get("said"), "original": f"{fb['id']} fell back ({fb['check']}): {fb['why']}"} for fb in e.get("fallbacks", [])],
            "applied": [{"said": a.get("said") or f"Code {names.replace(a['what'])}: {names.replace(a['why'])}.",
                         "original": f"applied: {a['what']}"}
                        for a in e.get("applied", [])],   # rf-final, Nov 10; its bullets by their words (Robin, Nov 12); its own line (#47)
            "change": f"Your change: {e['change']}" if e.get("change") else None,   # his words, on the pass they reached (issue #37)
            "change_refused": f"Not made: {e['change_refused']}" if e.get("change_refused") else None,
            "restored": (f"Put back the bank's wording on {plain.count(len(e['restored']), 'bullet')} an earlier tailor had rewritten."
                         if e.get("restored") else None),   # rewrites off never locks a page (fix round 1)
            "page_read": plain.page_read(e["page_read"], names, failed_read) if e.get("page_read") else [],
            "review": {"score": review.get("score"), "verdict": review.get("verdict"), "borderline": borderline(review.get("score"), review),
                       "unscored": unscored(review),
                       "landed": result.get("landed_pass") == e["pass"]} if review else None})
    view = {"passes": shown_passes, "landed": f"Pass {result['landed_pass']}'s page landed." if result.get("landed_pass") else None,
            "changes": None, "scorecard": None, "revised": None}
    scores = lambda r: f"earlier {r.get('earlier_score') if r.get('earlier_score') is not None else 'none'}, revised {r.get('revised_score') if r.get('revised_score') is not None else 'none'}"
    if result.get("replaced_by"):
        view["landed"] = f"Revise: replaced by a later Revise before you chose; the earlier page stands. Scores: {scores(result)}."
    elif result.get("landed"):
        view["landed"] = f"Revise: the {result['landed']} page stands. Scores: {scores(result)}."
    elif result.get("reason") == "revise_waiting":
        view["landed"] = f"Revise: a revised page is waiting. Scores: {scores(detail)}."
    if job.get("kind") == "revise_resume" and (result.get("changes") or detail.get("changes")):
        source = detail if detail.get("changes") else result
        revised = source.get("revised_review") or (source.get("columns") or {}).get("review")
        view["changes"] = changed(source, passes, source.get("earlier_review"), revised, names, role_of, find, versions)
        if revised and revised.get("computed"):
            score = revised["computed"].get("score")
            view["revised"] = {"score": score, "verdict": revised["computed"].get("verdict"), "borderline": borderline(score, revised["computed"]),
                               "unscored": unscored(revised["computed"])}
    if result.get("reason") == "review_park" and (detail.get("columns") or {}).get("review"):
        parked = detail["columns"]["review"]
        view["scorecard"] = card(parked, names, role_of, find)
        before = parked.get("computed_before") if parked.get("rescored") else None
        if before:                                   # the verdict it was parked on, beside the rescored one: the job stays parked (§6)
            now = parked["computed"]
            view["scorecard"]["parked_on"] = (f"Parked on {verdict_word(before.get('verdict'))} ({before.get('score')}); rescored with the checks in code, "
                                              f"{verdict_word(now['verdict'])} ({now['score']}). It stays parked until you choose.")
    return view


# ---------------------------------------------------------------- the projected score (build 7.7)

STATUSES = ("missing", "named", "shown")             # worst first
PROOF_STATUS = {"met": "shown", "partial": "named"}  # a reading's proof as the review's statuses read it
MAX_GROUPS = 12                                      # every combination of at most this many fix groups: 4,096 pages
MINUS = "\u2212"                                     # the row's minus sign, "−2.1 points"


def status_rank(status: str | None) -> int:
    return STATUSES.index(status) if status in STATUSES else 0


def better_status(a: str | None, b: str | None) -> str:
    return a if status_rank(a) >= status_rank(b) else b


# ---------------------------------------------------------------- the posting's terms

def term_pattern(term: str) -> re.Pattern:
    """A term as a whole word, case aside: "Go" is never in "good", "C#" never in "C"."""
    return re.compile(rf"(?<![\w#+]){re.escape(term)}(?![\w#+])", re.I)


def posting_terms(items: list[dict], jd: str, vocabulary) -> list[str]:
    """The ledger's technology terms (`clarity.vocabulary(claims)[0]`) the posting asks for: each one its requirement
    list or its text names as a whole word, case aside, in the vocabulary's sorted order. No model call."""
    text = "\n".join([*(review_score.item_text(it) for it in items or [] if it.get("text")), jd or ""])
    return [t for t in sorted(set(vocabulary), key=str.lower) if t.strip() and term_pattern(t).search(text)]


def bullet_terms(text: str, terms: list[str]) -> list[str]:
    """The posting's terms one bullet names."""
    return [t for t in terms if term_pattern(t).search(text or "")]


# ---------------------------------------------------------------- the readings

@dataclass
class Candidate:
    """A bullet a page could print: one the page prints, or a spare under the page's roles."""
    id: str
    text: str
    role: str | None
    printed: bool
    key: str | None = None                           # the review's key for a printed bullet (B1..)


@dataclass
class Read:
    """One candidate bullet's reading, as code corrected it."""
    proves: dict = field(default_factory=dict)       # requirement ID -> shown | named
    measured: bool | None = None
    explained: bool | None = None


def corrected_readings(readings: list[dict], candidates: dict[str, Candidate], item_ids: list[str],
                       name_of=lambda name: None) -> dict[str, Read]:
    """{bullet ID: Read} from the fix call's readings. A reading names its bullet by the review's key for a printed one
    (B3) or by its bank ID; one naming no candidate is dropped, and a second reading of one bullet too. A proof stands
    only for a listed requirement (an ID, or words `name_of` maps to one) with its quote found in that bullet's own
    words; code never raises one. A proof the model called met counts as shown, partial as named."""
    by_key = {c.key: c.id for c in candidates.values() if c.key}
    ids = set(item_ids)
    out: dict[str, Read] = {}
    for r in readings or []:
        bid = by_key.get(str(r.get("bullet") or "").strip()) or str(r.get("bullet") or "").strip()
        if bid not in candidates or bid in out:
            continue
        read = Read(measured=bool(r.get("measured")), explained=bool(r.get("explained")))
        for p in r.get("proves") or []:
            rid = p.get("id") if p.get("id") in ids else name_of(p.get("id"))
            if rid not in ids or p.get("how") not in PROOF_STATUS:
                continue
            if review_score.quote_verified(p.get("quote"), [candidates[bid].text]) != 1:
                continue
            read.proves[rid] = better_status(read.proves.get(rid), PROOF_STATUS[p["how"]])
        out[bid] = read
    return out


# ---------------------------------------------------------------- the projection

class Unprojected(ValueError):
    """A stored review the projection can't read: no readings, or a v2 or typed review that kept no view."""


@dataclass
class ProjectedItem:
    id: str
    text: str
    required: bool
    main: bool


class Projector:
    """One stored review's projection. `review` the stored review; `candidates` {bullet ID: Candidate}, the printed
    ones in print order first; `readings` the fix call's readings (the stored reply's `readings`). `page` everywhere is
    a list of bullet IDs. Raises Unprojected when the review can't be projected."""

    def __init__(self, review: dict, candidates: dict[str, Candidate], readings: list[dict] | None = None):
        self.review, self.candidates = review or {}, candidates
        self.engine = self.review.get("engine", "v1")
        reply = review_score.model_reply(self.review)
        readings = reply.get("readings") if readings is None else readings
        if not readings:
            raise Unprojected("the review read no candidate bullets (a review from before build 7.7)")
        self.page = [c.id for c in candidates.values() if c.printed]
        self.floor: dict[str, str] = {}             # what the page proves with no bullet: the summary, skills, a line
        self.own: dict[str, dict[str, str]] = {}    # a printed bullet's proofs as the review itself read them
        self.items: list[ProjectedItem] = []
        getattr(self, f"_init_{self.engine}")()
        ids = [it.id for it in self.items]
        self.reads = corrected_readings(readings, candidates, ids, self._name_of)

    # -------- what each engine's review read

    def _name_of(self, name):
        from jobagent.agents.review import named_requirement   # the review's one mapping of a requirement's words
        listed = [{"id": it.id, "text": it.text} for it in self.items]
        return named_requirement(name or "", listed)

    def _holders(self, place: str) -> list[str]:
        return [bid for bid in self.page if review_score.place_found(place, [self.candidates[bid].text])]

    def _own(self, bid: str, rid: str, status: str) -> None:
        self.own.setdefault(bid, {})[rid] = better_status(self.own.get(bid, {}).get(rid), status)

    def _init_typed(self) -> None:
        view = self.review.get("view")
        if not view or not self.review.get("items"):
            raise Unprojected("a typed review stored without its view")
        core_any = any(q.get("core") for q in view["requirements"] if q.get("type") in typed.ASKED and q.get("section") == "required")
        for q in view["requirements"]:
            if q.get("type") not in typed.ASKED:
                continue
            req = q.get("section") == "required"
            self.items.append(ProjectedItem(q["id"], q["text"], req, req and (bool(q.get("core")) or not core_any)))
            answer, places = q.get("answer"), q.get("places") or []
            for p in places:
                for bid in self._holders(p["place"]) if p.get("kind") == "bullet" else []:
                    self._own(bid, q["id"], answer)
                if p.get("kind") != "bullet" and answer in ("shown", "named"):
                    self.floor[q["id"]] = better_status(self.floor.get(q["id"]), answer if p.get("kind") == "publication" else "named")
        self.view = view
        self.clear_own = {b.get("id"): not ((b.get("clear") or {}).get("answer") == "no" and not b.get("travel_skip"))
                          for b in view.get("bullets") or [] if b.get("id")}
        self.measured_own = {}

    def _init_v2(self) -> None:
        view = self.review.get("view")
        if not view:
            raise Unprojected("a v2 review stored without its view")
        for q in view["requirements"]:
            req = q["kind"] == "required"
            self.items.append(ProjectedItem(q["id"], q["text"], req, req))
            answer = q["tally"].get("answer")
            proof = [bid for bid in q.get("proof_ids") or [] if bid in self.candidates]
            for bid in proof:
                self._own(bid, q["id"], "shown")
            if answer in ("named", "elsewhere") or (answer == "shown" and not proof):
                self.floor[q["id"]] = answer
        self.view = view
        yes = lambda t: t is None or t.get("answer") != "no"
        self.clear_own = {b.get("id"): yes(b.get("clear")) for b in view["bullets"] if b.get("id")}
        self.measured_own = {b.get("id"): (b.get("outcome") or {}).get("answer") == "yes" for b in view["bullets"] if b.get("id")}

    def _init_v1(self) -> None:
        reply = review_score.scored_reply(self.review)
        if not reply.get("requirements"):
            raise Unprojected("a review with no requirements")
        for i, q in enumerate(reply["requirements"], 1):
            rid = q.get("id") or f"R{i}"
            req = q.get("kind") == "required"
            self.items.append(ProjectedItem(rid, q["text"], req, req))
            where = q.get("where")
            if where == "bullet":
                holders = [b for place in (q.get("evidence") or "").split(review_score.QUOTE_PLACES) if place.strip()
                           for b in self._holders(place)]
                for bid in holders:
                    self._own(bid, rid, "shown")
                if not holders:
                    self.floor[rid] = "shown"            # a role heading, an education or a publications line
            elif where in ("summary", "skills"):
                self.floor[rid] = "named"
        self.v1_where = {(q.get("id") or f"R{i}"): q.get("where") for i, q in enumerate(reply["requirements"], 1)}
        self.reply = reply
        rows = {b.get("bullet_id"): b for b in reply.get("bullets") or [] if b.get("bullet_id")}
        self.clear_own = {bid: review_score.clear(b) for bid, b in rows.items()}
        self.measured_own = {bid: review_score.measured(b) for bid, b in rows.items()}
        self.rows = rows

    # -------- one page

    def proofs(self, bid: str) -> dict[str, str]:
        out = dict(self.own.get(bid, {}))
        for rid, s in (self.reads.get(bid).proves if bid in self.reads else {}).items():
            out[rid] = better_status(out.get(rid), s)
        return out

    def clear(self, bid: str) -> bool:
        if bid in self.clear_own and self.candidates[bid].printed:
            return self.clear_own[bid]
        read = self.reads.get(bid)
        return True if read is None or read.explained is None else read.explained

    def measured(self, bid: str) -> bool:
        if bid in self.measured_own and self.candidates[bid].printed:
            return self.measured_own[bid]
        read = self.reads.get(bid)
        return bool(read and read.measured)

    def statuses(self, page: list[str]) -> dict[str, str]:
        """Each listed item's status on a page: the best any of its bullets proves, never below what the page proves
        without a bullet (the review's own place for it in the summary, the skills or a role line)."""
        out = {}
        for it in self.items:
            floor = self.floor.get(it.id)
            s = "named" if floor == "elsewhere" else floor
            for bid in page:
                s = better_status(s, self.proofs(bid).get(it.id))
            out[it.id] = s if s in STATUSES else "missing"
        return out

    def score(self, page: list[str]) -> float:
        """The page's score by the review's own formula, from the readings and the review's own reads."""
        return round(getattr(self, f"_score_{self.engine}")(list(page)), 2)

    def _score_typed(self, page: list[str]) -> float:
        st = self.statuses(page)
        answers = {rid: {s: 1} for rid, s in st.items()}
        soft = {q["id"]: "present" if q.get("answer") in ("named", "shown") else "missing"
                for q in self.view["requirements"] if q.get("type") in typed.SOFT}
        computed = self.review["computed"]
        on = set(page)
        deductions = computed["readings"]["score"]["deductions"]
        kept = lambda d: all((t.get("id") in on) for t in d.get("targets") or [] if t.get("id"))
        repeats = [{"targets": d.get("targets") or []} for d in deductions if d["what"] == "repeat" and kept(d)]
        copies = [{"targets": d.get("targets") or []} for d in deductions if d["what"] == "summary_copy"]
        unclear = [{"targets": [{"id": bid}]} for bid in page if not self.clear(bid)]
        out = typed.typed_score(self.review["items"], answers, soft, {}, repeats=repeats, summary_copies=copies, unclear=unclear,
                                blocks=computed.get("blocks") or [], checks=dict(computed.get("checks") or {}))
        return out["score_raw"]

    def _score_v2(self, page: list[str]) -> float:
        st = self.statuses(page)
        three = lambda a: review_score.tally([a] * review_score.FULL_VOTES, review_score.CREDIT_V2)
        yes3 = lambda ok: review_score.tally(["yes" if ok else "no"] * review_score.FULL_VOTES, review_score.YES_GOOD)
        reqs = []
        for q in self.view["requirements"]:
            s = st.get(q["id"], "missing")
            if s == "named" and self.floor.get(q["id"]) == "elsewhere":
                s = "elsewhere"
            reqs.append({**q, "tally": three(s), "proof": []})
        rows = {b.get("id"): b for b in self.view["bullets"] if b.get("id")}
        bullets = []
        for bid in page:
            c = self.candidates[bid]
            if c.printed and bid in rows:
                bullets.append(rows[bid])
            else:
                bullets.append({"key": bid, "id": bid, "text": c.text, "role": c.role, "kind": "bullet", "credential": False,
                                "outcome": yes3(self.measured(bid)), "clear": yes3(self.clear(bid))})
        keys = {b.get("key") for b in bullets} | {s.get("key") for s in self.view.get("summary") or []}
        pairs = [p for p in self.view.get("pairs") or [] if set(p.get("keys") or []) <= keys]
        judged = {**self.view, "requirements": reqs, "bullets": bullets, "pairs": pairs}
        return review_score.score_v2(judged)["score"]

    def _score_v1(self, page: list[str]) -> float:
        st = self.statuses(page)
        reqs = []
        for i, q in enumerate(self.reply["requirements"], 1):
            rid = q.get("id") or f"R{i}"
            s, was = st.get(rid, "missing"), self.v1_where.get(rid)
            where = "bullet" if s == "shown" else (was if was in ("summary", "skills") else "summary") if s == "named" else "missing"
            reqs.append({**q, "where": where})
        gone = [self.candidates[b].text for b in self.page if b not in page]
        outside = lambda quote: not any(review_score.quote_verified(quote, [t]) == 1 for t in gone)
        bullets = []
        for bid in page:
            c = self.candidates[bid]
            if c.printed and bid in self.rows:
                bullets.append(self.rows[bid])
            else:
                m = self.measured(bid)
                bullets.append({"result": "measured" if m else "none", "number_context": "clear" if m else "none",
                                "clear": self.clear(bid)})
        own = self.reply.get("ownership") or {}
        r = {**self.reply, "requirements": reqs, "bullets": bullets,
             "ownership": {**own, "evidence": [q for q in own.get("evidence") or [] if outside(q)]},
             "credibility": [d for d in self.reply.get("credibility") or [] if outside(d.get("quote"))]}
        return review_score.score(r)["score"]

    # -------- a page with fixes

    def applied(self, page: list[str], fixes: list[dict]) -> list[str] | None:
        """The page with these fixes made, in order, or None when they conflict: a bullet taken out twice, one brought
        in twice or already printed, or a fix whose bullet isn't a candidate. A rewrite or a trim leaves the bullets as
        they are; its text isn't read until the Revise."""
        out = list(page)
        for f in fixes:
            action, target, came = f.get("action"), f.get("target_id"), f.get("with")
            if action in ("swap", "drop"):
                if target not in out:
                    return None
                out.remove(target)
            if action in ("swap", "add"):
                if came not in self.candidates or came in out:
                    return None
                out.append(came)
        return out

    def terms_on(self, page: list[str], terms: list[str]) -> set:
        return {t for bid in page for t in bullet_terms(self.candidates[bid].text, terms)}


# ---------------------------------------------------------------- the best combination

def lost_main(proj: Projector, before: dict, after: dict) -> list[ProjectedItem]:
    """The posting's main requirements a page shows that the other page no longer shows."""
    return [it for it in proj.items if it.main and before.get(it.id) == "shown" and after.get(it.id) != "shown"]


def trims_term(fix: dict, proj: Projector, terms: list[str]) -> list[str]:
    """The posting's terms a rewrite or a trim would take out of its bullet: a fix may trim a name the posting doesn't
    ask for, never one it does. One with no new text yet (an empty `with`) takes out none (fix round 1)."""
    if fix.get("action") not in ("rewrite", "trim") or fix.get("target_id") not in proj.candidates:
        return []
    if not (fix.get("with") or "").strip():           # no new text before the Revise (a v1 rewrite or trim): nothing taken out
        return []
    had = bullet_terms(proj.candidates[fix["target_id"]].text, terms)
    return [t for t in had if not term_pattern(t).search(fix.get("with") or "")]


def best_combination(proj: Projector, groups: list[list[dict]], valid=lambda page: True, terms: list[str] = ()) -> dict:
    """The best combination of fix groups (each group one row: a split swap's two halves together): every combination,
    each group in or out, conflicting fixes never together, a page `valid` refuses never taken; and, the review's
    rules about crowding, never one that leaves a main requirement the page shows unshown, nor one holding a trim of a
    name the posting asks for. The highest projection wins; a tie the fewer groups, then the earlier rows. With nothing
    above the page as it stands, none. {chosen: [group indexes], score, now}. Past MAX_GROUPS rows, only the first
    MAX_GROUPS are combined."""
    page = proj.page
    now = proj.score(page)
    before = proj.statuses(page)
    usable = [i for i, g in enumerate(groups[:MAX_GROUPS]) if not any(trims_term(f, proj, list(terms)) for f in g)]
    top, chosen = round(now, 2), ()
    for n in range(1, len(usable) + 1):             # fewer rows first, earlier rows first: a tie keeps the one found first
        for combo in itertools.combinations(usable, n):
            got = proj.applied(page, [f for i in combo for f in groups[i]])
            if got is None or not valid(got) or lost_main(proj, before, proj.statuses(got)):
                continue
            if (s := round(proj.score(got), 2)) > top:
                top, chosen = s, combo
    return {"chosen": list(chosen), "score": round(top, 1), "now": round(now, 1)}


# ---------------------------------------------------------------- one row's effect, in words

def unprojected(proj: Projector, group: list[dict], terms: list[str] = ()) -> bool:
    """Is this row a rewrite or a trim the projection can't read, taking out no term the posting asks for? It keeps the
    tick it had before 7.7 (every row but a drop starts ticked); best_combination never picks one on its own, since it
    never moves the projection (Robin, Nov 14)."""
    return (any(f.get("action") in ("rewrite", "trim") for f in group)
            and not any(trims_term(f, proj, list(terms)) for f in group))


def projected_effect(proj: Projector, group: list[dict], terms: list[str] = ()) -> dict:
    """How the projection moves with one row's fixes made on the page as it stands: {points, said}. `said` reads
    "+3.2 points: proves 'React...', which nothing else on the page proves", "−2.1 points: takes out the only bullet
    naming LangGraph, which the posting asks for", or "no change: another bullet already proves 'agent work...'",
    always with why. A rewrite or a trim isn't projected: its text is read only after the Revise."""
    if any(f.get("action") in ("rewrite", "trim") for f in group):
        trimmed = [t for f in group for t in trims_term(f, proj, list(terms))]
        said = "not projected: a rewrite is read only after the Revise" + (
            f"; it takes out {plain.and_list(trimmed)}, which the posting asks for" if trimmed else "")
        return {"points": None, "said": said}
    if all(f.get("action") == "move" for f in group):
        return {"points": 0.0, "said": "no change: the review's score doesn't read bullet order"}
    page = proj.page
    got = proj.applied(page, group)
    if got is None:
        return {"points": None, "said": "not projected: its bullets aren't ones the review read"}
    delta = round(proj.score(got) - proj.score(page), 1)
    before, after = proj.statuses(page), proj.statuses(got)
    reasons = []
    for it in proj.items:
        b, a = before.get(it.id), after.get(it.id)
        words = requirement_words(it.text)
        if status_rank(a) > status_rank(b):
            reasons.append(f"proves {words}, which the page only names" if b == "named" and a == "shown"
                           else f"proves {words}, which nothing else on the page proves" if a == "shown"
                           else f"names {words}, which nothing else on the page does")
        elif status_rank(a) < status_rank(b):
            main = ", one of the posting's main requirements" if it.main else ""
            reasons.append(f"takes out the only bullet proving {words}{main}" if b == "shown"
                           else f"takes out the only bullet naming {words}")
    had, has = proj.terms_on(page, list(terms)), proj.terms_on(got, list(terms))
    for t in sorted(has - had, key=str.lower):
        reasons.append(f"names {t}, which the posting asks for and no other bullet names")
    for t in sorted(had - has, key=str.lower):
        reasons.append(f"takes out the only bullet naming {t}, which the posting asks for")
    clear_before = sum(not proj.clear(b) for b in page)
    clear_after = sum(not proj.clear(b) for b in got)
    if clear_after < clear_before:
        reasons.append("takes out a bullet a hiring manager couldn't explain back")
    elif clear_after > clear_before:
        reasons.append("brings in a bullet a hiring manager couldn't explain back")
    if proj.engine != "typed":
        m_before, m_after = sum(proj.measured(b) for b in page), sum(proj.measured(b) for b in got)
        if m_after != m_before and not reasons:
            reasons.append("changes how many bullets state a measured result")
    if proj.engine == "typed" and delta and not reasons:
        reasons.append("takes out a repeated achievement" if delta > 0 else "changes what the review counts against the page")
    if delta > 0:
        return {"points": delta, "said": f"+{delta:.1f} points: " + "; ".join(reasons or ["the review's formula scores the page higher"])}
    if delta < 0:
        return {"points": delta, "said": f"{MINUS}{abs(delta):.1f} points: " + "; ".join(reasons or ["the review's formula scores the page lower"])}
    return {"points": 0.0, "said": "no change: " + (reasons[0] if reasons else why_unmoved(proj, group, page))}


def why_unmoved(proj: Projector, group: list[dict], page: list[str]) -> str:
    """Why a fix leaves the projection where it is: what it brings or takes is proven by another bullet already, or
    is nothing the posting lists."""
    brought = [f["with"] for f in group if f.get("action") in ("swap", "add") and f.get("with") in proj.candidates]
    taken = [f["target_id"] for f in group if f.get("action") in ("swap", "drop") and f.get("target_id") in proj.candidates]
    rest = [b for b in page if b not in taken]
    for bid in brought + taken:
        for rid, s in proj.proofs(bid).items():
            others = [b for b in rest if status_rank(proj.proofs(b).get(rid)) >= status_rank(s)]
            if others or status_rank(proj.floor.get(rid)) >= status_rank(s):
                it = next(i for i in proj.items if i.id == rid)
                return f"another bullet already proves {requirement_words(it.text)}" if others else \
                    f"the page already names {requirement_words(it.text)} elsewhere"
    if brought:
        return "it proves nothing the posting lists that the page doesn't already prove"
    return "nothing the posting lists depends on it"
