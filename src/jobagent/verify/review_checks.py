"""
The review's checks in code: lookups and arithmetic over the page as printed, the
Implements docs/architecture.md §2.6.

left out of the public code: the working candidate's own material
"""

import collections
import datetime
import functools
import json
import os
import pathlib
import re
import types

from jobagent.verify import ledger as ledger_mod
from jobagent.verify import review_score
from jobagent.verify.ai_tells import PAST_IRREGULAR
from jobagent.verify.clarity import versions_of

DICTIONARY = pathlib.Path("/usr/share/dict/words")   # the system word list; missing, the spelling check raises
WORDS_ENV = "JOBAGENT_WORDS"                         # when set, names the word list read in its place, with no fallback (§2.6)

# ---------------------------------------------------------------- the page as printed, in its blocks

SECTION_LINE = re.compile(r"^== (.*?) ==")           # a section heading in the skim view
BULLET_MARK = review_score.BULLET_MARK
# A printed block's credit in v1's coverage (§2.6): what states a fact credits as a bullet; what only names a
# thing (the summary, the header, any other line) as the summary; the skills as the skills.
AS_WHERE = {"bullet": "bullet", "heading": "bullet", "education": "bullet", "publication": "bullet",
            "summary": "summary", "header": "summary", "other": "summary", "skills": "skills"}
RANK = {"bullet": 0, "heading": 1, "education": 2, "publication": 3, "summary": 4, "header": 5, "other": 6, "skills": 7}   # best first


def flat(text: str) -> str:
    """Text with every run of whitespace one space: the PDF spaces words out."""
    return " ".join(text.split())


def sections_of(skim_view: str) -> list[str]:
    """The page's section headings, as the skim view names them, case gone."""
    return [flat(m[1]).casefold() for m in map(SECTION_LINE.match, skim_view.splitlines()) if m]


def section_kind(section: str) -> str:
    """What a section's blocks are: a role's heading and bullets, education, skills, publications, or other lines."""
    if "experience" in section or "project" in section:
        return "roles"
    if "education" in section:
        return "education"
    if "skill" in section:
        return "skills"
    if "publication" in section:
        return "publication"
    return "other"


def items_of(fields: dict, bullets: list[dict]) -> list[dict]:
    """The page as printed, one item per block of review_score.printed_blocks, 7.1's block set, in print order
    (§2.6), each {kind, section, text, body, heading, key, id}: `text` the block exactly, which every quote is
    verified and placed over; `body` the block less the section heading lines the skim view names. Before the
    first section the first block is the header (name and contact) and the rest the summary; in a section of
    roles a block a "•" line starts is a bullet and any other a heading, `heading` the index of the heading a
    bullet prints under; a block that is only a section heading is other. `key` and `id` are a bullet's page key
    and bank ID when its words are one page bullet's."""
    text = fields["resume_text"]
    sections = set(sections_of(fields.get("skim_view", "")))
    starts = {line.lstrip()[len(BULLET_MARK):].strip() for line in text.splitlines() if line.lstrip().startswith(BULLET_MARK)}
    by_words = {}
    for b in bullets:
        by_words.setdefault(review_score.compared(b["text"]), []).append(b)
    out, section, heading = [], "", None
    for block in review_score.printed_blocks(text):
        body, first_section = [], None
        for line in block.split("\n"):
            if flat(line).casefold() in sections:
                section, heading = flat(line).casefold(), None   # a new section: no bullet in it prints under the last one's heading
            else:
                if not body:
                    first_section = section
                body.append(line)
        if not body:
            kind = "other"
        elif not first_section:
            kind = "header" if not out else "summary"
        else:
            kind = {"roles": "bullet" if body[0] in starts else "heading"}.get(section_kind(first_section), section_kind(first_section))
        found = by_words.get(review_score.compared("\n".join(body)), []) if kind == "bullet" else []
        out.append({"kind": kind, "section": first_section or section, "text": block, "body": "\n".join(body),
                    "heading": heading if kind == "bullet" else None,
                    "key": found[0]["key"] if len(found) == 1 else None, "id": found[0].get("id") if len(found) == 1 else None})
        if kind == "heading":
            heading = len(out) - 1
    return out


# ---------------------------------------------------------------- dates, roles and periods

MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
DATE = r"(?:(?P<{0}m>Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+)?(?P<{0}y>(?:19|20)\d\d)"
SPAN = re.compile(DATE.format("a") + r"\s*[–—-]+\s*(?:" + DATE.format("b") + r"|(?P<now>Present|Now|Current|Today))", re.I)
EMDASH = "—"                                         # between a role line's title and its employer, as the PDF prints them


def month_index(year: str, month: str | None, end: bool) -> int:
    """A date as a month count; a year alone is its January as a start and its December as an end."""
    return int(year) * 12 + (MONTHS[month[:3].casefold()] if month else (12 if end else 1)) - 1


def span_of(match: re.Match, today: datetime.date) -> dict:
    """A printed date range as {start, end, months_known, text}, months counted from year 0. A period ends no
    later than today: Present is today, and an end still to come ("Dec 2026") is today too (§2.6)."""
    now = today.year * 12 + today.month - 1
    start = month_index(match["ay"], match["am"], False)
    end = now if match["now"] else min(month_index(match["by"], match["bm"], True), now)
    return {"start": start, "end": end, "months_known": bool(match["am"]) and (bool(match["bm"]) or bool(match["now"])),
            "text": flat(match[0])}


def role_of(item: dict, today: datetime.date) -> dict:
    """A heading read as a role: its title, employer and dates from its first line, and each title its later
    lines name with dates of their own, such as a Team Lead line, which belongs to the role (§2.6)."""
    first, *rest = item["body"].split("\n")
    line = flat(first)
    title, _, after = line.partition(EMDASH) if EMDASH in line else (line, "", "")
    spans = list(SPAN.finditer(line))
    span = span_of(spans[-1], today) if spans else None
    employer = SPAN.sub("", after).split(",")[0].strip(" |") if after else ""
    employer = re.sub(r"\s*\([^()]*\)$", "", employer)   # "Northwind (B2B SaaS)" is Northwind: what it sold is no employer (§2.6)
    titles = []
    for sub in rest:
        for m in re.finditer(r"([A-Z][\w &/-]*?)\s*\(\s*" + SPAN.pattern + r"\s*\)", flat(sub), re.I):
            titles.append({"title": flat(m[1]), "span": span_of(SPAN.search(m[0]), today)})
    return {"title": flat(title), "employer": employer, "span": span, "titles": titles, "section": item["section"]}


def roles_on(items: list[dict], today: datetime.date) -> list[dict]:
    """Every heading on the page as a role, its item's index under `at`, and whether it is a work role: one in a
    section of experience, never a Projects entry or a degree (§2.6)."""
    return [{**role_of(item, today), "at": i, "work": "experience" in item["section"]}
            for i, item in enumerate(items) if item["kind"] == "heading"]


def union_months(spans: list[dict]) -> int:
    """The months a set of date ranges covers, overlaps counted once."""
    covered = set()
    for s in spans:
        covered.update(range(s["start"], s["end"] + 1))
    return len(covered)


# ---------------------------------------------------------------- years of experience

NUMBER_WORDS = {**ledger_mod.NUMBER_WORD_VALUES, "one": 1}
_N = r"\d+|" + "|".join(NUMBER_WORDS)
YEARS = re.compile(rf"(?<![\w.])({_N})\s*(?:\+|plus)?\s*(?:(?:-|–|to)\s*({_N})\s*\+?\s*)?(?:or\s+more\s+)?(years?|yrs?|months?)\b", re.I)
NOT_EXPERIENCE_AFTER = re.compile(r"\s*(?:of\s+age\b|old\b|ago\b|from\s+now\b)", re.I)   # an age, a company's age, a time ago or ahead
NOT_EXPERIENCE_BEFORE = re.compile(r"\b(?:first|next|coming|within|after|in\s+the\s+next)\s+(?:(?:your|the|our)\s+)?(?:first\s+)?$", re.I)


def count_of(word: str) -> int:
    return int(word) if word.isdigit() else NUMBER_WORDS[word.casefold()]


def experience_years(text: str) -> list[dict]:
    """Each "N years" (or months) in `text` that is a length of experience: {low, high, unit, text}, a range read
    as both its ends. One that is an age ("at least 18 years of age"), a company's age ("a 10 years old company"),
    a time ago ("3 years ago") or a time ahead ("within your first 2 years") never counts (§2.6)."""
    out = []
    for m in YEARS.finditer(text):
        if NOT_EXPERIENCE_AFTER.match(text, m.end()) or NOT_EXPERIENCE_BEFORE.search(text[max(0, m.start() - 30):m.start()]):
            continue
        low = count_of(m[1])
        out.append({"low": low, "high": count_of(m[2]) if m[2] else low, "unit": "month" if m[3].casefold().startswith("month") else "year",
                    "text": flat(m[0])})
    return out


# ---------------------------------------------------------------- title and level

LEVELS = review_score.LEVELS                          # junior, mid, senior, staff: the review's scale
LEVEL_WORDS = {"junior": "junior", "jr": "junior", "entry": "junior", "entry-level": "junior", "associate": "junior",
               "new grad": "junior", "intermediate": "mid", "mid": "mid", "mid-level": "mid",
               "senior": "senior", "sr": "senior", "lead": "senior",
               "staff": "staff", "principal": "staff", "distinguished": "staff"}
LEVEL_WORD = re.compile(r"(?<!\w)(" + "|".join(sorted((re.escape(w).replace(r"\ ", r"\s+") for w in LEVEL_WORDS), key=len, reverse=True))
                        + r")(?!\w)\+?", re.I)
# Codes and trailing numerals mean different levels at different companies (a Twilio L2 asks for 2 years; III is
# left out of the public code: the working candidate's own material
LEVEL_CODE = re.compile(r"(?<!\w)(?:L|IC|E|SWE|SDE)\s?\d(?!\w)", re.I)
NUMERAL_END = re.compile(r"\s+(?:I{1,3}|IV|V|VI|\d{1,2})\s*$")
MTS = re.compile(r"member\s+of\s+technical\s+staff|\bMTS\b", re.I)   # an engineer, at no level: its "staff" is no level
# Years of experience by level: the first row whose floor the years reach.
YEARS_LEVEL = ((8, "staff"), (5, "senior"), (2, "mid"), (0, "junior"))
RESEARCH_TITLE = re.compile(r"\bresearch(?:ers?)?\b", re.I)
RESEARCH_ASKED = re.compile(r"\bresearch\s+(?:experience|background)\b|\bexperience\s+(?:in|with|conducting|doing)\s+(?:\w+\s+){0,2}research\b"
                            r"|\bpublication\s+record\b", re.I)
