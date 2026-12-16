"""
The candidate's record as the typed review reads it: years from role and project dates, degrees and clearance from the
profile. Implements docs/architecture.md §2.6 ("The review, typed", build 7.6).

Years are never asked of a model and never "named": code computes them from the record (config/claims.yaml), overall
from his work roles and per skill from the projects whose `tech` lists the skill. Degrees and clearance come from
config/profile.yaml's `record` block (rule 2): a key it lacks fails loudly (rule 6), naming it.

  parse_period   a ledger period ("2017-04 to 2022-09", "about 2019-2020", "2018", "2026-10 to present") as months
  record_months  the months a years item's experience kind counts: industry (work roles), research (his stated research
                 years), any (both, each month once)
  skill_years    a skill's years from the ledger's `skills:` block, Robin's own figures; None when he didn't list it
  profile_record his degrees and clearance from the profile
"""

import datetime
import re
from pathlib import Path

from jobagent.verify import review_score
from jobagent.yamlio import load_yaml

ROLE_KINDS = ("work", "research", "degree")          # claims.yaml roles' `kind` (build 7.6): only work and research count
DEGREES = ("bachelor", "master", "phd")              # in order: a floor is met by its level or a higher one
DEGREE_STATUS = ("completed", "in_progress")
# The tech names the ledger and postings spell differently: names only, never meaning (build 7.6).
ALIASES = {"golang": "go", "postgres": "postgresql", "k8s": "kubernetes", "node": "node.js", "nodejs": "node.js",
           "js": "javascript", "ts": "typescript", "react": "react.js", "vue": "vue.js", "nuxt": "nuxt.js", "express": "express.js",
           "next": "next.js", "mongo": "mongodb", "amazon web services": "aws", "gcp": "google cloud"}

DATE = r"(\d{4})(?:-(\d{2})(?!\d))?"
PERIOD = re.compile(rf"^(?:about\s+)?{DATE}(?:\s*(?:to|until|-|–)\s*(?:{DATE}|(present)))?", re.I)


def parse_period(text: str | None, today: datetime.date | None = None) -> set | None:
    """The months a period covers, as (year, month) pairs, both ends included; a year alone its twelve months, an open
    end ("to present") up to `today`, and every end clamped to `today`, so no future month counts; None when its opening isn't a date (an end in words, "until account managers took
    over", reads as unread too, since its end isn't a date)."""
    today = today or datetime.date.today()
    m = PERIOD.match((text or "").strip())
    if not m:
        return None
    y1, m1, y2, m2, present = m[1], m[2], m[3], m[4], m[5]
    rest = (text or "").strip()[m.end():].strip()
    if not (y2 or present) and rest.lower().startswith(("until", "to ")):
        return None
    start = (int(y1), int(m1) if m1 else 1)
    if present:
        end = (today.year, today.month)
    elif y2:
        end = (int(y2), int(m2) if m2 else 12)
    else:
        end = (int(y1), int(m1) if m1 else 12)
    end = min(end, (today.year, today.month))         # a period ending past today counts to today only
    if end < start:
        return None
    months, (y, mo) = set(), start
    while (y, mo) <= end:
        months.add((y, mo))
        y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
    return months


EXPERIENCE_KINDS = ("industry", "research", "any")    # a years item's `experience_kind` (Robin, Nov 8)
LEVELS = ("expert", "advanced", "intermediate", "beginner")   # a `skills:` entry's level


def work_months(claims: dict, today: datetime.date | None = None) -> tuple[set, list]:
    """(the months his work roles cover, counted once; the work roles with no readable period, never guessed)."""
    months, unread = set(), []
    for role in claims.get("roles") or []:
        if role.get("kind") not in ROLE_KINDS:
            unread.append(role.get("employer"))
            continue
        if role["kind"] != "work":
            continue
        got = parse_period(role.get("period"), today)
        if got is None:
            unread.append(role.get("employer"))
        else:
            months |= got
    return months, unread


def research_months(claims: dict, today: datetime.date | None = None) -> tuple[set, list]:
    """(his research months: each research role's `research_years`, Robin's stated figure, as the months ending today;
    the research roles stating none). A research role's period never counts: his figure does (Robin, Nov 8)."""
    today = today or datetime.date.today()
    months, unread = set(), []
    for role in claims.get("roles") or []:
        if role.get("kind") != "research":
            continue
        years = role.get("research_years")
        if not isinstance(years, (int, float)) or isinstance(years, bool) or years <= 0:
            unread.append(role.get("employer"))
            continue
        y, m = today.year, today.month
        for _ in range(round(years * 12)):
            months.add((y, m))
            y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return months, unread


def record_months(claims: dict, kind: str = "any", today: datetime.date | None = None) -> dict:
    """{months, unread}: the months a years item of this `experience_kind` counts (Robin, Nov 8): industry, his work roles
    only; research, his research years; any, both, each month counted once. A role with no kind or no readable period,
    or a research role stating no years, is listed in `unread`, never guessed."""
    if kind not in EXPERIENCE_KINDS:
        raise ValueError(f"experience kind {kind!r}: one of {', '.join(EXPERIENCE_KINDS)}")
    work, work_unread = work_months(claims, today) if kind in ("industry", "any") else (set(), [])
    research, research_unread = research_months(claims, today) if kind in ("research", "any") else (set(), [])
    return {"months": len(work | research), "unread": work_unread + research_unread}


# Names read in their exact case only, never case aside (Robin, Nov 11): "ReAct", the agent pattern, is never React.js's
# alias "React". tech_name keeps such a name's case, so it can't equal any other name, all of which it folds.
EXACT_CASE = frozenset({"ReAct"})
EXACT_WORD = re.compile(r"(?<![\w.])(?:" + "|".join(map(re.escape, sorted(EXACT_CASE))) + r")(?![\w+#])")


def tech_name(name: str) -> str:
    if (kept := (name or "").strip(" .")) in EXACT_CASE:
        return kept
    n = review_score.strict(name or "").strip(" .")
    return ALIASES.get(n, n)


def mentions(text: str, name: str) -> bool:
    """Does `text` name `name` as a word? Case aside, except an exact-case name, which matches only as written and is
    never read as another name case aside ("ReAct" is never "React")."""
    pattern = rf"(?<![\w.]){re.escape(name)}(?![\w+#])"
    if name in EXACT_CASE:
        return re.search(pattern, text) is not None
    return re.search(pattern, EXACT_WORD.sub(" ", text), re.I) is not None


def skills_block(claims: dict) -> list[dict]:
    """claims.yaml's `skills:` block, Robin's own figures (Nov 8): [{name, years, level, aliases, row}], each checked, `row`
    the label of the versions' skills row it prints under or none (issue 364); ValueError
    naming every entry held wrongly, never a default (rule 6). A skill he chose not to list isn't in it."""
    entries = claims.get("skills") or []
    problems = []
    for n, s in enumerate(entries, 1):
        if not isinstance(s, dict) or not isinstance(s.get("name"), str) or not s["name"].strip() \
                or not isinstance(s.get("years"), (int, float)) or isinstance(s.get("years"), bool) or s["years"] < 0 \
                or s.get("level") not in LEVELS or not isinstance(s.get("aliases") or [], list) \
                or not (s.get("row") is None or isinstance(s["row"], str) and s["row"].strip()):
            problems.append(f"skills #{n} (name, years 0 or more, level one of {', '.join(LEVELS)}, aliases a list, "
                            "row a skills row's label or none)")
    if problems:
        raise ValueError("config/claims.yaml's skills block: " + "; ".join(problems))
    return entries


def listed_skills(claims: dict) -> dict:
    """Each name and alias of the skills block, through tech_name, to its entry."""
    return {tech_name(n): s for s in skills_block(claims) for n in [s["name"], *(s.get("aliases") or [])]}


def skills_lists(inventory: list[str], familiar: list[str], claims: dict) -> tuple[list[str], list[str], dict]:
    """candidate.md's "not in the inventory" and "working familiarity" lists with the skills block applied, the block
    winning where they disagree (Robin, Nov 8): a skill the block lists leaves "not in the inventory"; one listed at
    expert, advanced or intermediate leaves "working familiarity"; every beginner skill is working familiarity. Returns
    (inventory, familiar, changes): each term that moved, by direction. candidate.md itself is never edited."""
    listed = listed_skills(claims)
    level = lambda t: (listed.get(tech_name(t)) or {}).get("level")
    changes = {"not in the inventory to listed": [], "not in the inventory to working familiarity": [],
               "working familiarity to listed": [], "added to working familiarity": []}
    kept_inventory = []
    for t in inventory:
        if level(t) is None:
            kept_inventory.append(t)
        else:
            changes["not in the inventory to working familiarity" if level(t) == "beginner" else "not in the inventory to listed"].append(t)
    kept_familiar = []
    for t in familiar:
        if level(t) in (None, "beginner"):
            kept_familiar.append(t)
        else:
            changes["working familiarity to listed"].append(t)
    have = {tech_name(t) for t in kept_familiar}
    for s in skills_block(claims):
        if s["level"] == "beginner" and not ({tech_name(n) for n in [s["name"], *(s.get("aliases") or [])]} & have):
            kept_familiar.append(s["name"])
            if not any(tech_name(t) in {tech_name(n) for n in [s["name"], *(s.get("aliases") or [])]} for t in inventory):
                changes["added to working familiarity"].append(s["name"])
    return kept_inventory, kept_familiar, changes