PHD = re.compile(r"\bph\.?\s?d\b", re.I)
OTHER_DEGREE = re.compile(r"\b(?:b\.?s|b\.?a|m\.?s|b\.?sc|m\.?sc|bachelor'?s?|master'?s?|undergraduate)\b", re.I)
HEADS = {"engineer": "engineer", "developer": "engineer", "programmer": "engineer", "swe": "engineer", "sde": "engineer",
         "scientist": "scientist", "researcher": "scientist", "architect": "architect"}
CUT = re.compile(r"\s*(?:,|\s[-–—|:]\s|\||\(|\[).*$")   # a title's core ends at its first comma, dash, bar or bracket


def title_levels(title: str) -> list[str] | None:
    """The levels a title names, [low, high], or None: level words next to each other with only a space between
    are one compound level, its higher word ("Senior Staff" is staff); level words split by a slash, a dash, "to"
    or "or" are a range that names every level in it ("Senior / Staff", "Mid-Senior"). Only the title's core is read,
    before its first comma, dash, bar or bracket as title_core cuts it, so "Software Engineer, Lead Generation" names
    none. Codes, trailing numerals and "Member of Technical Staff" name none (§2.6)."""
    text = LEVEL_CODE.sub(" ", CUT.sub("", flat(MTS.sub(" ", title))))   # the core only: "Software Engineer, Staff Tools" names none
    found = list(LEVEL_WORD.finditer(text))
    if not found:
        return None
    levels, last = [], None
    for m in found:
        level = LEVEL_WORDS[" ".join(m[1].casefold().split())]
        if last is not None and not text[last.end():m.start()].strip():
            levels[-1] = max(levels[-1], level, key=LEVELS.index)   # a compound: "Senior Staff"
        else:
            levels.append(level)
        last = m
    return [min(levels, key=LEVELS.index), max(levels, key=LEVELS.index)]


def title_core(title: str) -> str:
    """A title's core, the words that say what the job is: before its first comma, dash, bar or bracket, case
    gone, its level words, codes and trailing numerals split off, so "Software Engineer 2" is "software engineer" (§2.6)."""
    if MTS.search(title):
        return "member of technical staff"
    core = CUT.sub("", flat(title))
    core = NUMERAL_END.sub(" ", LEVEL_CODE.sub(" ", LEVEL_WORD.sub(" ", core)))
    return " ".join(re.findall(r"[a-z0-9+#]+", core.casefold()))


def head(core: str) -> str | None:
    """A core's family: engineer, scientist or architect, by its last word; an MTS is an engineer."""
    if core == "member of technical staff":
        return "engineer"
    return HEADS.get(core.split()[-1]) if core else None


def title_check(posting_title: str | None, roles: list[dict]) -> dict:
    """The posting's title against the page's work-role titles and title lines, each cut to its core: `exact`
    when a core is the posting's, `adjacent` when one holds the other's words or both share a family, else
    `mismatch`; None with no posting title (§2.6)."""
    page = [r["title"] for r in roles if r["work"]] + [t["title"] for r in roles if r["work"] for t in r["titles"]]
    if not (posting_title or "").strip():
        return {"posting": None, "core": None, "match": None, "page_title": None, "page_titles": page,
                "said": "The posting has no title to match."}
    core = title_core(posting_title)
    best = (2, None)
    for t in page:
        other = title_core(t)
        rank = 0 if other == core else 1 if other and (set(other.split()) <= set(core.split()) or set(core.split()) <= set(other.split())
                                                       or (head(core) and head(core) == head(other))) else 2
        best = min(best, (rank, t), key=lambda x: x[0])
    match = ("exact", "adjacent", "mismatch")[best[0]]
    said = (f"The posting's '{flat(posting_title)}' is {match} to the page's '{best[1]}'." if best[1] and best[0] < 2
            else f"No role title on the page matches the posting's '{flat(posting_title)}'.")
    return {"posting": flat(posting_title), "core": core, "match": match, "page_title": best[1] if best[0] < 2 else None,
            "page_titles": page, "said": said}


def years_level(years: int) -> str:
    return next(level for floor, level in YEARS_LEVEL if years >= floor)


def required_years(items: list[dict]) -> dict | None:
    """The largest years of experience among the required items: {low, high, quote}, the one with the largest
    floor, a range keeping both ends; None when no required item asks for years (§2.6)."""
    best = None
    for item in items:
        if item.get("section") != "required":
            continue
        for y in experience_years(item["text"]):
            if y["unit"] == "year" and (best is None or y["low"] > best["low"]):
                best = {"low": y["low"], "high": y["high"], "quote": item["text"]}
    return best


def posting_level(title: str | None, items: list[dict]) -> dict:
    """The posting's levels, a range [low, high]: the levels its title names, else the levels its largest required
    years reach at either end ("2 to 10+ years" is mid to staff), else None, which costs the page nothing; with its
    years either way (§2.6)."""
    years = required_years(items)
    named = title_levels(title or "")
    if named:
        span, basis = named, f"the title '{flat(title)}'"
    elif years:
        span = [years_level(years["low"]), years_level(years["high"])]
        basis = f"{years['low']}{'' if years['high'] == years['low'] else ' to ' + str(years['high'])}+ years in '{years['quote']}'"
    else:
        span, basis = None, None
    return {"level": span[0] if span else None, "range": span, "years": years["low"] if years else None,
            "years_to": years["high"] if years else None, "years_quote": years["quote"] if years else None, "basis": basis}


def values_research(title: str | None, items: list[dict]) -> str | None:
    """What says the posting values research, or None (§2.6): its title naming research, or a required item asking
    for research experience or a PhD; a PhD listed as one degree among others, or a preferred item, doesn't count."""
    if m := RESEARCH_TITLE.search(title or ""):
        return m[0]
    for item in items:
        if item.get("section") != "required":
            continue
        if m := RESEARCH_ASKED.search(item["text"]):
            return m[0]
        if (m := PHD.search(item["text"])) and not OTHER_DEGREE.search(item["text"]):
            return m[0]
    return None


def research_role(role: dict) -> bool:
    return bool(RESEARCH_TITLE.search(role["title"])) or "research" in role["section"]


def page_level(roles: list[dict], research: bool) -> dict:
    """The page's level: the highest level its work roles' titles and title lines name, else the level its work
    years reach; its years the whole years its work roles cover, months counted once, a research role's only when
    the posting values research (§2.6)."""
    work = [r for r in roles if r["work"] and r["span"] and (research or not research_role(r))]
    years = union_months([r["span"] for r in work]) // 12   # whole years for the level; `months` for the v2 shortfall
    named = [lv for r in roles if r["work"] for t in [r["title"], *(x["title"] for x in r["titles"])] for lv in (title_levels(t) or [])]
    if named:
        level = max(named, key=LEVELS.index)
        basis = "the titles " + ", ".join(f"'{r['title']}'" for r in roles if r["work"] and title_levels(r["title"])) if any(
            title_levels(r["title"]) for r in roles if r["work"]) else "a title line"
    else:
        level, basis = (years_level(years), f"{years} years of work") if work else (None, None)
    months = union_months([r["span"] for r in work])
    return {"level": level, "years": years, "months": months, "research_counted": research, "basis": basis}


def years_short(posting: dict, page: dict) -> int:
    """How many months the page's work falls short of the posting's required years (its low end), 0 when it
    doesn't or the posting asks for none: v2 charges a shortfall of a year or more (§2.6, The review, v2)."""
    if posting.get("years") is None:
        return 0
    return max(0, posting["years"] * 12 - page.get("months", page.get("years", 0) * 12))


def level_steps(posting: list[str] | None, page: str | None) -> int | None:
    """Steps from the page's level to the posting's range: 0 inside it; positive when the range sits above the page,
    measured from its low end; negative when below, from its high end; 0 when the posting names no level; None when
    the page's is unknown. Only a range above the page costs anything (review_score.level_gap)."""
    if page is None:
        return None
    if posting is None:
        return 0
    low, high, at = LEVELS.index(posting[0]), LEVELS.index(posting[1]), LEVELS.index(page)
    return low - at if at < low else high - at if at > high else 0


# ---------------------------------------------------------------- the ledger and the bank

def bank_of(latex: pathlib.Path) -> dict:
    """bullet ID -> its plain text, from the bank the page prints from."""
    return {bid: text for bid, (_, text) in ledger_mod.load_bank(str(pathlib.Path(latex) / "bullets.tex")).items()}


def backers_of(ledger: dict) -> dict:
    """bullet ID -> the projects that back it (their `exemplars`)."""
    out = {}
    for p in ledger.get("projects") or []:
        for bid in p.get("exemplars") or []:
            out.setdefault(bid, []).append(p)
    return out


def content(text: str) -> set[str]:
    return {w for w in review_score.words(text) if w not in STOP and not w.isdigit()}


NEAREST = 0.5                                       # the share of a page bullet's words a bank bullet must hold to be its nearest


def bank_id(item: dict, bank: dict) -> tuple[str | None, str]:
    """The bank bullet a printed bullet is (§2.6): its own ID when the bank holds it, else the bank bullet sharing
    the most of its words, provided that is at least half of the page bullet's words, else None; and how."""
    if item.get("id") in bank:
        return item["id"], "id"
    mine, best = content(item.get("body", item["text"])), (0, None)
    for bid, text in bank.items():
        shared = len(mine & content(text))
        if shared > best[0]:
            best = (shared, bid)
    return (best[1], "nearest") if mine and best[0] / len(mine) >= NEAREST else (None, "none")


# ---------------------------------------------------------------- numbers, read with their units

STOP = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "at", "by", "for", "from", "with", "as", "than", "that", "which",
        "into", "over", "under", "about", "nearly", "only", "up", "per", "its", "their", "his", "her", "each", "every", "all",
        "more", "less", "most", "far", "while", "since", "after", "before", "through", "across", "between", "within", "without",
        "is", "was", "were", "are", "be", "been", "it", "this", "these", "those", "so", "then", "also", "but", "not", "no",
        "around", "roughly", "approximately", "almost", "just", "some", "any", "many", "few", "against", "beyond"}
NUMBER_WORD = "|".join(sorted([*ledger_mod.NUMBER_WORD_VALUES, "half", "double", "doubled", "triple", "tripled"], key=len, reverse=True))
TOKEN = re.compile(r"[\w.,+%×'’/-]+|[^\w\s]")
NUMERIC = re.compile(rf"^(?:x?(?P<n>\d+(?:,\d{{3}})*(?:\.\d+)?)(?P<s>[KMBkmb])?(?P<p>\+)?(?P<u>%|x|×)?(?:-(?P<h>[a-z]+))?|(?P<w>{NUMBER_WORD})(?:-fold)?)$", re.I)
YEAR = re.compile(r"^(?:19|20)\d\d$")
WORD_VALUES = {"half": "50%", "double": "2x", "doubled": "2x", "triple": "3x", "tripled": "3x"}
DURATION_WORDS = {"year": "year", "years": "year", "yr": "year", "yrs": "year", "month": "month", "months": "month"}
DURATION_UNITS = ("year", "month")                   # a number of these is a length of experience, which only date_findings reads


def unit_word(word: str) -> str:
    """A unit's head word, singular, case and a possessive gone: "agencies" and "agency's" are "agency"."""
    w = word.casefold().rstrip("'’").removesuffix("'s").removesuffix("’s")
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith(("sses", "shes", "ches", "xes", "zes")) and len(w) > 4:
        return w[:-2]                                # misses, batches: miss, batch
    if w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        return w[:-1]
    return w


def number_value(token: str) -> tuple[str, str] | None:
    """left out of the public code: the working candidate's own material"""
    m = NUMERIC.match(token)
    if not m or YEAR.match(token):
        return None
    if m["w"]:
        word = m["w"].casefold()
        value = WORD_VALUES.get(word) or str(ledger_mod.NUMBER_WORD_VALUES[word])
    else:
        value = m["n"].replace(",", "") + (m["s"] or "").upper() + (m["p"] or "") + {"×": "x"}.get(m["u"], m["u"] or "")
    kind = "percent" if value.endswith("%") else "multiple" if value.endswith("x") else "count"
    return value.casefold(), kind


def verb(word: str) -> bool:
    """A past tense or participle, which a unit's words never are: "found", "identified", "cut"."""
    w = word.casefold()
    return w.endswith("ed") or w in PAST_IRREGULAR


@functools.lru_cache(maxsize=16)
def tech_pattern(terms: frozenset) -> re.Pattern:
    """One pattern for every technology, longest first, compiled once per ledger's set of terms."""
    return re.compile(r"(?<![\w.])(?:" + "|".join(re.escape(t) for t in sorted(terms, key=lambda t: (-len(t), t))) + r")(?![\w+#])")


def masked(text: str, ledger: dict) -> str:
    """left out of the public code: the working candidate's own material"""
    return tech_pattern(frozenset(ledger_mod.all_tech(ledger.get("projects") or []))).sub(" ", text)


def metrics(text: str, ledger: dict) -> list[dict]:
    """`read_metrics` of the text, read once per text and set of technologies, each caller handed its own dicts."""
    terms = frozenset(ledger_mod.all_tech(ledger.get("projects") or []))
    return [dict(m) for m in _metrics(text, terms)]


@functools.lru_cache(maxsize=4096)
def _metrics(text: str, terms: frozenset) -> tuple:
    return tuple(read_metrics(text, terms))


def read_metrics(text: str, terms: frozenset) -> list[dict]:
    """Each number in `text` with what it measures: {value, kind, unit, after} (§2.6). Its unit is the last word of

left out of the public code: the working candidate's own material
"""
    raw = TOKEN.findall(tech_pattern(terms).sub(" ", flat(text.replace("×", "x"))))
    tokens = [t.strip(",.;:") or t for t in raw]
    marks = {i for i, t in enumerate(raw) if t.endswith((",", ".", ";", ":")) or not re.match(r"\w", t)}   # a mark ends a clause
    found = []

    def run(at: int) -> str | None:
        if at < len(tokens) and (unit := DURATION_WORDS.get(tokens[at].casefold())):
            return unit                              # "5+ years building": a duration, whatever follows
        words, i = [], at
        while i < len(tokens) and len(words) < 3:
            t = tokens[i]
            if not re.match(r"[A-Za-z]", t) or t.casefold() in STOP or number_value(t) or (words and verb(t)):
                break                                # left out of the public code: the working candidate's own material
            words.append(t)
            if t.endswith(("'", "’", "'s", "’s")) or i in marks:
                break
            i += 1
        return unit_word(words[-1]) if words else None

    for i, t in enumerate(tokens):
        read = number_value(t)
        if not read:
            continue
        m = NUMERIC.match(t)
        after = unit_word(m["h"]) if m and m["h"] else (None if i in marks else run(i + 1))
        value, kind = read
        before = [x.casefold() for x in tokens[max(0, i - 2):i]]
        if (before[-1:] == ["over"] or before == ["more", "than"]) and "+" not in value:
            value = at_least(value)                  # "over 40" is 40+, "more than 2,800" 2,800+
        if kind == "percent" and i + 1 < len(tokens) and tokens[i + 1].casefold() in COMPARATIVES:
            kind = "percent-faster"                  # "60% faster" is not "60% less time": a claim of its own
        found.append({"value": value, "kind": kind, "unit": after, "after": after is not None, "at": i})
    for j, f in enumerate(found):                    # left out of the public code: the working candidate's own material
        nxt = found[j + 1] if j + 1 < len(found) else None
        if f["unit"] is None and nxt and nxt["kind"] == f["kind"] and nxt["at"] - f["at"] <= 3 and \
                tokens[f["at"] + 1].casefold() in ("to", "of"):
            f["unit"], f["after"] = nxt["unit"], nxt["after"]
    for f in found:
        if f["unit"] is None:
            i = f["at"] - 1
            if i >= 0 and i not in marks and tokens[i].casefold() in STOP:
                i -= 1
            if i >= 0 and i not in marks and verb(tokens[i]):
                i -= 1                               # "response times cut 60%": the unit is "times", not "cut"
            if i >= 0 and i not in marks and re.match(r"[A-Za-z]", tokens[i]) and tokens[i].casefold() not in STOP \
                    and not number_value(tokens[i]):
                f["unit"] = unit_word(tokens[i])
    clause = {i for i, t in enumerate(raw) if t.endswith((",", ".", ";", ":"))}   # only these end the words a number sat with
    held = frozenset(stem(t) for t in tokens if re.match(r"[A-Za-z]", t) and t.casefold() not in STOP and not number_value(t))
    for f in found:
        f["near"], f["range"] = frozenset(near_words(tokens, clause, f["at"])), None
    for j, f in enumerate(found[:-1]):               # left out of the public code: the working candidate's own material
        nxt = found[j + 1]
        if nxt["kind"] == f["kind"] and nxt["at"] - f["at"] <= 3 and tokens[f["at"] + 1].casefold() in ("to", "of"):
            f["near"] = nxt["near"] = f["near"] | nxt["near"]
            f["range"] = nxt["range"] = f["range"] if f["range"] is not None else f["at"]
    compared = than_words(tokens, clause)
    for f in found:                                  # a word of another number's phrase or of a comparison is that one's
        others = frozenset().union(*(g["near"] for g in found if g is not f))
        f["held"] = held - ((others | compared) - f["near"])
    return [{k: f[k] for k in ("value", "kind", "unit", "after", "near", "held", "range")} for f in found]


COMPARATIVES = {"faster", "quicker", "slower"}


def than_words(tokens: list[str], marks: set[int]) -> frozenset:
    """The distinctive words of each "than" comparison in a text, from "than" to its clause's end or PHRASE tokens:

left out of the public code: the working candidate's own material
"""
    out = set()
    for at, t in enumerate(tokens):
        if t.casefold() != "than":
            continue
        for i in range(at + 1, min(len(tokens), at + 1 + PHRASE)):
            if re.match(r"[A-Za-z]", tokens[i]) and tokens[i].casefold() not in STOP and not number_value(tokens[i]):
                out.add(stem(tokens[i]))
            if i in marks:
                break
    return frozenset(out)


def at_least(value: str) -> str:
    """A value read as at least itself: 40 is 40+, 50% is 50+%."""
    return value[:-1] + "+" + value[-1] if value.endswith(("%", "x")) else value + "+"


PHRASE = 8                                           # the most tokens a number's phrase reaches either side
BREAKS = {"by", "through", "with", "using", "via", "while", "after", "since", "because", "than", "that", "which", "who", "whereas", "when",
          "and", "or"}
# Words that say nothing about which thing a number measures: a rewrite may change them freely (§2.6).
GENERIC = {"make", "made", "cut", "cutting", "raise", "raised", "raising", "increase", "increased", "increasing", "reduce", "reduced",
           "reducing", "lower", "lowered", "improve", "improved", "boost", "boosted", "bring", "brought", "down",
           "faster", "slower", "quicker", "average", "mean", "median", "time", "times", "rate", "rates", "throughput", "speed",
           "total", "overall", "higher", "better", "worse", "number", "count", "amount", "level", "percent", "nearly", "best"}


def stem(word: str) -> str:
    """A word as a number's phrase compares it: singular, case gone, an -ed or -ing ending dropped."""
    w = unit_word(word)
    for suffix in ("ing", "ed"):
        if w.endswith(suffix) and len(w) - len(suffix) >= 3:
            return w[: -len(suffix)]
    return w


GENERIC_STEMS = {stem(w) for w in GENERIC}


def near_words(tokens: list[str], marks: set[int], at: int) -> list[str]:
    """The distinctive words of the noun phrase the number at `at` quantifies (§2.6): the words around it back to the

left out of the public code: the working candidate's own material
"""
    out = []
    for i in range(at - 1, max(-1, at - 1 - PHRASE), -1):
        if i in marks or tokens[i].casefold() in BREAKS or number_value(tokens[i]):
            break
        out.append(i)
    for i in range(at + 1, min(len(tokens), at + 1 + PHRASE)):
        if tokens[i].casefold() in BREAKS or number_value(tokens[i]):
            break
        out.append(i)
        if i in marks:
            break

    def acting(i: int) -> bool:                      # "handling 500", "raising search": an -ing word that does, not one that names
        if not tokens[i].casefold().endswith("ing"):
            return False
        nxt = tokens[i + 1].casefold() if i + 1 < len(tokens) else ""
        return i < at or i in marks or not nxt or nxt in STOP or nxt in BREAKS or bool(number_value(nxt))
    words = (stem(tokens[i]) for i in out if re.match(r"[A-Za-z]", tokens[i]) and tokens[i].casefold() not in STOP
             and not number_value(tokens[i]) and not verb(tokens[i]) and not acting(i))   # a verb says what was done, never which thing
    return [w for w in words if w not in GENERIC_STEMS]