def skill_years(skill: str, claims: dict) -> dict | None:
    """The `skills:` entry a skill names, its name or an alias matched case aside through ALIASES, or None: a skill not
    in the block is unread, never counted from the ledger's tech lists (Robin, Nov 8)."""
    want = tech_name(skill)
    for s in skills_block(claims):
        if want in {tech_name(x) for x in [s["name"], *(s.get("aliases") or [])]}:
            return s
    return None


NUMBER_WORDS = {w: n for n, w in enumerate(("zero one two three four five six seven eight nine ten eleven twelve "
                                             "thirteen fourteen fifteen").split())}
YEARS_CLAIM = re.compile(r"\b(\d+|" + "|".join(NUMBER_WORDS) + r")\+?\s+years?\s+(of|in|with|as|on|at)\s+([^.;,]+)", re.I)
ROLE_YEARS = ("as", "on", "at")                      # left out of the public code: the working candidate's own material


def role_names(claims: dict) -> tuple[set, set]:
    """left out of the public code: the working candidate's own material"""
    names, heads = set(), set()
    for role in claims.get("roles") or []:
        found = [role.get(k) for k in ("employer", "project_employer", "title", "page_title")]
        found += [x.get("title") for k, v in role.items() if k != "held" and isinstance(v, list) for x in v if isinstance(x, dict)]
        for name in filter(None, found):
            names.add(" ".join(str(name).lower().split()))
            if k := re.sub(r"[^a-z]", "", str(name).split()[-1].lower()):
                heads.add(k)
        for described in filter(None, (role.get("product"), role.get("discipline"))):   # left out of the public code: the working candidate's own material
            words = re.split(r"[;(]", str(described))[0].lower().split()
            if len(words) >= 2:
                names.add(" ".join(words[-3:]))
    return names, heads


def names_role(words: str, claims: dict) -> bool:
    """Do the words after "as/on/at" name a ledger role, title or employer (a role's period, the ledger's duration
    check), not just any phrase ("six years at scale with Python" names none)?"""
    names, heads = role_names(claims)
    low = " ".join(words.lower().split())
    return any(n in low for n in names) or any(re.search(rf"\b{re.escape(h)}s?\b", low) for h in heads)


def summary_years(summary: list[str], claims: dict, today: datetime.date | None = None) -> list[tuple[int, str]]:
    """The summary's years claims that match neither the `skills:` block nor his overall years (Robin, Nov 8): [(sentence

left out of the public code: the working candidate's own material
"""
    skills = skills_block(claims)
    overall = {record_months(claims, k, today)["months"] // 12 for k in ("industry", "any")}
    out = []
    for i, sentence in enumerate(summary, 1):
        for m in YEARS_CLAIM.finditer(sentence):
            if m[2].lower() in ROLE_YEARS and names_role(m[3], claims):   # a role's period: the ledger's check
                continue
            n = int(m[1]) if m[1].isdigit() else NUMBER_WORDS[m[1].lower()]
            rest = m[3]
            named = next((s for s in skills if any(mentions(rest, x) for x in [s["name"], *(s.get("aliases") or [])])), None)
            if named is not None:
                if n not in {int(named["years"]), round(named["years"])}:
                    out.append((i, f"states {n} years of {named['name']}; the skills block holds {named['years']:g}"))
            elif n not in overall:                      # "twelve years at top companies": his overall years (0128)
                out.append((i, f"states {n} years of {rest.strip()}; his overall years are {' or '.join(map(str, sorted(overall)))}"))
    return out


def profile_record(path: Path) -> dict:
    """{degrees: [{degree, field, status}], clearance}: config/profile.yaml's `record` block (§7, build 7.6). ValueError
    naming every key it lacks or holds wrongly: never a default (rule 6)."""
    profile = load_yaml(Path(path).read_text(encoding="utf-8")) or {}
    rec = profile.get("record")
    problems = []
    if not isinstance(rec, dict):
        raise ValueError("config/profile.yaml has no `record:` block: add record.degrees and record.clearance (§7)")
    degrees = rec.get("degrees")
    if not isinstance(degrees, list) or not degrees:
        problems.append("record.degrees (missing)")
    else:
        for n, d in enumerate(degrees, 1):
            if not isinstance(d, dict) or d.get("degree") not in DEGREES or d.get("status") not in DEGREE_STATUS:
                problems.append(f"record.degrees #{n} (degree one of {', '.join(DEGREES)}, status one of {', '.join(DEGREE_STATUS)})")
    if not isinstance(rec.get("clearance"), str):
        problems.append("record.clearance (missing: a string, such as none)")
    if problems:
        raise ValueError("config/profile.yaml's record block: " + "; ".join(problems) + " (§7)")
    return {"degrees": degrees, "clearance": rec["clearance"]}


def highest_degree(degrees: list[dict], *, in_progress: bool) -> int:
    """The level of his highest degree (DEGREES' index), a degree in progress counted only when `in_progress`; -1 with none."""
    levels = [DEGREES.index(d["degree"]) for d in degrees if d["status"] == "completed" or in_progress]
    return max(levels, default=-1)