def synonyms(projects: list[dict]) -> set[frozenset]:
    """Unit synonyms from the projects' plain_terms, word by word where a term and its plain form have as many
    words: "web panels" and "web portals" make panel and portal one unit. Nothing else from plain_terms counts."""
    out = set()
    for p in projects:
        for term, plain in (p.get("plain_terms") or {}).items():
            a, b = str(term).split(), str(plain).split()
            if len(a) == len(b):
                out |= {frozenset((unit_word(x), unit_word(y))) for x, y in zip(a, b) if unit_word(x) != unit_word(y)}
    return out


def fact_metrics(project: dict, ledger: dict) -> list[dict]:
    """Every page fact's metrics of one project: its text and each part of its value, read by `metrics`, a value
    part read alone taking the distinctive words of its fact's whole text, since it says what the value measures."""
    out = []
    for f in project.get("facts") or []:
        if ledger_mod.page_fact(f, project):
            text = metrics(str(f.get("text", "")), ledger)
            said = frozenset().union(*(m["near"] for m in text)) if text else frozenset()
            out += text
            words = text[0]["held"] if text else frozenset()
            out += [{**m, "near": m["near"] | said, "held": m["held"] | words} for part in str(f.get("value") or "").split(";") for m in metrics(part, ledger)]
    return out


def sources_of(bid: str, bank: dict, projects: list[dict], ledger: dict, memo: dict | None = None) -> list[dict]:
    """The metrics a page number may be backed by, read the same way the page is: the bank bullet's approved text,
    unless the bullet is held, and each page fact of its projects, its text and each part of its value; a held fact
    is never a page fact (§2.6). `memo` keeps each project's facts read once per folder."""
    memo = {} if memo is None else memo
    out = [] if bid in held_bullets(ledger) else metrics(bank[bid], ledger)
    for p in projects:
        if p["id"] not in memo:
            memo[p["id"]] = fact_metrics(p, ledger)
        out += memo[p["id"]]
    return out


def sat_with(page: frozenset, source: dict, same: set[frozenset], about: frozenset = frozenset(),
             qualifiers: frozenset = frozenset()) -> bool:
    """Does a page number keep its source's subject (§2.6)? At least one distinctive word of the source's phrase, or a

left out of the public code: the working candidate's own material
"""
    near, held = source["near"], source.get("held", frozenset()) | about
    if not near:
        return not page
    alike = lambda a, b: a == b or frozenset((a, b)) in same
    kept = any(alike(p, s) for p in page for s in near)
    added = [p for p in page if not any(alike(p, h) for h in held)]
    new = [p for p in page if p in qualifiers and not any(alike(p, s) for s in near)]
    lost = [q for q in near if q in qualifiers and not any(alike(p, q) for p in page)]
    return kept and not added and not (new and lost)   # left out of the public code: the working candidate's own material


def held_bullets(ledger: dict) -> set[str]:
    """meta.held_bullets: kept in the bank, never printed, so never a source of a page's numbers (§2.6)."""
    return set((ledger.get("meta") or {}).get("held_bullets") or [])


def held(value: str, ledger: dict) -> list[str]:
    """The held or interview facts' values a page number states (ledger.held_values), compared as `metrics` reads
    a number: "15" in "a team of 15 engineers" states TL4's 15."""
    out = []
    for v in ledger_mod.held_values(ledger.get("projects") or [], ledger_mod.OFF_PAGE):   # answer values too (issue 705)
        read = number_value(v.split()[0].rstrip(",.")) if v.split() else None
        if read and read[0] == value:
            out.append(v)
    return out


def key_of(m: dict) -> str:
    """A metric's value and unit, as its fault names it: one error per wrong number (§2.6)."""
    return f"{m['value']}:{m['unit'] or ''}"


def displaced(read: list[dict], bank_read: list[dict]) -> list[tuple[dict, dict]]:
    """(the page metric, the bank metric it displaces) for each number a rewrite puts where its bank bullet printed

left out of the public code: the working candidate's own material
"""
    out = []
    for unit in {(m["unit"], m["kind"]) for m in read}:
        page = collections.Counter(m["value"] for m in read if (m["unit"], m["kind"]) == unit)
        bank = collections.Counter(m["value"] for m in bank_read if (m["unit"], m["kind"]) == unit)
        if not bank:
            continue
        gone, extra = sorted((bank - page).elements()), sorted((page - bank).elements())
        for new, old in zip(extra, gone):
            m = next(x for x in read if (x["unit"], x["kind"]) == unit and x["value"] == new)
            b = next(x for x in bank_read if (x["unit"], x["kind"]) == unit and x["value"] == old)
            out.append((m, b))
    return out


def listed_synonyms(checks: dict | None) -> set[frozenset]:
    """resume-checks.yaml's `number_synonyms`, each a list of terms the number check reads as one subject (uptime and
    availability; latency and response time; problems and issues), each term's distinctive words paired with each
    other term's. The checks' own list, never plain_terms, which the tailor reads as wording to prefer (§2.6)."""
    out = set()
    for group in (checks or {}).get("number_synonyms") or []:
        terms = [{f(w) for w in str(term).split() for f in (unit_word, stem)} for term in group]   # generic words too: quicker is faster
        out |= {frozenset((a, b)) for x in terms for y in terms if x is not y for a in x for b in y if a != b}
    return out


def number_qualifiers(checks: dict | None) -> dict:
    """left out of the public code: the working candidate's own material"""
    out = {}
    for entry in (checks or {}).get("number_qualifiers") or []:
        words = frozenset(stem(str(w)) for w in entry.get("words") or [])
        for project in entry.get("projects") or []:
            out[str(project)] = out.get(str(project), frozenset()) | words
    return out


def number_findings(items: list[dict], bank: dict, ledger: dict, memo: dict | None = None, listed: set | None = None,
                    qualifiers: dict | None = None) -> list[dict]:
    """Every number a printed bullet states that its sources don't hold (§2.6). Every side (the page, the nearest bank
    bullet's approved text, each page fact of that bullet's projects) is read by `metrics`: its value ("over 40" and
    "more than 2,800" as 40+ and 2,800+), its kind (count, percent, multiple, and "60% faster", a claim of its own),
    its unit, and its phrase (`near_words`). A page number is backed by a source with the same value and kind; when the
    page names the unit after the number, the same unit or a synonym of it; and whose subject it keeps (`sat_with`): a
    distinctive word of the source's phrase survives in the page's, and the page's phrase adds none that the source's
    text, or the nearest bank bullet's own words, doesn't hold, a word of another number's phrase or of a "than"
    comparison there never counting as held, and one of the backing projects' `qualifiers` always, though never in place of
    one the source's phrase holds; the two ends of a range are one fault. Synonyms come from the projects' plain_terms and
    resume-checks.yaml's number_synonyms (`listed`). A held bullet's wording and a held fact are never a source: a
    number they alone back is one error, saying it is kept off the page. Where the bank bullet prints a number of the
    same unit and kind that the page no longer prints, the page's new number of that unit is wrong (`displaced`), a
    swap of two values one error. A length of experience ("5+ years building") is the date check's, never a number
    here. One error per wrong number: each finding's fault is its item, value and unit, and each word its phrase adds
    that no source of its value holds, so one borrowed word wrong for two numbers ("since 95% of cache reads were for
    the next ten days") is one error. A bullet with no near bank
    bullet is reported with no points (number_unbacked): a page-only rewrite already passes the tailor's ledger check."""
    backers, out, memo = backers_of(ledger), [], ({} if memo is None else memo)
    kept_back = held_bullets(ledger)
    for i, item in enumerate(items):
        if item["kind"] != "bullet":
            continue
        read = [m for m in metrics(item["body"], ledger) if m["unit"] not in DURATION_UNITS]
        bid, how = bank_id(item, bank)
        if bid is None or bid not in backers:
            if read:
                out.append(finding("number_unbacked", item, "bullet", f"No bank bullet is near '{start(item['body'])}', so its numbers aren't checked."))
            continue
        projects = backers[bid]
        sources, same = sources_of(bid, bank, projects, ledger, memo), synonyms(projects) | (listed or set())
        own = metrics(bank[bid], ledger)              # the bullet's words no number's phrase or comparison holds
        free = frozenset.intersection(*(m["held"] for m in own)) if own else frozenset()
        quals = frozenset().union(*((qualifiers or {}).get(str(p["id"]), frozenset()) for p in projects))
        free |= quals
        as_read = f" (read as {bid}{', the nearest bank bullet' if how == 'nearest' else ''})"
        what = lambda m: f"{m['value']} {m['unit']}" if m["unit"] else m["value"]
        for m in read:                               # and the words its own number in the bullet holds
            about = free.union(*(b["held"] for b in own if b["value"] == m["value"] and b["kind"] == m["kind"]))
            like = [s for s in sources if s["value"] == m["value"] and s["kind"] == m["kind"] and
                    (not m["after"] or s["unit"] == m["unit"] or frozenset((s["unit"], m["unit"])) in same)]
            if any(sat_with(m["near"], s, same, about, quals) for s in like):
                continue
            alike = lambda a, b: a == b or frozenset((a, b)) in same
            added = sorted(w for w in m["near"] if like and not any(alike(w, h) for s in like for h in s["held"] | about))
            kept = held(m["value"], ledger)
            said = (f"'{what(m)}' states {kept[0]!r}, which is kept off the page{as_read}." if kept
                    else f"'{what(m)}' is in no fact of {', '.join(p['id'] for p in projects)}{as_read}.")
            out.append(finding("number", item, "bullet", said, faults=[f"item:{i}:{key_of(m)}", *(f"word:{i}:{w}" for w in added),
                                                                        *([f"range:{i}:{m['range']}"] if m["range"] is not None else [])]))
        if bid not in kept_back:
            for m, b in displaced(read, [x for x in metrics(bank[bid], ledger) if x["unit"] not in DURATION_UNITS]):
                pair = ":".join(sorted((m["value"], b["value"])))
                out.append(finding("number", item, "bullet", f"'{what(m)}' stands where the bank bullet prints '{what(b)}'{as_read}.",
                                   faults=[f"item:{i}:{key_of(m)}", f"swap:{i}:{m['kind']}:{pair}"]))
    return out


def metric_findings(items: list[dict], ledger: dict) -> list[dict]:
    """Two bullets claiming one metric, the same value of the same (unit, kind); and one metric with two values:
    two items, bullets or the summary, giving one (unit, kind) values that share none (§2.6). A repeated metric's
    fault is its pair of bullets, so a duplicated result is one error with it; a value out of step is one finding per
    value of the later item, its fault that item's value and unit, so a number outside the ledger that is also out of
    step with the summary is one error, and two such numbers two."""
    readings = [(i, item, [m for m in metrics(item["body"], ledger) if m["unit"] and m["unit"] not in DURATION_UNITS]) for i, item in enumerate(items)
                if item["kind"] in ("bullet", "summary")]
    out = []
    for a, (i, x, mx) in enumerate(readings):
        keys_x = {}
        for m in mx:
            keys_x.setdefault((m["unit"], m["kind"]), set()).add(m["value"])
        for j, y, my in readings[a + 1:]:
            keys_y = {}
            for m in my:
                keys_y.setdefault((m["unit"], m["kind"]), set()).add(m["value"])
            for key in sorted(keys_x.keys() & keys_y.keys(), key=str):
                shared = keys_x[key] & keys_y[key]
                if shared and x["kind"] == y["kind"] == "bullet":
                    out.append(finding("duplicate_metric", y, "bullet", f"Two bullets claim {sorted(shared)[0]} {key[0]}: '{start(x['body'])}' "
                                       f"and '{start(y['body'])}'.", other=x, faults=[f"pair:{i}:{j}"]))
                elif not shared:
                    for v in sorted(keys_y[key]):        # one finding per value of the later item: one error per wrong number
                        out.append(finding("metric_values", y, y["kind"],
                                           f"One metric, {key[0]}, with two values: {', '.join(sorted(keys_x[key]))} in '{start(x['body'])}' "
                                           f"and {v} in '{start(y['body'])}'.", other=x, faults=[f"item:{j}:{v}:{key[0]}"]))
    return out


def result_findings(items: list[dict], bank: dict, ledger: dict) -> list[dict]:
    """Two printed bullets that are versions of one result, a ledger version group (claims.yaml `versions`), each
    bullet read as its bank bullet (bank_id) (§2.6). The pair is its fault: whatever metrics the two share, one error."""
    groups, out, ids = versions_of({"projects": ledger.get("projects") or []}), [], []
    for i, item in enumerate(items):
        if item["kind"] == "bullet":
            bid, _ = bank_id(item, bank)
            if bid:
                ids.append((i, bid, item))
    for a, (i, x, xi) in enumerate(ids):
        for j, y, yi in ids[a + 1:]:
            group = next((g for g in groups if x != y and x in g["bullets"] and y in g["bullets"]), None)
            if group or x == y:
                states = group["states"] if group else "one bank bullet printed twice"
                out.append(finding("duplicate_result", yi, "bullet", f"Two bullets state one result, {states}: '{start(xi['body'])}' and "
                                   f"'{start(yi['body'])}'.", other=xi, faults=[f"pair:{i}:{j}"]))
    return out


# ---------------------------------------------------------------- dates and durations

def date_findings(items: list[dict], roles: list[dict]) -> list[dict]:
    """Conflicting dates and durations, among work roles only (§2.6): a role that ends before it starts; two work
    roles of one employer that overlap, a month shared at the change aside, and with years alone a year; a title line
    whose dates fall outside its role's; and a stated length of experience longer than the dates it sits under, in
    whole years (66 months hold "five years", never "six") or in months: a bullet's, its role's employer's work
    roles (a Projects entry, its own dates); the summary's, every work role on the page together. Study is never
    compared with work, and overlaps across employers aren't flagged."""
    out = []
    work = [r for r in roles if r["work"] and r["span"]]
    for r in roles:
        if r["span"] and r["span"]["end"] < r["span"]["start"]:
            out.append(finding("date_conflict", items[r["at"]], "heading", f"'{r['title']}' ends before it starts: {r['span']['text']}.",
                               faults=[f"role:{r['at']}"]))
    for a, x in enumerate(work):
        for y in work[a + 1:]:
            if not x["employer"] or x["employer"].casefold() != y["employer"].casefold():
                continue
            first, second = sorted((x, y), key=lambda r: (r["span"]["start"], r["span"]["end"]))
            exact = first["span"]["months_known"] and second["span"]["months_known"]
            overlap = second["span"]["start"] < first["span"]["end"] if exact else second["span"]["start"] // 12 < first["span"]["end"] // 12
            if overlap:
                out.append(finding("date_conflict", items[second["at"]], "heading",
                                   f"'{first['title']}' ({first['span']['text']}) and '{second['title']}' ({second['span']['text']}) at "
                                   f"{first['employer']} overlap.", faults=[f"roles:{first['at']}:{second['at']}"]))
    for r in work:
        for t in r["titles"]:
            outer, inner = r["span"], t["span"]
            if inner["start"] // 12 < outer["start"] // 12 or inner["end"] // 12 > outer["end"] // 12:
                out.append(finding("date_conflict", items[r["at"]], "heading",
                                   f"'{t['title']}' ({inner['text']}) falls outside '{r['title']}' ({outer['text']}).",
                                   faults=[f"title:{r['at']}:{t['title']}"]))
    by_employer = {}
    for r in work:
        by_employer.setdefault(r["employer"].casefold(), []).append(r["span"])
    everything = union_months([r["span"] for r in work])
    for i, item in enumerate(items):
        if item["kind"] not in ("bullet", "summary"):
            continue
        if item["kind"] == "summary":
            limit, under = everything, "the work roles' dates on the page"
        else:
            role = next((r for r in roles if r["at"] == item["heading"]), None)
            if not role or not role["span"]:
                continue
            limit = union_months(by_employer.get(role["employer"].casefold(), []) if role["work"] else [role["span"]])
            under = f"the dates of '{role['title']}'"
        for y in experience_years(flat(item["body"])):
            if (y["high"] > limit // 12) if y["unit"] == "year" else (y["high"] > limit):   # whole years, as the ledger floors a period
                out.append(finding("duration", item, item["kind"], f"'{y['text']}' is longer than {under} ({limit // 12} years, {limit % 12} months).",
                                   faults=[f"duration:{i}:{y['text']}"]))
    return out


# ---------------------------------------------------------------- the summary, the requirements, the context

SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


def bare_numbers(text: str, ledger: dict) -> list[tuple[str, str]]:
    """Every number token in the text as (value, kind), technologies and years left out."""
    return [read for t in TOKEN.findall(masked(flat(text), ledger)) if (read := number_value(t.strip(",.;:")))]


VENUE_LINE = re.compile(r"^[A-Z][A-Za-z]*\s+(?:19|20)\d\d\s+—\s")      # left out of the public code: the working candidate's own material
PAPERS = re.compile(rf"(?<![\w.])(\d+|{_N})\s+(?:peer-reviewed\s+)?(?:papers|publications|articles)\b", re.I)


def entries_listed(items: list[dict]) -> int:
    """left out of the public code: the working candidate's own material"""
    return sum(bool(VENUE_LINE.match(flat(line))) for item in items if item["kind"] == "publication" for line in item["body"].split("\n"))


def summary_findings(items: list[dict], ledger: dict) -> list[dict]:
    """Each summary sentence stating a number no other printed item states with the same value and kind, the
    publications list included and the header left out, a length of experience aside (the date check reads those).
    A count of papers, publications or articles is backed when it equals the entries the publications section
    prints, as "Five peer-reviewed papers" over a list of five is. A sentence stating no number has nothing to
    back, so it is not checked. Reported with no points (§2.6)."""
    stated = {(v, k) for item in items if item["kind"] not in ("summary", "header") for v, k in bare_numbers(item["body"], ledger)}
    listed = entries_listed(items)
    out = []
    for item in items:
        if item["kind"] != "summary":
            continue
        for sentence in SENTENCE.split(flat(item["body"])):
            plain = sentence
            for y in experience_years(sentence):
                plain = plain.replace(y["text"], " ")
            plain = PAPERS.sub(lambda m: " " if listed and count_of(m[1]) == listed else m[0], plain)
            loose = [v for v, k in bare_numbers(ledger_mod.digits(plain), ledger) if (v, k) not in stated]
            if loose:
                out.append(finding("summary_unbacked", item, "summary", f"No other printed item states {', '.join(loose)}: '{start(sentence, 12)}'."))
    return out


def place_of(quote: str | None, items: list[dict]) -> tuple[int | None, str | None]:
    """(review_score.quote_verified over the page's printed blocks, the best place among the blocks holding it) (§2.6).
    Each of a quote's places is found within one block, and the quote's place is the best of its places'; a verified
    quote always has a place, since the blocks are 7.1's own."""
    blocks = [item["text"] for item in items]
    verified = review_score.quote_verified(quote, blocks)
    if verified != 1:
        return verified, None
    best = None
    for place in (quote or "").split(review_score.QUOTE_PLACES):
        if not review_score.words(place):
            continue
        kinds = sorted((item["kind"] for item in items if review_score.place_found(place, [item["text"]])), key=RANK.__getitem__)
        if kinds and (best is None or RANK[kinds[0]] < RANK[best]):
            best = kinds[0]
    return verified, best


def requirement_findings(reply: dict, items: list[dict]) -> tuple[list[dict], list[dict]]:
    """(each listed requirement's quote, placed: {id, text, kind, scored, model, quote, verified, place}, a finding
    for each scored requirement with no verified proof) (§2.6)."""
    listed = reply.get("requirements", [])
    scored = {id(q) for q in review_score.scored_requirements(listed)}
    read, out = [], []
    for n, q in enumerate(listed, 1):
        quote = q.get("evidence") or None
        verified, place = place_of(quote, items)
        read.append({"id": q.get("id") or f"R{n}", "text": q.get("text", ""), "kind": q.get("kind"), "scored": id(q) in scored, "model": q.get("where"),
                     "quote": quote, "verified": verified, "place": place})
        if id(q) in scored and verified != 1:
            why = "the review gave no quote" if verified is None else f"its quote '{quote}' is not on the page"
            out.append({"check": "requirement_unproven", "kind": "requirement", "quote": q.get("text", ""), "faults": [],
                        "said": f"No verified proof of '{q.get('text', '')}': {why}."})
    return read, out


def context_names(checks: dict, ledger: dict, bank: dict, strict: bool = True) -> list[dict]:
    """resume-checks.yaml's context_names, each {name, facts, unknown}: the names a recruiter wouldn't know, with the

left out of the public code: the working candidate's own material
"""
    entries = checks.get("context_names")
    if not entries:
        raise ValueError("resume-checks.yaml has no context_names: the context check needs them (§2.6)")
    facts = {f["id"]: (f, p) for p in ledger.get("projects") or [] for f in p.get("facts") or []}
    kept_back = set((ledger.get("meta") or {}).get("held_bullets") or [])
    printed = " ".join(text for bid, text in bank.items() if bid not in kept_back)
    for entry in entries:
        if not isinstance(entry, dict) or not str(entry.get("name", "")).strip() or not entry.get("facts"):
            raise ValueError(f"a context name needs a name and its scale facts: {entry!r}")
        for fid in entry["facts"]:
            if fid not in facts:
                if not strict:
                    continue
                raise ValueError(f"context name {entry['name']}: no fact {fid} in claims.yaml")
            fact, project = facts[fid]
            if (fact.get("audience") or project.get("audience", "page")) != "page":
                raise ValueError(f"context name {entry['name']}: {fid} is kept off the page, so it is never a scale fact")
            if not fact.get("value"):
                raise ValueError(f"context name {entry['name']}: {fid} has no value to find on a page")
            if not any(scale_found(part, printed) for part in value_parts(fact)):
                raise ValueError(f"context name {entry['name']}: no bank bullet prints {fid}'s value, {fact['value']!r}")
    out = [{"name": e["name"].strip(), "facts": [(fid, facts[fid][0]) for fid in e["facts"] if fid in facts],
            "unknown": [fid for fid in e["facts"] if fid not in facts]} for e in entries]
    return [e for e in out if e["facts"]]


def value_parts(fact: dict) -> list[str]:
    return [ledger_mod.APPROX.sub("", v.strip()) for v in str(fact["value"]).split(";") if v.strip()]


def scale_found(part: str, text: str) -> bool:
    """Is a fact's value part in the text, as ledger.holds reads a held value, × as x and number words as digits?"""
    return ledger_mod.holds(part, ledger_mod.digits(flat(text.replace("×", "x"))))


def names_in(name: str, text: str) -> bool:
    return re.search(rf"(?<![\w]){re.escape(name)}(?![\w])", flat(text)) is not None


def context_findings(entries: list[dict], items: list[dict]) -> list[dict]:
    """Each context name the page prints outside its header and publications (a name only inside a paper's title

left out of the public code: the working candidate's own material
"""
    out = []
    for entry in entries:
        naming = [i for i, item in enumerate(items) if item["kind"] not in ("header", "publication") and names_in(entry["name"], item["body"])]
        if not naming:
            continue
        near = [items[i]["body"] for i in naming] + [item["body"] for item in items if item["kind"] == "bullet" and item["heading"] in naming]
        stated = [fid for fid, fact in entry["facts"] if any(scale_found(part, t) for part in value_parts(fact) for t in near)]
        out.append({"name": entry["name"], "stated": stated, "scaled": bool(stated), "unknown": entry.get("unknown", []),
                    "said": f"{entry['name']}: the page gives its scale ({', '.join(stated)})." if stated
                    else f"{entry['name']}: the page names it and gives none of its scale ({', '.join(fid for fid, _ in entry['facts'])})."})
    return out


# ---------------------------------------------------------------- spelling

SPELLED = ("bullet", "summary", "skills", "heading", "education")   # what the spelling check reads: never the header, publications or other lines
WORD_TOKEN = re.compile(r"[A-Za-z][A-Za-z'’]*(?:-[A-Za-z][A-Za-z'’]*)*")
COMMENT = re.compile(r"(?<!\\)%.*$", re.M)


TECHNICAL = frozenset({"benchmark", "tune"})          # technical words no word list holds, which the check accepts (§2.6)


def word_list() -> str:
    """The word list's path: the file JOBAGENT_WORDS names when it is set, else the system's (§2.6)."""
    return os.environ.get(WORDS_ENV, str(DICTIONARY))


def dictionary(path: str | None = None) -> frozenset:
    """The words of the list at `path`, or at `word_list()`, read from the environment at each call."""
    return _words_at(word_list() if path is None else path)


@functools.lru_cache(maxsize=2)
def _words_at(path: str) -> frozenset:
    p = pathlib.Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"no word list at {p}: the spelling check needs it (§2.6)")
    listed = frozenset(w.strip().casefold() for w in p.read_text(encoding="utf-8", errors="replace").splitlines() if w.strip())
    return listed | TECHNICAL                         # the technical words no word list holds


def named_terms(ledger: dict) -> list[str]:
    """claims.yaml's named term lists (§2.6): each project's tech, employer, paper and plain_terms, each role's
    employer, location, titles and page roles, and each skill of the `skills:` block by its name and aliases, which the
    skills rows print in the posting's words (issue 364; issue 1003). Never a fact's text."""
    out = []
    for skill in ledger.get("skills") or []:
        if isinstance(skill, dict):
            out += [str(skill.get("name", ""))] + [str(a) for a in skill.get("aliases") or []]
    for p in ledger.get("projects") or []:
        out += [str(t) for t in p.get("tech") or []] + [str(p.get("employer", "")), str(p.get("paper", ""))]
        out += [str(x) for pair in (p.get("plain_terms") or {}).items() for x in pair]
    for r in ledger.get("roles") or []:
        out += [str(r.get(k, "")) for k in ("employer", "location", "title", "page_title", "official_titles_shown_beneath")]
        out += [str(x.get("title", "")) for x in (r.get("page_roles") or []) + (r.get("progression") or [])]
    return out


def printed_tex(path: pathlib.Path) -> str:
    """A .tex file's printed words: its comments and its commands gone."""
    return ledger_mod.plain(re.sub(r"\\[A-Za-z]+\*?", " ", COMMENT.sub("", path.read_text(encoding="utf-8")))).replace("{", " ").replace("}", " ")


def words_in(texts: list[str]) -> set[str]:
    found: set[str] = set()
    for text in texts:
        for token in WORD_TOKEN.findall(text):
            for w in [token, *token.split("-")]:
                if w:
                    found |= {w.casefold().replace("’", "'"), ize(w.casefold())}   # as written, and the -ize family as -ize
    return found


def own_words(ledger: dict, latex: pathlib.Path, also: tuple = ()) -> frozenset:
    """The words the page may use beside the dictionary's, each as written and never stemmed, the -ize family also
    read as -ize (§2.6): `ledger`'s named terms and the printed text of the bank and the exemplars (every .tex in
    `latex`, comments left out), and the same of each folder in `also`, today's files beside a frozen bank's own."""
    found = words_in(named_terms(ledger)) | inputs(latex)["tex_words"]
    for folder in also:
        found |= inputs(folder)["words"]
    return frozenset(found)


def folder_key(latex: pathlib.Path) -> tuple:
    """A bank folder as its files stand: its path, and each claims.yaml and .tex file's name, modification time,
    change time and size, so an edit that keeps the modification time is read again."""
    folder = pathlib.Path(latex).resolve()
    files = [f for f in (folder / "claims.yaml", folder.parent / "claims.yaml", *sorted(folder.glob("*.tex"))) if f.exists()]
    return str(folder), tuple((str(f), f.stat().st_mtime_ns, f.stat().st_ctime_ns, f.stat().st_size) for f in files)


def inputs(latex: pathlib.Path) -> dict:
    """A bank folder's inputs, read once while its files stand (folder_key): the ledger, the bank, its named terms'
    and printed text's words, and a memo of each project's fact metrics, the ledger and bank as read-only views (frozen),
    as review_inputs.read_claims hands each caller its own copy."""
    return _inputs(folder_key(latex))


@functools.lru_cache(maxsize=16)
def _inputs(key: tuple) -> dict:
    folder = pathlib.Path(key[0])
    ledger = review_inputs_claims(folder)
    tex_words = words_in([printed_tex(t) for t in sorted(folder.glob("*.tex"))])
    words = frozenset(tex_words | words_in(named_terms(ledger)))
    return types.MappingProxyType({"ledger": frozen(ledger), "bank": frozen(bank_of(folder)), "tex_words": frozenset(tex_words),
                                   "words": words, "facts": {}, "context": {}})


def frozen(value):
    """A read-only view of parsed YAML: mappings as MappingProxyType, lists as tuples, all the way down."""
    if isinstance(value, dict):
        return types.MappingProxyType({k: frozen(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(frozen(v) for v in value)
    return value


def checked_names(checks: dict, latex: pathlib.Path, strict: bool) -> list[dict]:
    """context_names for this folder, checked once per list, folder and strictness."""
    held_in = inputs(latex)
    key = (json.dumps(checks.get("context_names"), sort_keys=True, default=str), strict)
    if key not in held_in["context"]:
        held_in["context"][key] = context_names(checks, held_in["ledger"], held_in["bank"], strict)
    return held_in["context"][key]


VOWELS = set("aeiouy")
# Stressed endings that double their consonant before -ed and -ing: referred, committed, controlled (§2.6).
DOUBLING = {"refer", "prefer", "transfer", "defer", "infer", "confer", "commit", "submit", "admit", "permit", "omit", "emit",
            "transmit", "control", "patrol", "compel", "expel", "propel", "occur", "recur", "incur", "concur", "begin",
            "forget", "regret", "equip", "embed", "acquit"}
# Bases that never double their consonant in any spelling: "targetted" is wrong where "travelled" is British (§2.6).
NEVER_DOUBLE = {"target", "budget", "limit", "visit", "edit", "credit", "profit", "market", "develop", "offer", "deliver", "monitor",
                "inherit", "exhibit", "prohibit"}
PREFIXES = ("re", "pre", "co", "un", "sub", "over", "under", "out", "multi", "cross", "non", "mis", "auto", "de", "dis", "inter",
            "micro", "semi", "super", "post", "anti")   # a prefix on a word that passes passes
IZE = re.compile(r"iz(?:ations?|ing|ed|es|ers?)$")   # the -ize family, read as -ize on both sides


def ize(word: str) -> str:
    """A word of the -ize family as its -ize form: "containerization" and "containerizing" are "containerize"."""
    return IZE.sub("ize", word)


def syllables(word: str) -> int:
    return len(re.findall(r"[aeiouy]+", word))


def cvc(base: str) -> bool:
    """Does the base end consonant, vowel, consonant, its last letter not w, x or y, "qu" counting as one consonant
    (equip doubles: equipped)?"""
    base = base.replace("qu", "q")
    return len(base) >= 3 and base[-1] not in VOWELS | set("wxy") and base[-2] in VOWELS and base[-3] not in VOWELS


def stems(word: str) -> list[str]:
    """The forms a page word may be listed under, by inflection rules (§2.6): itself, a possessive gone; a plural,
    -s or -ies, and -es only after s, x, z, ch or sh; -ing or -ed with the base kept as is, a silent e restored, y
    made ied, or a doubled consonant after a consonant-vowel-consonant base; and the -ize family as -ize. An
    undoubled -ed or -ing is refused on a stressed ending: a one-syllable consonant-vowel-consonant base, which takes in
    blur and spur, one ending in "cur" (occur, recur), or one of the stressed bases that double (DOUBLING: refer,
    commit, control, begin...) ("shiped", "blured", "occured", "refered", "controled"), never on "murmured", "offered"
    or "visited", and -ing on a base still ending in a silent e ("scaleing"). No -ly or -er is stripped. Only the page
    word is stemmed."""
    w = word.casefold().replace("’", "'").removesuffix("'s").rstrip("'")
    out = [w, ize(w)]
    if w.endswith("ies") and len(w) > 4:
        out.append(w[:-3] + "y")
    elif w.endswith("es") and w[:-2].endswith(("s", "x", "z", "ch", "sh")):
        out.append(w[:-2])
    if w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        out.append(w[:-1])
    for suffix in ("ing", "ed"):
        if not w.endswith(suffix) or len(w) - len(suffix) < 2:
            continue
        base = w[: -len(suffix)]
        if suffix == "ed" and base.endswith("i"):
            out.append(base[:-1] + "y")              # copied: copy
        refused = (syllables(base) == 1 and cvc(base)) or base.endswith("cur") or base in DOUBLING or \
            (suffix == "ing" and base.endswith("e") and len(base) > 2 and base[-2] not in VOWELS)
        if not refused:
            out.append(base)
        if not base.endswith("e"):
            out.append(base + "e")                   # scaled, scaling: scale
        if len(base) > 3 and base[-1] == base[-2] and base[-1] not in VOWELS and cvc(base[:-1]) and base[:-1] not in NEVER_DOUBLE:
            out.append(base[:-1])                    # planned: plan; labelled and travelled too, never targetted
    return out


def known(word: str, words: frozenset, own: frozenset, misspelled: frozenset = frozenset()) -> bool:
    """Is the page word spelled right (§2.6)? Never when it, or it after a known prefix, is in resume-checks.yaml's
    `misspellings` ("writting", "rewritting"), whatever a word list holds; never an undoubled -ed or -ing on a base that
    doubles, a stressed one (DOUBLING: "equiped") or a one-syllable consonant-vowel-consonant word after a known
    prefix ("unshiped") when no silent-e reading passes ("defined", "rewriting"); else by its stems in a word list, a word of the -ize family by its stem ("tokenized": token),
    a hyphenated word by each of its parts, and a word with a known prefix (PREFIXES) by the word after it
    ("rewritten", "misconfigured")."""
    low = word.casefold().replace("’", "'")
    listed = lambda w: w in misspelled or any(s in misspelled for s in stems(w))   # "recomending": recomend (build 7.3)
    if listed(low) or any(low.startswith(p) and listed(low[len(p):].lstrip("-")) for p in PREFIXES):
        return False
    if low not in own:
        for suffix in ("ed", "ing"):
            if not low.endswith(suffix):
                continue
            base = low[: -len(suffix)]
            if base in DOUBLING or any(base.startswith(p) and base[len(p):] in DOUBLING for p in PREFIXES):
                return False                         # "equiped", and "resubmited" on a prefix (build 7.3): old spellings the rule refuses
            for prefix in PREFIXES:                  # "unshiped": a prefix doubles as its base does,
                rest = base[len(prefix):]            # unless a silent e reads it ("defined": define, "rewriting": write)
                if base.startswith(prefix) and syllables(rest) == 1 and cvc(rest) and (rest in words or rest in own) \
                        and not any(w + "e" in words or w + "e" in own for w in (base, rest)):
                    return False
    if any(s in own or s in words for s in stems(word)):
        return True
    if (m := IZE.search(low)) and (low[: m.start()] in words or low[: m.start()] in own):
        return True                                  # "dockerized", "tokenized": an -ize word on a word
    for prefix in PREFIXES:
        rest = low[len(prefix):].lstrip("-")
        if low.startswith(prefix) and len(rest) >= 3 and known(rest, words, own, misspelled):
            return True
    return "-" in word and all(known(part, words, own, misspelled) for part in word.split("-") if part)


def spelling_findings(items: list[dict], words: frozenset, own: frozenset, misspelled: frozenset = frozenset()) -> list[dict]:
    """Each printed word of a bullet, the summary, a skills row, a heading or an education line that neither the word
    list nor the bank's and the ledger's own words hold, read by its stems, a word hyphenated at a line's end read
    joined too. Reported with no points: stemming misses a typo that is another word's inflection (§2.6)."""
    out, seen = [], set()
    for item in items:
        if item["kind"] not in SPELLED:
            continue
        joined = re.sub(r"(?<=[A-Za-z])-\n\s*(?=[a-z])", "", item["body"])
        for token in WORD_TOKEN.findall(item["body"].replace("\n", " ")):
            if token.isupper() or known(token, words, own, misspelled):
                continue
            if any(known(t, words, own, misspelled) for t in WORD_TOKEN.findall(joined) if token in t and t != token):
                continue                             # "Kuber-" and "netes" across a line's end read as "Kubernetes"
            if token.casefold() not in seen:
                seen.add(token.casefold())
                out.append(finding("spelling", item, item["kind"], f"'{token}' is in no word list.",
                                   faults=[f"spelling:{token.casefold()}"]))   # one word, one error, where spelling counts (v2)
    return out


# ---------------------------------------------------------------- v2: a requirement's status, gaps and phrasing (build 7.3)

STATUSES = ("shown", "named", "elsewhere", "missing")   # v2's four answers for a requirement (§2.6, The review, v2)


def quote_places(quote: str | None, items: list[dict]) -> list[dict]:
    """Each place of a quote (split on ";") found whole in one printed item, with the best item holding it, by RANK:
    [{place, at, kind}]; a place no item holds is left out (§2.6)."""
    out = []
    for place in (quote or "").split(review_score.QUOTE_PLACES):
        if not review_score.words(place):
            continue
        holders = [(RANK[item["kind"]], i) for i, item in enumerate(items) if review_score.place_found(place, [item["text"]])]
        if holders:
            _, at = min(holders)
            out.append({"place": place.strip(), "at": at, "kind": items[at]["kind"]})
    return out


EVIDENCE = ("bullet", "heading", "education", "publication")   # places that carry evidence; the summary, skills and header only name


def requirement_status(model: str, quote: str | None, items: list[dict]) -> dict:
    """One v2 vote on a requirement as code corrects it (§2.6, The review, v2; build 7.4, Robin: "3 is strict"):

    shown       a verified place that carries evidence: a bullet, or an education, publications or role line (EVIDENCE),
                which proves a requirement as a bullet does, as v1 has read them since 7.2; an "elsewhere" answer reads
                as shown whenever one of its places is such a line or a bullet
    named       verified places only in the summary, the skills or the header
    missing     no verified place

    A shown or elsewhere answer whose verified places carry no evidence falls to named, and with nothing verified to
    missing; a named answer with nothing verified is missing; code never raises a named or missing answer. Returns
    {status, model, places, bullets, lines, verified}: `bullets` the item indexes of the bullets proving a shown item,
    `lines` those of the education, publications and role lines proving it."""
    places = quote_places(quote, items)
    wanted = [p for p in (quote or "").split(review_score.QUOTE_PLACES) if review_score.words(p)]
    verified = None if not wanted else int(len(places) == len(wanted))
    bullets = sorted({p["at"] for p in places if p["kind"] == "bullet"})
    lines = sorted({p["at"] for p in places if p["kind"] in EVIDENCE and p["kind"] != "bullet"})
    if model in ("shown", "elsewhere") and (bullets or lines):
        status = "shown"
    elif model in ("shown", "elsewhere", "named") and places:
        status = "named"
    else:
        status = "missing"
    shown = status == "shown"
    return {"status": status, "model": model, "places": places, "bullets": bullets if shown else [], "lines": lines if shown else [],
            "verified": verified}


GAP_MONTHS = 3                                       # a break between work roles reported from this long (§2.6, build 7.3)


def timeline_gaps(roles: list[dict], today: datetime.date) -> list[dict]:
    """Breaks of GAP_MONTHS or more between the page's work roles, and the time since its last work role ended:
    reported, never scored (§2.6, Robin's E). Each {after, before, months, said}."""
    spans = sorted(((r["span"]["start"], r["span"]["end"], r["title"]) for r in roles if r["work"] and r["span"]))
    out, reach, last = [], None, None
    for start, end, title in spans:
        if reach is not None and start - reach - 1 >= GAP_MONTHS:
            months = start - reach - 1
            out.append({"after": last, "before": title, "months": months,
                        "said": f"{plural(months, 'month')} between {last} and {title} (no points)."})
        if reach is None or end > reach:
            reach, last = end, title
    now = today.year * 12 + today.month - 1
    if reach is not None and now - reach >= GAP_MONTHS:
        out.append({"after": last, "before": None, "months": now - reach,
                    "said": f"{plural(now - reach, 'month')} since {last} ended (no points)."})
    return out


def generic_phrasing(items: list[dict]) -> list[dict]:
    """Generic, templated phrasing in the printed bullets and summary: §4's banned vocabulary and constructions, and
    the page-wide patterns (every bullet opening in the past tense, tricolons in over half): reported, never scored
    (§2.6, Robin's D). Each {quote, rule, said}."""
    from jobagent.verify import ai_tells
    out = []
    prose = [i for i in items if i["kind"] in ("bullet", "summary")]
    for item in prose:
        text = flat(item.get("body", item["text"]))
        for word in ai_tells.banned_words(text):
            out.append({"quote": start(text, 12), "rule": "banned word", "said": f"'{word}' is on the generic-phrasing list (no points)."})
        for name, pattern in ai_tells.CONSTRUCTIONS:
            if m := pattern.search(text):
                out.append({"quote": start(text, 12), "rule": name, "said": f"'{m[0]}': {name} (no points)."})
    bullets = [flat(i.get("body", i["text"])) for i in prose if i["kind"] == "bullet"]
    if bullets and 2 * sum(bool(ai_tells.TRICOLON.search(b)) for b in bullets) > len(bullets):
        out.append({"quote": "", "rule": "tricolons", "said": "A list of three in over half the bullets (no points)."})
    return out


# ---------------------------------------------------------------- the report

ERRORS = ("number", "duplicate_result", "duplicate_metric", "metric_values", "date_conflict", "duration")   # v1 counts these
# Shown, never points: spelling stays without points until a word list with inflections replaces stemming; coverage
# already counts an unproven requirement; a summary number another item doesn't state, and a bullet no bank bullet
# is near, which the tailor's ledger check already passed, are reported only (§2.6).
REPORTED = ("spelling", "requirement_unproven", "summary_unbacked", "number_unbacked")
ERRORS_V2 = (*ERRORS, "spelling")                    # v2 counts spelling among the errors, -4 each within the cap (§2.6, build 7.3)
START_WORDS = 8


def start(text: str, n: int = START_WORDS) -> str:
    words = flat(text).split()
    return " ".join(words[:n]) + ("..." if len(words) > n else "")


def finding(check: str, item: dict, kind: str, said: str, other: dict | None = None, faults: list[str] = ()) -> dict:
    """One finding: {check, kind, quote, said, faults, other}; `faults` names what it is about, so findings about one
    fault are one error (errors_of)."""
    return {"check": check, "kind": kind, "quote": start(item.get("body", item["text"]), 12), "said": said, "faults": list(faults),
            **({"other": start(other.get("body", other["text"]), 12)} if other else {})}


def errors_of(findings: list[dict], counted: tuple = ERRORS) -> list[dict]:
    """One error per fault (§2.6): the findings of ERRORS joined wherever they share a fault (one printed number, one
    pair of bullets, one pair of roles, one title line, one duration), each error {quote, problem, check, findings},
    its first finding's quote and sentence and how many findings it joins."""
    counted = [f for f in findings if f["check"] in counted]
    parent = list(range(len(counted)))

    def root(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    owner = {}
    for n, f in enumerate(counted):
        for fault in f["faults"] or [f"finding:{n}"]:
            if fault in owner:
                parent[root(n)] = root(owner[fault])
            else:
                owner[fault] = n
    groups = {}
    for n in range(len(counted)):
        groups.setdefault(root(n), []).append(counted[n])
    return [{"quote": g[0]["quote"], "problem": g[0]["said"], "check": g[0]["check"], "findings": len(g)}
            for g in (groups[k] for k in sorted(groups))]


def report(fields: dict, bullets: list[dict], *, latex: pathlib.Path, items: list[dict] = (), title: str | None = None,
           reply: dict | None = None, checks: dict | None = None, today: datetime.date | None = None,
           words: frozenset | None = None, strict: bool = True, also: tuple = ()) -> dict:
    """Every check on one page, with no call (§2.6): the review's fields (resume_text and skim_view), the page's
    bullets ({key, id, role, text}), the bank and ledger in `latex`, the posting's list `items` and `title`, and,
    when a review has read it, its joined `reply`. `checks` is resume-checks.yaml's dict, by default verify/pdf.py's
    file; `strict` False for a frozen bank (context_names); `also` the folders whose words count beside the bank's
    (today's, for a frozen bank). JSON-able: {title, posting_level, page_level, level_steps, years, context, findings,
    requirements, errors, counts, said}."""
    from jobagent.verify import pdf               # on use: pdf reads its file path from its own module, which tests point elsewhere
    today = today or datetime.date.today()
    folder = inputs(latex)
    ledger, bank = folder["ledger"], folder["bank"]
    printed = items_of(fields, bullets)
    roles = roles_on(printed, today)
    research = values_research(title, list(items))
    posting = posting_level(title, list(items))
    page = page_level(roles, bool(research))
    checks = checks if checks is not None else pdf.load_checks()
    entries = checked_names(checks, latex, strict)
    findings = (number_findings(printed, bank, ledger, folder["facts"], listed_synonyms(checks), number_qualifiers(checks)) + result_findings(printed, bank, ledger) + metric_findings(printed, ledger)
                + date_findings(printed, roles) + summary_findings(printed, ledger))
    placed = []
    if reply is not None:
        placed, unproven = requirement_findings(reply, printed)
        findings += unproven
    own = folder["words"].union(*(inputs(a)["words"] for a in also))
    findings += spelling_findings(printed, words if words is not None else dictionary(), own, misspellings(checks))
    asked = (f"{posting['years']}{'' if posting['years_to'] in (None, posting['years']) else ' to ' + str(posting['years_to'])}+ years"
             if posting["years"] is not None else "no years")
    out = {"title": title_check(title, roles), "posting_level": posting, "page_level": {**page, "research_word": research},
           "level_steps": level_steps(posting["range"], page["level"]),
           "years": {"posting": posting["years"], "posting_to": posting["years_to"], "page": page["years"],
                     "page_months": page["months"], "short_months": years_short(posting, page),
                     "said": f"The posting asks for {asked}; the page shows {page['years']} years of work (no points)."},
           "context": context_findings(entries, printed), "findings": findings, "requirements": placed,
           "level_flag": "posting_below" if (level_steps(posting["range"], page["level"]) or 0) < 0 else None,
           "generic": generic_phrasing(printed), "gaps": timeline_gaps(roles, today),
           "errors": errors_of(findings), "counts": {c: sum(f["check"] == c for f in findings) for c in (*ERRORS, *REPORTED)}}
    out["said"] = summary_line(out)
    return out


def misspellings(checks: dict | None) -> frozenset:
    """resume-checks.yaml's `misspellings`: common misspellings flagged whatever a word list holds (§2.6)."""
    return frozenset(str(w).casefold() for w in (checks or {}).get("misspellings") or [])


def ready(latex: pathlib.Path, checks: dict | None = None, strict: bool = True) -> None:
    """Raise now what report would raise after a paid call: a missing or unsound context_names, a missing word
    list, a missing ledger or bank (§2.6). Every entry point that reviews calls it before its first call."""
    from jobagent.verify import pdf
    checked_names(checks if checks is not None else pdf.load_checks(), latex, strict)
    dictionary()


def review_inputs_claims(latex: pathlib.Path) -> dict:
    from jobagent.verify import review_inputs
    return review_inputs.read_claims(latex)


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def summary_line(out: dict, counted: tuple = ERRORS) -> str:
    """The report in one sentence, as the Scorecard's Checks line reads it (§6): its errors, its spelling flags, its
    scored requirements without verified proof when a review read it, and its context names given scale. `counted`
    ERRORS_V2 for a v2 review, where spelling flags are errors and the errors are counted with them (build 7.3)."""
    if "spelling" in counted:
        parts = [plural(len(errors_of(out["findings"], counted)), "error"), plural(out["counts"]["spelling"], "spelling flag")]
    else:
        parts = [plural(len(out["errors"]), "error"), f"{plural(out['counts']['spelling'], 'spelling flag')} (no points)"]
    if out["requirements"]:
        parts.append(f"{plural(out['counts']['requirement_unproven'], 'scored requirement')} without verified proof")
    if out["context"]:
        parts.append(f"{sum(c['scaled'] for c in out['context'])} of {plural(len(out['context']), 'name')} given scale")
    return "Checks in code: " + ", ".join(parts) + "."


# ---------------------------------------------------------------- v1's reply, corrected

def corrected(reply: dict, checked: dict, page_text: str) -> tuple[dict, list[dict]]:
    """v1's joined reply as code corrects it, and each correction {field, item, model, code} (§2.6):

    requirements   a quote not verified on the page counts as missing; a verified one is never missing, its place
                   the printed block's (a bullet, a heading, an education or publications line as a bullet; the
                   summary, the header or any other line as the summary; the skills as the skills)
    ownership, traits, unknown_names, credibility
                   a quote not found on the page counts as missing: dropped, or its evidence or context emptied
    skim           title_match and title_read from the title check, when the posting has a title
    level          posting, posting_range and page_reads_as from the level checks, the model's quotes for its own
                   read dropped; a posting naming no level is None, which costs nothing
    errors         code's, one per fault, never the model's; spelling carries no points

    `page_text` is the page as printed, the review's resume_text. Pure: `reply` is not changed."""
    out, changes = {**reply}, []
    placed = {r["id"]: r for r in checked.get("requirements", [])}
    blocks = review_score.printed_blocks(page_text)       # the page as printed: 7.1's blocks, 7.1's check
    blocks_ok = lambda quote: review_score.quote_verified(quote, blocks) == 1
    reqs = []
    for n, q in enumerate(reply.get("requirements", []), 1):
        row = placed.get(q.get("id") or f"R{n}")
        where = (AS_WHERE[row["place"]] if row["verified"] == 1 else "missing") if row else q.get("where")
        if where != q.get("where"):
            changes.append({"field": "requirements", "item": q.get("id") or f"R{n}", "model": q.get("where"), "code": where})
        reqs.append({**q, "where": where})
    out["requirements"] = reqs
    own = reply.get("ownership", {})
    kept = [e for e in own.get("evidence", []) if blocks_ok(e)]
    changes += [{"field": "ownership", "item": e, "model": "evidence", "code": "not on the page"} for e in own.get("evidence", []) if e not in kept]
    out["ownership"] = {**own, "evidence": kept}
    out["traits"] = []
    for t in reply.get("traits", []):
        if t.get("evidence") and not blocks_ok(t["evidence"]):
            changes.append({"field": "traits", "item": t.get("trait"), "model": t["evidence"], "code": "not on the page"})
            t = {**t, "evidence": ""}
        out["traits"].append(t)
    out["unknown_names"] = []
    for u in reply.get("unknown_names", []):
        if u.get("context") and not blocks_ok(u["context"]):
            changes.append({"field": "unknown_names", "item": u.get("name"), "model": u["context"], "code": "not on the page"})
            u = {**u, "context": ""}
        out["unknown_names"].append(u)
    doubts = [d for d in reply.get("credibility", []) if blocks_ok(d.get("quote"))]
    changes += [{"field": "credibility", "item": d.get("quote"), "model": d.get("concern"), "code": "not on the page"}
                for d in reply.get("credibility", []) if d not in doubts]
    out["credibility"] = doubts
    title = checked["title"]
    if title["match"] is not None:
        skim = reply.get("skim", {})
        if skim.get("title_match") != title["match"]:
            changes.append({"field": "skim.title_match", "item": "title", "model": skim.get("title_match"), "code": title["match"]})
        out["skim"] = {**skim, "title_match": title["match"], "title_read": title["page_title"] or skim.get("title_read", ""),
                       "title_evidence": title["page_title"] or ""}
    level = reply.get("level", {})
    code_level = {"posting": checked["posting_level"]["level"], "posting_range": checked["posting_level"]["range"],
                  "page_reads_as": checked["page_level"]["level"], "raises": [], "lowers": [],
                  "basis": [b for b in (checked["posting_level"]["basis"], checked["page_level"]["basis"]) if b]}
    for key in ("posting", "page_reads_as"):
        if level.get(key) != code_level[key]:
            changes.append({"field": f"level.{key}", "item": "level", "model": level.get(key), "code": code_level[key]})
    out["level"] = code_level
    model_errors = reply.get("errors", [])
    if model_errors or checked["errors"]:
        changes.append({"field": "errors", "item": "errors", "model": len(model_errors), "code": len(checked["errors"])})
    out["errors"] = [{"quote": e["quote"], "problem": e["problem"]} for e in checked["errors"]]
    return out, changes
