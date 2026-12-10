"""
triage_posting: gate 1 (the user's hard stops, then a location clearly outside
the US, then a title naming a short-term or contract role, then a title naming
an off-target role, then a title naming no engineering or research work, then a
title naming work outside the field), gate 2 (one structured model call), the
score, the verdict and the flags; and check_evidence, the evidence check, a
second call that reads the rows against the cited facts. Implements the design
document, §2.4.

Gate 1 is a string match and makes no call. Its word lists are one person's
targets, so none of them is in this file: they are read from targets.yaml in
the candidate's folder, and the example folder holds an invented set. Gate 2
asks the model to extract, never to score: it lists every qualification item
in the posting with its weight and its parts, each part with its status and
evidence. Python checks that each item is in the posting, each part in its
item and each evidence id a fact the block printed, combines each row's counted
parts into its credit, and computes the score from the rows with WEIGHTS, and
the verdict from the score and the rows (decide); the model's own verdict is
kept in triage_fields and decides only to skip: its skip vetoes. Flags never
move either. Storage is unconditional: the posting already exists, and triage
only updates it.

The evidence check never sees triage's why, verdict, score or rationale. Each
part it rules counts at the lower of the two readings, and its row is combined
again, so it can lower a score and never raise one. It recomputes the verdict,
which can only fall: on a posting still triaged it writes the verdict and its
state; a queued or tailored posting keeps both and is flagged
check_lowered_verdict.

THE REAL MODULE, CUT. The rules, the reply models, the scoring, the verdict,
the flags, the candidate block and the evidence check are the working system's
code. Cut along these seams, each shipping with its own stage: the decision
model's read before gate 2, the per-company cap and pick that follow a triage,
the chain into tailoring, the requirement list a triage hands the tailor, the
reads of a search platform's job page on an override, and the calibration
helpers. Two fields of the reply and their flags are left out with them.
"""

import copy
import hashlib
import math
import re
import sqlite3
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from jobagent import ats, db, jobs, llm
from jobagent.jobs import NeedsInput
from jobagent.verify import ledger

CANDIDATE = "candidate.md"                           # in db.config_dir(): the block's own text (§2.4)
CLAIMS = "claims.yaml"                               # the claims ledger, the block's projects and facts
TARGETS = "targets.yaml"                             # gate 1's word lists: one person's targets, never code
FROZEN_BLOCK = None    # tests set a frozen whole block, read as written (§3)

# How a phrase of several words is matched (§2.4): between words, any run of whitespace counts, or none, or a
# hyphen (ASCII, U+2010, U+2011 or the en dash U+2013) joining them with no space; a spaced dash is punctuation.
_SEP = r"(?:\s*|[-\u2010\u2011\u2013])"
_HYPHEN = "[-\u2010\u2011\u2013]"

# Gate 1's location rule (§2.4): a location is outside the US when it names a
# country or region below and nothing US. Names are whole words in any case;
# abbreviations and codes are whole words in capitals; a two-letter code counts
# only after a comma, a country's only when it is not also a state's. Anything
# else goes to gate 2. The tables are geography and stay here; whether the rule
# runs at all is the targets file's `skip_outside_us`.
US_STATES = (
    "Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado", "Connecticut", "Delaware", "Florida",
    "Georgia", "Hawaii", "Idaho", "Illinois", "Indiana", "Iowa", "Kansas", "Kentucky", "Louisiana", "Maine",
    "Maryland", "Massachusetts", "Michigan", "Minnesota", "Mississippi", "Missouri", "Montana", "Nebraska",
    "Nevada", "New Hampshire", "New Jersey", "New Mexico", "New York", "North Carolina", "North Dakota", "Ohio",
    "Oklahoma", "Oregon", "Pennsylvania", "Rhode Island", "South Carolina", "South Dakota", "Tennessee", "Texas",
    "Utah", "Vermont", "Virginia", "Washington", "West Virginia", "Wisconsin", "Wyoming")
US_NAMES = ("United States",) + US_STATES
US_ABBREVIATIONS = ("US", "USA", "USCA", "D.C.")
US_CODES = ("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND "
            "OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC").split()
COUNTRIES = {                                        # name: its two-letter code
    "Argentina": "AR", "Australia": "AU", "Austria": "AT", "Belgium": "BE", "Brazil": "BR", "Canada": "CA",
    "Chile": "CL", "China": "CN", "Colombia": "CO", "Costa Rica": "CR", "Czech Republic": "CZ", "Denmark": "DK",
    "Egypt": "EG", "Estonia": "EE", "Finland": "FI", "France": "FR", "Germany": "DE", "Greece": "GR",
    "Hong Kong": "HK", "India": "IN", "Indonesia": "ID", "Ireland": "IE", "Israel": "IL", "Italy": "IT",
    "Japan": "JP", "Kenya": "KE", "Malaysia": "MY", "Mexico": "MX", "Netherlands": "NL", "New Zealand": "NZ",
    "Nigeria": "NG", "Norway": "NO", "Pakistan": "PK", "Philippines": "PH", "Poland": "PL", "Portugal": "PT",
    "Romania": "RO", "Saudi Arabia": "SA", "Serbia": "RS", "Singapore": "SG", "South Africa": "ZA",
    "South Korea": "KR", "Spain": "ES", "Sweden": "SE", "Switzerland": "CH", "Taiwan": "TW", "Thailand": "TH",
    "Turkey": "TR", "Ukraine": "UA", "United Arab Emirates": "AE", "United Kingdom": "GB", "Vietnam": "VN"}
NON_US_NAMES = tuple(COUNTRIES) + ("Korea", "England", "Scotland", "Wales", "Europe", "Latin America", "Asia",
                                   "Middle East", "Africa")
NON_US_ABBREVIATIONS = ("UK", "UAE", "CAN", "EMEA", "APAC", "LATAM")
NON_US_CODES = tuple(c for c in COUNTRIES.values() if c not in US_CODES)


def _whole(terms, flags=0):
    alternatives = "|".join(re.escape(t).replace(r"\ ", r"\s+") for t in sorted(terms, key=len, reverse=True))
    return re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)", flags)


def _after_comma(codes):
    return re.compile(rf",\s*(?:{'|'.join(codes)})(?!\w)")


US_PLACE = (_whole(US_NAMES, re.I), _whole(US_ABBREVIATIONS), _after_comma(US_CODES))
NON_US_PLACE = (_whole(NON_US_NAMES, re.I), _whole(NON_US_ABBREVIATIONS), _after_comma(NON_US_CODES))

SMART = re.compile(rf"(?<!\w)smart(?:\s+|{_HYPHEN})$", re.I)   # "smart contract" is a blockchain job, not a term
# The role ends at its first separator: a comma, ( [ | :, " @ ", a dash with whitespace on at least one side, or a
# dash right after "engineer" or "developer" in any case.
_DASH = "[-\u2010\u2011\u2013\u2014]"
ROLE_END = re.compile(rf"[,(\[|:]| @ |\s{_DASH}|{_DASH}\s|(?<=(?i:engineer)){_DASH}|(?<=(?i:developer)){_DASH}")


def _terms(terms, case_sensitive=()) -> re.Pattern | None:
    """Whole words, a final s allowed, a space matching any run of whitespace and the four joining hyphens; the
    `case_sensitive` terms as written, every other in any case (§2.4). None for no terms."""
    if not terms:
        return None

    def one(t):
        body = r"[\s\-\u2010\u2011\u2013]+".join(map(re.escape, t.split()))
        return f"{body}s?" if t in case_sensitive else f"(?i:{body}s?)"
    return re.compile(r"(?<!\w)(?:" + "|".join(one(t) for t in sorted(terms, key=len, reverse=True)) + r")(?!\w)")


def _phrase(phrase: str) -> re.Pattern:
    """A hard stop's phrase as whole words in any case, its words joined as _SEP says, the last with an optional s."""
    return re.compile(r"(?<!\w)(?i:" + _SEP.join(map(re.escape, phrase.split())) + r"s?)(?!\w)")


def _titled(words) -> re.Pattern | None:
    """Title words as whole words in any case, a space matching any whitespace and a hyphen any joining hyphen."""
    if not words:
        return None
    return re.compile(r"(?<!\w)(?:" + "|".join(re.escape(w).replace(r"\-", _HYPHEN).replace(r"\ ", r"\s+")
                                             for w in sorted(words, key=len, reverse=True)) + r")(?!\w)", re.I)


@dataclass(frozen=True)
class Targets:
    """Gate 1's lists as the targets file gives them, compiled once (§2.4). hard_stops: phrases the user has marked
    as disqualifying, in the file's order. short_term, off_target and engineering: title words. off_target_except:
    phrases set aside before the off-target rule reads the title, so a level word inside one is no level.
    off_field: the field table, each family with its label, the terms that count anywhere in the title, those that
    count only in its role, the terms that keep it, and the companies it never skips at. never_claimed: what the
    candidate never claims, whatever a reply says."""
    hard_stops: tuple
    skip_outside_us: bool
    short_term: re.Pattern | None
    months: re.Pattern
    off_target: re.Pattern | None
    off_target_except: re.Pattern | None
    engineering: re.Pattern | None
    off_field: dict
    off_field_terms: dict
    never_claimed: re.Pattern | None


_TARGETS: dict[str, Targets] = {}                    # the file's text -> its lists; an edit is a new key


def compile_targets(data: dict) -> Targets:
    """A targets file's mapping as Targets. A missing list is an empty one: that rule then matches nothing. An
    off_field family needs a label; a key it doesn't know raises, so a misspelt list is never read as no list."""
    known = {"hard_stops", "skip_outside_us", "short_term", "off_target", "off_target_except", "engineering",
             "off_field", "case_sensitive", "never_claimed"}
    if unknown := set(data) - known:
        raise ValueError(f"{TARGETS}: unknown keys {sorted(unknown)}; it reads {sorted(known)} (§2.4)")
    if type(data.get("skip_outside_us", False)) is not bool:
        raise ValueError(f"{TARGETS}: skip_outside_us must be true or false (§2.4)")
    case_sensitive = tuple(data.get("case_sensitive") or ())
    families, terms = {}, {}
    for family, spec in (data.get("off_field") or {}).items():
        if not isinstance(spec, dict) or not spec.get("label"):
            raise ValueError(f"{TARGETS}: off_field.{family} needs a label (§2.4)")
        if extra := set(spec) - {"label", "anywhere", "role", "unless", "companies"}:
            raise ValueError(f"{TARGETS}: off_field.{family} has unknown keys {sorted(extra)} (§2.4)")
        families[family] = {"label": spec["label"], **{k: tuple(spec.get(k) or ())
                                                      for k in ("anywhere", "role", "unless", "companies")}}
        terms[family] = {k: _terms(families[family][k], case_sensitive) for k in ("anywhere", "role", "unless")}
    short = tuple(data.get("short_term") or ())
    never = tuple(data.get("never_claimed") or ())
    excepted = tuple(data.get("off_target_except") or ())
    return Targets(
        hard_stops=tuple((p, _phrase(p)) for p in data.get("hard_stops") or ()),
        skip_outside_us=data.get("skip_outside_us", False),
        short_term=_titled(short),
        months=re.compile(rf"(?<!\w)\d+(?:{_HYPHEN}|\s*)months?(?!\w)", re.I),
        off_target=_titled(tuple(data.get("off_target") or ())),
        off_target_except=_titled(excepted),
        engineering=(re.compile(r"(?<!\w)(?:" + "|".join(re.escape(w) for w in sorted(data["engineering"], key=len, reverse=True))
                                + r")s?(?!\w)", re.I) if data.get("engineering") else None),
        off_field=families, off_field_terms=terms,
        never_claimed=(re.compile(r"(?<!\w)(?:" + "|".join(r"[\s-]+".join(map(re.escape, t.split())) for t in never)
                                  + r")(?!\w)", re.I) if never else None))


def targets() -> Targets:
    """The targets file of the candidate's folder, read on every call; the compiled lists are reused while its text
    is unchanged. A missing file raises: gate 1 never runs on a guess of what the user wants."""
    path = db.config_dir() / TARGETS
    if not path.is_file():
        raise FileNotFoundError(f"{path} not found: gate 1 reads its lists from it (§2.4)")
    text = path.read_text(encoding="utf-8")
    if text not in _TARGETS:
        _TARGETS.clear()
        _TARGETS[text] = compile_targets(llm.load_yaml(text) or {})
    return _TARGETS[text]


# The §2.4 score block.
WEIGHTS = {
    "credit": {"met": 1, "partial": 0.5, "missing": 0},            # per counted part
    "check": {"supported": 1, "partial": 0.5, "unsupported": 0},   # a ruled part counts at the lower reading
    "combine": {"and": "mean", "or": "highest"},   # a row's credit from its counted parts', by its join
    "status": {"met_from": 0.75, "missing_to": 0.25},   # a row's shown status from its credit
    "unscored_kinds": ("soft", "eligibility"),      # a part of these kinds is never counted; a row's kind is a label
    "section": {"required": 1, "preferred": 0.5},   # s: how much a row of each section counts
    "seniority_read": {"at target": 0, "below target": 0, "above target": -15},
    "clamp": (0, 100),
    "verdict": {"skip_below": 55, "key_weight": 4},   # the verdict line: Python's verdict
    "mismatch": {"consider_from": 85, "skip_from": 60},
}

YEARS = re.compile(r"(\d+)\s*\+\s*(?:years?|yrs?)\b", re.I)    # "N+ years" (§2.4)
STATE = {"apply": "triaged", "consider": "triaged", "skip": "rejected"}
OVERRIDE = "gate 1 overridden: "                    # leads the rationale of a skip_gate_1 job (§2.4)

# Any triage clears the evidence check's columns: a re-triaged posting keeps no old check (§2.4).
EVIDENCE_CLEARED = {"evidence_fields": {}, "evidence_scoring": {}, "evidence_model": None,
                    "evidence_prompt_hash": None, "evidence_at": None}
# What a block writes over every gate-2 column, so a re-triaged posting keeps no old judgment (§2.4).
CLEARED = {"triage_score": None, "triage_model": None, "triage_prompt_hash": None,
           "triage_flags": [], "triage_fields": {}, "triage_scoring": {}, "triage_block_hash": None,
           **EVIDENCE_CLEARED}
CHECKED_VERDICTS = db.CHECKED_VERDICTS               # the model verdicts the evidence check reads (§2.4)
CHECK_INCOMPLETE = "check_incomplete"               # an asked row the check gave no ruling (§2.4)
CHECK_LOWERED_FLAG = db.CHECK_LOWERED_FLAG          # the check lowered the verdict of a queued posting (§2.4)
CHECK_FLAGS = (CHECK_INCOMPLETE, db.MISMATCH_FLAG, CHECK_LOWERED_FLAG)   # the flags the check's rulings can change (§2.4)
RANK = {"skip": 0, "consider": 1, "apply": 2}       # the check only lowers: a verdict never rises

AUDIENCES = ("page", "interview", "hold", "answer")   # a project's audience; a fact's, when it has one (§1); answer:
                                                     # answers and letters only, never this block
FROM_CANDIDATE = "candidate.md"                     # the one evidence that is not a fact id (§2.4)
ELIGIBILITY_FLAG = db.ELIGIBILITY_FLAG               # a required eligibility part not met (§2.4)
NEEDS_A_FACT = ("technical", "domain")              # kinds candidate.md alone can never evidence (§2.4)
PROJECTS_HEADER = ledger.PROJECTS_HEADER          # opens the section candidate_block generates; candidate.md may not hold it
FACT_LINE = re.compile(r"^  - (\S+) \((\w+)\): (.*)$", re.M)   # a fact as candidate_block prints it
PROJECT_LINE = re.compile(r"^- (\S+): (.*)$", re.M)                # a project as candidate_block prints it
TECH = " Tech: "                                                   # opens a project line's Tech list
OFF_PAGE = " (not on the résumé)"                        # ends an interview project's line

# Python's checks (§2.4): what normalizing a quote and the posting folds away.
DASHES = re.compile("[\u2010-\u2015\u2212]")
NBSP = re.compile("[\u00a0\u2007\u202f]")
QUOTE_MARKS = re.compile("[\'\"\u2018\u2019\u201c\u201d\u00ab\u00bb`]")


Kind = Literal["technical", "experience", "domain", "education", "soft", "eligibility"]


class Part(BaseModel):
    """One thing a qualification item asks for (§2.4), quoted from the
    item, validated as strictly as the reply. The leniencies, since a reply
    failing on them costs a paid retry: no evidence key reads as an empty
    list, and no optional key as false."""
    model_config = ConfigDict(extra="allow", strict=True)

    text: str
    kind: Kind
    optional: bool = False
    status: Literal["met", "partial", "missing"]
    evidence: list[str] = Field(default_factory=list)
    why: str


class Requirement(BaseModel):
    """One qualification item of the posting as triage.md asks for it, quoted
    whole: weight is a JSON integer from 1 to 5, and there is at least one
    part. A row with no join key reads as "and" (§2.4)."""
    model_config = ConfigDict(extra="allow", strict=True)

    text: str
    section: Literal["required", "preferred"]
    kind: Kind
    weight: int = Field(ge=1, le=5)
    join: Literal["and", "or"] = "and"
    parts: list[Part] = Field(min_length=1)


class TriageReply(BaseModel):
    """triage.md's reply, validated strictly: title_misleading is a JSON boolean,
    never "true" or 1. Every field it names must validate; a key beyond them is
    kept, and lands in triage_fields with the rest (§2.4). There is no score among them."""
    model_config = ConfigDict(extra="allow", strict=True)

    actually_about: str
    discipline: Literal["same", "adjacent", "different", "not_a_role"]
    title_misleading: bool
    seniority_read: Literal["below target", "at target", "above target"]
    location_fit: Literal["us", "non_us", "unclear"]   # orders the queue, never the score (§2.4)
    requirements: list[Requirement]
    flags: list[str]
    verdict: Literal["apply", "consider", "skip"]
    rationale: str


class Ruling(BaseModel):
    """The check's reading of one asked part, by its row n and its place in
    the row (§2.4). Any ints: one naming no row or no part is ignored and
    recorded as no_such_row or no_such_part, never a failed reply."""
    model_config = ConfigDict(extra="allow", strict=True)
    n: int
    part: int
    ruling: Literal["supported", "partial", "unsupported"]
    why: str


class MissingMet(BaseModel):
    """A part triage had missing that the check says the facts show: shown, never scored (§2.4).
    A missing evidence key reads as an empty list, as a part's does.
    Any ints: one naming no missing part is not_missing."""
    model_config = ConfigDict(extra="allow", strict=True)
    n: int
    part: int
    evidence: list[str] = Field(default_factory=list)
    why: str


class LeftOut(BaseModel):
    """A qualification in the posting that no row covers: shown, never scored (§2.4)."""
    model_config = ConfigDict(extra="allow", strict=True)
    text: str
    section: Literal["required", "preferred"]
    kind: Kind
    why: str


class CheckReply(BaseModel):
    """evidence_check.md's reply, validated strictly; a key beyond these is kept (§2.4)."""
    model_config = ConfigDict(extra="allow", strict=True)
    rulings: list[Ruling]
    missing_met: list[MissingMet]
    left_out: list[LeftOut]


def hard_stops(title: str, jd: str, t: Targets | None = None) -> dict[str, str]:
    """Each hard stop that matches, in the targets file's order, with the first text it
    matched, read from the title first and then the JD, the invisible characters
    removed (§2.4)."""
    found = {}
    for phrase, pattern in (t or targets()).hard_stops:
        for text in (ats.visible(title), ats.visible(jd)):
            if m := pattern.search(text):
                found[phrase] = m[0]
                break
    return found


def outside_us(location: str) -> bool:
    """Gate 1's location rule (§2.4): the location names a non-US country or
    region and nothing US. A missing location is an empty string, never outside."""
    text = ats.visible(location)
    return (any(p.search(text) for p in NON_US_PLACE)
            and not any(p.search(text) for p in US_PLACE))


def short_term(title: str, t: Targets | None = None) -> str | None:
    """Gate 1's title rule (§2.4): the first short-term word or month duration
    the title names, as written, invisible characters removed; None when it
    names none. The word "contract" right after "smart" never counts; "contractor"
    and "contract-to-hire" there still do."""
    t = t or targets()
    text = ats.visible(title)
    found = [m for pattern in (t.short_term, t.months) if pattern is not None for m in pattern.finditer(text)]
    for m in sorted(found, key=lambda m: m.start()):
        if not (m[0].lower() == "contract" and SMART.search(text[:m.start()])):
            return m[0]
    return None


def off_target(title: str, t: Targets | None = None) -> str | None:
    """Gate 1's off-target title rule (§2.4): the first off-target term the
    title names, as written, invisible characters removed; None when it names none. A phrase of
    off_target_except is set aside first, so a level word inside it is no level."""
    t = t or targets()
    text = ats.visible(title)
    if t.off_target is None:
        return None
    if t.off_target_except is not None:
        text = t.off_target_except.sub(" ", text)
    m = t.off_target.search(text)
    return m[0] if m else None


def not_engineering(title: str, t: Targets | None = None) -> bool:
    """Gate 1's no-engineering title rule (§2.4): the title, invisible
    characters removed, names none of the engineering words. With no such list the rule never matches."""
    t = t or targets()
    return t.engineering is not None and t.engineering.search(ats.visible(title)) is None


def role_of(title: str) -> str:
    """The title's role (§2.4, the field rule): the title, invisible characters removed, up to its first separator
    (ROLE_END), stripped; a title with none is all role."""
    text = ats.visible(title)
    m = ROLE_END.search(text)
    return (text[:m.start()] if m else text).strip()


def off_field(title: str, company: str, t: Targets | None = None) -> dict | None:
    """Gate 1's field rule (§2.4): the first family of the field table, in order, whose anywhere terms the
    title names or whose role terms its role names, unless one of its unless terms is anywhere in the title or the
    company, trimmed and in any case, is one of its companies. {family, label, match}, the match as written and the
    first in the title; None when no family matches."""
    t = t or targets()
    text, role = ats.visible(title), role_of(title)
    name = (company or "").strip().casefold()
    for family, spec in t.off_field.items():
        terms = t.off_field_terms[family]
        found = [m for pattern, where in ((terms["anywhere"], text), (terms["role"], role))
                 if pattern is not None and (m := pattern.search(where))]
        if not found:
            continue
        if terms["unless"] is not None and terms["unless"].search(text):
            continue
        if name in {c.casefold() for c in spec["companies"]}:
            continue
        return {"family": family, "label": spec["label"], "match": min(found, key=lambda m: m.start())[0]}
    return None


def hard_stop_decision(title: str, jd: str, t: Targets | None = None) -> dict | None:
    """Gate 1's first rule on its own: {verdict, rationale, result}, or None."""
    if matched := hard_stops(title, jd, t):
        quoted_ = "; ".join(f'{phrase} ("{text}")' for phrase, text in matched.items())
        return {"verdict": "blocked", "rationale": db.GATE_1_RATIONALES["hard_stop"] + quoted_,
                "result": {"hard_stops": list(matched)}}
    return None


def company_name(conn, posting: dict) -> str:
    """The posting's company name, which gate 1's field rule reads; "" for a posting with no company (§2.4)."""
    return "" if posting["company_id"] is None else db.get(conn, "company", posting["company_id"])["name"]


def gate_1_fields(decided: dict) -> dict:
    """What a gate 1 decision writes on a posting (§2.4): the gate-2 columns cleared, the verdict, rejected,
    triage_at now and the rationale."""
    return {**CLEARED, "triage_verdict": decided["verdict"],
            "state": "rejected", "triage_at": db.STAMP, "triage_rationale": decided["rationale"]}


def gate_1(title: str, jd: str, location: str, company: str, t: Targets | None = None) -> dict | None:
    """Gate 1's decision (§2.4): the hard stops, then the location rule, then the short-term
    title rule, then the off-target title rule, then the no-engineering title rule,
    then the field rule, which reads the posting's company name ("" for none).
    {verdict, rationale, result}, result the job result's own keys; None when
    no rule decides and the posting goes to gate 2."""
    t = t or targets()
    if decided := hard_stop_decision(title, jd, t):
        return decided
    if t.skip_outside_us and outside_us(location):
        return {"verdict": "skip", "rationale": db.GATE_1_RATIONALES["outside_us"] + location,
                "result": {"outside_us": location}}
    if (match := short_term(title, t)) is not None:
        return {"verdict": "skip", "rationale": db.GATE_1_RATIONALES["short_term"] + match,
                "result": {"short_term": match}}
    if (match := off_target(title, t)) is not None:
        return {"verdict": "skip", "rationale": db.GATE_1_RATIONALES["off_target"] + match,
                "result": {"off_target": match}}
    if not_engineering(title, t):
        return {"verdict": "skip", "rationale": db.GATE_1_RATIONALES["not_engineering"],
                "result": {"not_engineering": True}}
    if (field := off_field(title, company, t)) is not None:
        return {"verdict": "skip", "rationale": f"{db.GATE_1_RATIONALES['off_field']}{field['label']}: {field['match']}",
                "result": {"off_field": {"family": field["family"], "match": field["match"]}}}
    return None


def normalized(text: str) -> str:
    """Text as Python's quote check compares it (§2.4): the invisible characters
    removed, Unicode dashes read as a hyphen and non-breaking spaces as a space,
    quote marks removed, whitespace collapsed, case folded."""
    text = QUOTE_MARKS.sub("", NBSP.sub(" ", DASHES.sub("-", ats.visible(text))))
    return " ".join(text.split()).casefold()


def within(quote: str, text: str) -> bool:
    """Is the quote in the text, both normalized (§2.4)?"""
    quote = normalized(quote)
    return bool(quote) and quote in normalized(text)


def quoted(quote: str, *, title: str, jd: str) -> bool:
    """Is the quote in the title or the JD, both normalized as the quote is (§2.4)?"""
    return within(quote, title) or within(quote, jd)


def kept_evidence(evidence: list[str], facts: dict[str, str], projects: dict[str, str] | None = None) -> dict:
    """Python's evidence check (§2.4): an id the block never printed is
    dropped. Each kept fact keeps its text and, where known, its project's id."""
    kept = [e for e in evidence if e == FROM_CANDIDATE or e in facts]
    projects = projects or {}
    return {"evidence": kept, "dropped": [e for e in evidence if e not in kept],
            "facts": {e: facts[e] for e in kept if e in facts},
            "projects": {e: projects[e] for e in kept if e in facts and e in projects}}


def parts_of(row: dict) -> tuple[str, list[dict]]:
    """(join, parts) of a reply row, a missing optional read as false and a missing join as "and" (§2.4)."""
    return row.get("join", "and"), [{"optional": False, "evidence": [], **p} for p in row["parts"]]


def combine(join: str, credits: list[float]) -> float:
    """A row's credit from its parts' (the score block's row line): the mean for and, the highest for or."""
    return sum(credits) / len(credits) if WEIGHTS["combine"][join] == "mean" else max(credits)


def status_of(credit: float) -> str:
    """A row's shown status from its credit (the score block's status line)."""
    s = WEIGHTS["status"]
    return "met" if credit >= s["met_from"] else "missing" if credit <= s["missing_to"] else "partial"


def never_claimed(text: str, t: Targets | None = None) -> bool:
    """Does a part name something on the targets file's never_claimed list? Whole words in any
    case, a hyphen read as a space (§2.4)."""
    pattern = (t or targets()).never_claimed
    return pattern is not None and pattern.search(text or "") is not None


def _row(n: int, row: dict, *, title: str, jd: str, facts: dict[str, str], projects: dict[str, str] | None,
         t: Targets) -> dict:
    """One row's scoring before any check (§2.4): the item's quote in the
    posting, each part's quote in the item and its evidence, which parts count,
    each part's credit, and the row's credit and shown status."""
    w = WEIGHTS
    join, parts = parts_of(row)
    found = quoted(row["text"], title=title, jd=jd)
    scored_parts = []
    for p, part in enumerate(parts, 1):
        check = kept_evidence(part["evidence"], facts, projects)
        in_row = within(part["text"], row["text"])
        counted = part["kind"] not in w["unscored_kinds"] and not part["optional"]   # whatever the row's kind
        unverified = not found or not in_row
        shown = check["evidence"] if part["kind"] not in NEEDS_A_FACT else check["facts"]   # fact ids only
        no_evidence = counted and part["status"] != "missing" and not shown
        never = counted and never_claimed(part["text"], t)   # missing whatever the reply says, applied last (_never, §2.4)
        credit = w["credit"][part["status"]]
        if counted and (unverified or no_evidence):
            credit = 0
        scored_parts.append({"p": p, "quote_found": in_row, "status": part["status"], **check, "counted": counted,
                             "credit": credit, "unverified": unverified, "no_evidence": no_evidence, "never_claimed": never})
    out = {"n": n, "quote_found": found, "scored": any(x["counted"] for x in scored_parts),
           "unverified": not found, "parts": scored_parts}
    _recombine(out, join)
    return out


def _recombine(r: dict, join: str) -> None:
    """A row's credit from its counted parts', or for display from all its parts' when none counts, and its status."""
    counted = [x["credit"] for x in r["parts"] if x["counted"]]
    r["credit"] = combine(join, counted or [x["credit"] for x in r["parts"]])
    r["status"] = status_of(r["credit"])


def _never(rows: list[dict], fields: dict) -> list[dict]:
    """Python's last word on the rows: each counted part naming what the candidate never claims at 0,
    its row combined again. It runs after the evidence check, which is asked what it always was (§2.4)."""
    for r, row in zip(rows, fields["requirements"]):
        if any(x["never_claimed"] for x in r["parts"]):
            for x in r["parts"]:
                if x["never_claimed"]:
                    x["read_credit"], x["credit"] = x["credit"], 0   # read_credit: what the check is asked on
            _recombine(r, parts_of(row)[0])
    return rows


def scoring(fields: dict, *, title: str, jd: str, facts: dict[str, str],
            rulings: list[dict] | None = None, projects: dict[str, str] | None = None,
            t: Targets | None = None) -> dict:
    """The §2.4 score from the requirement rows, with how each row and part
    counted. A counted part counts as missing, its row's weight kept, when its
    row's quote isn't in the posting or its own quote isn't in its row, or when
    it is met or partial with no evidence left (a technical or domain part
    needs a fact id). A failed check costs its part and never leaves it out: a
    missing part left out would raise the score. A part counts unless it is
    soft, eligibility or optional, whatever its row's kind, which is a label;
    a row with no counted part is shown, never scored.

    With the evidence check's rulings, each asked part (_asked, below) counts
    at the lower of its credit and its ruling's, the lowest ruling when it has
    several, and its row is combined again; a ruling for any other part is
    ignored, and an asked part with none keeps its first reading and is
    unruled. Each row then also holds first_credit, each part first_credit,
    asked, ruling and unruled, and the result first_score."""
    t = t or targets()
    rows = [_row(n, row, title=title, jd=jd, facts=facts, projects=projects, t=t)
            for n, row in enumerate(fields["requirements"], 1)]
    first = _total(fields, _never(copy.deepcopy(rows), fields))
    if rulings is None:
        rows = _never(rows, fields)
        return {"rows": rows, **first, "scored_rows": sum(r["scored"] for r in rows)}
    check = WEIGHTS["check"]
    lowest = {}                                      # (n, part) -> the lowest ruling for it
    for x in rulings:
        key = (x["n"], x.get("part", 1))
        if key not in lowest or check[x["ruling"]] < check[lowest[key]]:
            lowest[key] = x["ruling"]
    for r, row in zip(rows, fields["requirements"]):
        r["first_credit"] = r["credit"]
        for x in r["parts"]:
            x["first_credit"], x["asked"] = x["credit"], _asked(r, x)
            x["ruling"] = lowest.get((r["n"], x["p"])) if x["asked"] else None
            x["unruled"] = x["asked"] and x["ruling"] is None
            if x["ruling"] is not None:
                x["credit"] = min(x["credit"], check[x["ruling"]])
        _recombine(r, parts_of(row)[0])
    rows = _never(rows, fields)
    return {"rows": rows, **_total(fields, rows), "scored_rows": sum(r["scored"] for r in rows),
            "first_score": first["score"]}


def _total(fields: dict, rows: list[dict]) -> dict:
    """required_fit, preferred_fit, fit and score from each row's credit (§2.4's score block). With no
    scored row nothing counts, so there is no fit: fit and score are None, never 0."""
    w = WEIGHTS
    sums = {"required": [0.0, 0], "preferred": [0.0, 0]}   # per section: sum(weight x credit), sum(weight)
    for r, row in zip(rows, fields["requirements"]):
        if r["scored"]:
            sums[row["section"]][0] += row["weight"] * r["credit"]
            sums[row["section"]][1] += row["weight"]
    fit_of = {side: (got / total if total else None) for side, (got, total) in sums.items()}
    s = w["section"]
    total_weight = sum(s[side] * total for side, (_, total) in sums.items())
    if not total_weight:
        return {"required_fit": None, "preferred_fit": None, "fit": None, "score": None}
    fit = sum(s[side] * got for side, (got, _) in sums.items()) / total_weight
    total = math.floor(100 * fit + 0.5) + w["seniority_read"][fields["seniority_read"]]
    low, high = w["clamp"]
    return {"required_fit": fit_of["required"], "preferred_fit": fit_of["preferred"], "fit": fit,
            "score": max(low, min(high, total))}


def _asked(row_s: dict, part_s: dict) -> bool:
    """Does the check rule this part: counted in a scored row, met or partial, and still worth something after Python's checks?"""
    return row_s["scored"] and part_s["counted"] and part_s["status"] in ("met", "partial") and part_s.get("read_credit", part_s["credit"]) > 0


def asked(scored: dict) -> list[tuple[int, int]]:
    """The (n, part) of each part the evidence check is asked to rule (§2.4). A
    part already at 0 after Python's checks can go no lower, and an uncounted
    one can move nothing, so neither is asked."""
    return [(r["n"], x["p"]) for r in scored["rows"] for x in r["parts"] if _asked(r, x)]


def kept_facts(scoring_: dict) -> dict[str, str]:
    """Every fact id triage_scoring kept, with its text as the block printed it
    when the posting was triaged, so a ledger edit since changes nothing (§2.4)."""
    facts = {}
    for row in (scoring_ or {}).get("rows", []):
        for part in row.get("parts") or []:
            facts.update(part.get("facts") or {})
    return facts


def kept_projects(scoring_: dict) -> dict[str, str]:
    """Every fact id triage_scoring kept with its project's id, as kept_facts keeps its text."""
    projects = {}
    for row in (scoring_ or {}).get("rows", []):
        for part in row.get("parts") or []:
            projects.update(part.get("projects") or {})
    return projects


def project_ids(block: str) -> dict[str, str]:
    """Fact id -> its project's id, for every fact the block prints (fact_projects)."""
    return {fact: project for fact, (project, _) in fact_projects(block).items()}


def fact_projects(block: str) -> dict[str, tuple[str, str | None]]:
    """Fact id -> (its project's id, that project's Tech list as printed, or
    None), read from the section candidate_block generates, as printed_facts
    reads the facts (§2.4)."""
    _, found, projects = block.partition(PROJECTS_HEADER)
    out, project = {}, None
    for line in projects.splitlines() if found else []:
        if m := PROJECT_LINE.match(line):
            body = m[2].removesuffix(OFF_PAGE)
            tech = body.rpartition(TECH)[2].removesuffix(".") if TECH in body else None
            project = (m[1], tech)
        elif (fact := FACT_LINE.match(line)) and project is not None:
            out[fact[1]] = project
    return out


def rows_text(fields: dict, scored: dict, block: str) -> str:
    """evidence_check.md's {rows}: every requirement in order with its quote,
    section, kind, weight and join, then each of its parts with its quote, kind,
    whether it is optional, its status, whether the check is asked to rule it,
    and each kept evidence id with the fact text triage read, its project and
    that project's Tech list, as the block prints them, so a technology the
    project used is read with its facts. Never triage's why, verdict, score
    or rationale (§2.4)."""
    ruled, projects = set(asked(scored)), fact_projects(block)

    def cited(e: str, facts: dict[str, str]) -> str:
        if e not in facts:                           # candidate.md
            return f"    - {e}"
        project, tech = projects.get(e, (None, None))   # a fact the block no longer prints keeps its text alone
        source = (f", from {project}" + (f" (Tech: {tech})" if tech else "")) if project else ""
        return f"    - {e}{source}: {facts[e]}"

    blocks = []
    for r, row in zip(scored["rows"], fields["requirements"]):
        join, parts = parts_of(row)
        lines = [f"Row {r['n']}",
                 f"Requirement: {row['text']}",
                 f"Section: {row['section']}. Kind: {row['kind']}. Weight: {row['weight']}. Parts joined by: {join}."]
        for x, part in zip(r["parts"], parts):
            lines += [f"  Part {x['p']} (asked: {'yes' if (r['n'], x['p']) in ruled else 'no'})",
                      f"  Asks for: {part['text']}",
                      f"  Kind: {part['kind']}. Optional: {'yes' if part['optional'] else 'no'}."
                      f" Status: {part['status']}."]
            if x["evidence"]:
                lines.append("  Evidence:")
                lines += [cited(e, x["facts"]) for e in x["evidence"]]
            else:
                lines.append("  Evidence: none")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def check_extras(reply: dict, fields: dict, *, title: str, jd: str, facts: dict[str, str],
                 scored: dict, projects: dict[str, str] | None = None) -> dict:
    """Python's checks on what the evidence check said beyond the rulings it
    scored, as evidence_scoring stores them (§2.4). ignored: each ruling that
    counted for nothing, with why (no_such_row, no_such_part, not_asked, or
    duplicate for a second ruling of one part). missing_met: each item's
    evidence checked as a part's is, no_evidence when none is left (fact ids
    only for a technical or domain part), and not_missing when its n and part
    name no missing part. left_out: each quote searched for in the posting.
    None of it moves the score.

    Which parts were asked comes from each part's asked, set before the
    rulings applied, so a ruling that lowered a part to 0 is never not_asked.
    Of several rulings of one asked part, the lowest (its first, on a tie) is
    the one that counted, and every other is duplicate."""
    rows, ignored = fields["requirements"], []
    ruled = {(r["n"], x["p"]) for r in scored["rows"] for x in r["parts"] if x.get("asked")}
    counted = {}                                     # (n, part) -> the index of the ruling that counted
    check = WEIGHTS["check"]
    for i, r in enumerate(reply["rulings"]):
        key = (r["n"], r["part"])
        if key in ruled and (key not in counted or check[r["ruling"]] < check[reply["rulings"][counted[key]]["ruling"]]):
            counted[key] = i

    def part_at(n: int, p: int) -> tuple[dict | None, dict | None]:
        row = rows[n - 1] if 1 <= n <= len(rows) else None   # never a negative index
        parts = parts_of(row)[1] if row else []
        return row, (parts[p - 1] if 1 <= p <= len(parts) else None)

    for i, r in enumerate(reply["rulings"]):
        row, part = part_at(r["n"], r["part"])
        key = (r["n"], r["part"])
        why = ("no_such_row" if row is None else "no_such_part" if part is None else "not_asked" if key not in ruled
               else "duplicate" if counted[key] != i else None)
        if why:
            ignored.append({"n": r["n"], "part": r["part"], "reason": why})
    missing_met = []
    for item in reply["missing_met"]:
        _, part = part_at(item["n"], item["part"])
        check_ = kept_evidence(item["evidence"], facts, projects)
        shown = check_["facts"] if part and part["kind"] in NEEDS_A_FACT else check_["evidence"]
        missing_met.append({"n": item["n"], "part": item["part"], **check_, "no_evidence": not shown,
                            "not_missing": part is None or part["status"] != "missing"})
    left_out = [{"text": item["text"], "quote_found": quoted(item["text"], title=title, jd=jd)}
                for item in reply["left_out"]]
    return {"ignored": ignored, "missing_met": missing_met, "left_out": left_out}


def _loss(x: dict, part: dict, row_found: bool) -> dict:
    """Why one counted part lost credit, with to for a part the check lowered:
    unverified when its row's quote isn't in the posting, not_in_item when its own isn't in its row."""
    lowered = x.get("ruling") is not None and x["credit"] < x["first_credit"]
    reason = ("unverified" if not row_found else "not_in_item" if not x["quote_found"]
              else "never_claimed" if x.get("never_claimed") and part["status"] != "missing"
              else "no_citation" if x["no_evidence"] and not part["evidence"]
              else "no_evidence" if x["no_evidence"] else "lowered" if lowered else part["status"])
    return {"reason": reason, **({"to": x["ruling"]} if reason == "lowered" else {})}


def score_account(fields: dict, scored: dict) -> dict | None:
    """Where a stored score lost points (§5); None for a reply with no
    requirement rows. losses: every scored row below full credit, required rows
    first and heaviest first within each. status is the row's status as
    triage's counted parts give it, before Python's checks and the check. A
    row whose own quote isn't in the posting takes unverified, however many
    parts it has. Otherwise a row with one counted part takes that part's
    reason: not_in_item (its quote isn't in its row), no_citation (a met or
    partial part citing nothing), no_evidence (its cited evidence didn't check
    out), lowered (the evidence check lowered it from its status, `to` its
    ruling), missing or partial; a row with several takes its shown status
    (met, partial or missing). Each row also lists each counted part below
    full credit, {p, text, status, reason, to?}, with the same reasons.
    deductions: the seniority penalty when it applied, its points from
    WEIGHTS. before_check: the score before the evidence check, when the check
    changed it. to_check: every eligibility part not met, {n, p, text,
    section, status}, which no score counts. no_scored: true when no row
    counts toward the score, so there is no fit."""
    if "requirements" not in fields or not scored.get("rows"):
        return None
    losses = []
    for r, row in zip(scored["rows"], fields["requirements"]):
        if not r["scored"] or r["credit"] >= 1:
            continue
        join, parts = parts_of(row)
        live = [(x, part) for x, part in zip(r["parts"], parts) if x["counted"]]
        claimed = status_of(combine(join, [WEIGHTS["credit"][part["status"]] for _, part in live]))
        if len(live) == 1:
            why = _loss(*live[0], r["quote_found"])
        else:
            why = {"reason": "unverified" if r["unverified"] else r["status"]}
        loss = {"n": r["n"], "text": row["text"], "section": row["section"], "weight": row["weight"],
                "status": claimed, **why}
        loss["parts"] = [{"p": x["p"], "text": part["text"], "status": part["status"],
                          **_loss(x, part, r["quote_found"])}
                         for x, part in live if x["credit"] < 1]
        losses.append(loss)
    losses.sort(key=lambda x: (x["section"] != "required", -x["weight"], x["n"]))
    deductions = []
    if points := WEIGHTS["seniority_read"][fields["seniority_read"]]:
        deductions.append({"points": points, "reason": fields["seniority_read"]})
    first = scored.get("first_score")
    return {"losses": losses, "deductions": deductions, "no_scored": not any(r["scored"] for r in scored["rows"]),
            "before_check": first if first is not None and first != scored["score"] else None,
            "to_check": [{"n": r["n"], "p": x["p"], "text": part["text"], "section": row["section"],
                          "status": part["status"]} for r, row, x, part in eligibility_parts(fields, scored)
                         if part["status"] != "met"]}


def eligibility_parts(fields: dict, scored: dict):
    """(row's scoring, row, part's scoring, part) for every eligibility part, in
    order: what eligibility_to_check and to_check read, whatever the row's kind (§2.4)."""
    for r, row in zip(scored["rows"], fields["requirements"]):
        for x, part in zip(r["parts"], parts_of(row)[1]):
            if part["kind"] == "eligibility":
                yield r, row, x, part


def mismatch(verdict: str, score: int | None) -> bool:
    """Do the verdict and the score disagree, by the score block's mismatch line (§2.4)?
    Only the cases Python's verdict still allows: a consider from 85, a skip from 60.
    No score (no scored row) disagrees with nothing."""
    m = WEIGHTS["mismatch"]
    if score is None:
        return False
    return (verdict == "consider" and score >= m["consider_from"]) or (verdict == "skip" and score >= m["skip_from"])


DISCIPLINE_LINES = {"different": "Skip: not your kind of work (a different discipline).",
                    "not_a_role": "Skip: not a job posting."}
NO_SCORED_LINE = ("Consider: no requirement counts toward the score (each one reads as soft, eligibility or optional),"
                  " so there is no fit. Read it yourself.")


def model_skip_line(fields: dict) -> str:
    """A model skip's line when the reply has no rationale (§2.4): what code knows, the model's
    verdict and its reading of the role."""
    about = " ".join(str(fields.get("actually_about") or "").split()).rstrip(".")
    return f"Skip: the model's own verdict; it reads the role as {about}." if about else "Skip: the model's own verdict."


def decide(fields: dict, scored: dict) -> dict:
    """Python's verdict, by the score block's verdict line (§2.4), as
    {verdict, reason, line}: a skip for a different discipline or not a role
    (reason discipline), or for the model's own skip, which vetoes (model);
    else a consider when no row is scored, since there is no fit (no_scored);
    else a skip for a score under the line (score); else a consider when
    a required scored row of weight 4 or 5 is not met, its shown status, the
    preferred scored rows standing in when no required row is scored (key_row);
    else an apply (met). line is the one sentence a reader is shown. The model's
    apply or consider never changes the verdict; only its skip does. score is
    the fit, and the lines say so; a model skip's line is the model's rationale."""
    v = WEIGHTS["verdict"]
    if fields["discipline"] in DISCIPLINE_LINES:
        return {"verdict": "skip", "reason": "discipline", "line": DISCIPLINE_LINES[fields["discipline"]]}
    if fields["verdict"] == "skip":                  # the model's skip vetoes: a fixed-term or a missing-degree
        return {"verdict": "skip", "reason": "model",  # role with a plain title has no other signal
                "line": fields.get("rationale") or model_skip_line(fields)}
    score = scored["score"]
    if score is None:                                # nothing counted: no fit, so never under the line
        return {"verdict": "consider", "reason": "no_scored", "line": NO_SCORED_LINE}
    if score < v["skip_below"]:
        return {"verdict": "skip", "reason": "score", "line": f"Skip: fit {score}% is under {v['skip_below']}%."}
    rows = [(r, row) for r, row in zip(scored["rows"], fields["requirements"]) if r["scored"]]
    required = [(r, row) for r, row in rows if row["section"] == "required"]
    standing_in = not required
    for r, row in required or rows:                  # with no required scored row, the preferred stand in
        if row["weight"] >= v["key_weight"] and r["status"] != "met":
            line = (f"Consider: no required row is scored, and preferred row {r['n']} (weight {row['weight']})"
                    if standing_in else f"Consider: required row {r['n']} (weight {row['weight']})")
            return {"verdict": "consider", "reason": "key_row", "line": f"{line}, '{row['text']}', is not fully met."}
    which = "preferred row" if standing_in else "required row"
    return {"verdict": "apply", "reason": "met",
            "line": f"Apply: fit {score}%, and every {which} of weight {v['key_weight']} or 5 is met."
                    + (" No required row is scored." if standing_in else "")}


def verdict_line(p: dict) -> str | None:
    """The one line why on a posting row, recomputed with no model call (§5):
    None until it is triaged; the rationale for a gate-1 decision or a reply
    with no requirement rows; otherwise Python's line, or the rationale where
    that line would contradict the stored verdict: a recomputed verdict above
    the stored one. A lower one is a check's lowered reading on a posting that
    kept its verdict, flagged, and its line stands."""
    verdict = p["triage_verdict"]
    if verdict is None:
        return None
    fields, scored = p["triage_fields"] or {}, p["triage_scoring"] or {}
    if (p["triage_model"] is None or "requirements" not in fields or "discipline" not in fields
            or "score" not in scored or "rows" not in scored or any("status" not in r for r in scored["rows"])):
        return p["triage_rationale"]
    decided = decide(fields, scored)
    if decided["verdict"] != verdict and ("verdict" not in scored or RANK[decided["verdict"]] > RANK.get(verdict, 0)):
        return p["triage_rationale"]
    return decided["line"]


def judged(fields: dict, scored: dict) -> dict:
    """The scoring with Python's verdict attached as its verdict (decide), as triage_scoring stores it (§2.4)."""
    scored["verdict"] = decide(fields, scored)
    return scored


def python_flags(fields: dict, title: str, jd: str, threshold: int, scored: dict | None = None, *,
                 verdict: str | None = None, lowered: bool = False) -> list[str]:
    """Python's own flags, after the model's: yoe_above_N, then with the scoring,
    requirement_unverified (a counted part of a scored row whose quote, or its
    row's, isn't found), met_without_evidence, no_scored_requirements,
    eligibility_to_check (an eligibility part not met in a required row,
    whatever the row's kind; one in a preferred row raises nothing),
    check_incomplete (an asked part the evidence check gave no ruling),
    verdict_score_mismatch, read against the verdict stored (Python's unless
    given), and check_lowered_verdict when lowered.
    None moves the verdict, the score or the state (§2.4)."""
    flags = []
    years = [int(n) for n in YEARS.findall(f"{title}\n{jd}")]
    if years and max(years) > threshold:
        flags.append(f"yoe_above_{max(years)}")
    if scored is not None:
        if any(x["unverified"] and x["counted"] for r in scored["rows"] for x in r["parts"]):   # nothing else can cost
            flags.append("requirement_unverified")
        if any(x["no_evidence"] for r in scored["rows"] for x in r["parts"]):
            flags.append("met_without_evidence")
        if not scored["scored_rows"]:
            flags.append("no_scored_requirements")
        if any(row["section"] == "required" and part["status"] != "met"
               for _, row, _, part in eligibility_parts(fields, scored)):
            flags.append(ELIGIBILITY_FLAG)           # a condition no page can show: unscored, flagged
        flags += check_flags(scored, verdict or (scored.get("verdict") or decide(fields, scored))["verdict"], lowered)
    return flags


def check_flags(scored: dict, verdict: str, lowered: bool = False) -> list[str]:
    """The last three of Python's flags, the only ones the evidence check's
    rulings can change, in §2.4's order: check_incomplete (an asked part the
    check gave no ruling), verdict_score_mismatch (the stored verdict against
    the score), and check_lowered_verdict (the check lowered the verdict of a
    posting already queued or tailored, which keeps the one it had)."""
    flags = []
    if any(x.get("unruled") for r in scored["rows"] for x in r["parts"]):
        flags.append(CHECK_INCOMPLETE)
    if mismatch(verdict, scored["score"]):
        flags.append(db.MISMATCH_FLAG)
    if lowered:
        flags.append(CHECK_LOWERED_FLAG)
    return flags


def block_hash(block: str) -> str:
    """The candidate block a call read, as triage_block_hash names it (§1, §2.4)."""
    return hashlib.sha256(block.encode()).hexdigest()[:16]


def printed_facts(block: str) -> dict[str, str]:
    """Fact id -> text, for every fact line the block prints, frozen or generated,
    read from the generated projects section only, so a line in candidate.md can
    never pass for a fact (§2.4). A block with no such section prints no fact."""
    _, found, projects = block.partition(PROJECTS_HEADER)
    return {m[1]: m[3] for m in FACT_LINE.finditer(projects)} if found else {}


_CLAIMS: dict[str, list] = {}                        # claims.yaml text -> its projects; an edit is a new key


def _ledger_projects() -> list[dict]:
    """The projects in the claims ledger, read on every call; the parse is
    reused while the text is unchanged, as llm.policy reuses its own."""
    text = (db.config_dir() / CLAIMS).read_text(encoding="utf-8")
    if text not in _CLAIMS:
        _CLAIMS.clear()
        _CLAIMS[text] = llm.load_yaml(text)["projects"]
    return _CLAIMS[text]


def candidate_block() -> str:
    """The candidate block (§2.4): candidate.md, then one line per page
    or interview project in the claims ledger with its employer, period, role
    and tech, and under each page project one line per fact that may reach a
    page (id, kind, text; never a fact whose own audience is hold, interview or answer).
    An interview project stays its one line, and a hold or answer project is left out
    whole, so no held fact reaches the prompt. Any other audience, a project's
    or a fact's, or a project with no employer or role, raises: only a period
    or a tech list may be missing (§1)."""
    if FROZEN_BLOCK is not None:
        return FROZEN_BLOCK.read_text(encoding="utf-8")
    path = db.config_dir() / CLAIMS
    lines = []
    for p in _ledger_projects():
        if p.get("audience") not in AUDIENCES:
            raise ValueError(f"{path}: project {p.get('id')!r} has audience {p.get('audience')!r},"
                             f" not page, interview, hold or answer (§1)")
        for f in p.get("facts") or []:
            if "audience" in f and f["audience"] not in AUDIENCES:
                raise ValueError(f"{path}: fact {f.get('id')!r} of {p.get('id')!r} has audience"
                                 f" {f['audience']!r}, not page, interview, hold or answer (§1, §2.4)")
            if "kind" not in f:
                raise ValueError(f"{path}: fact {f.get('id')!r} of {p.get('id')!r} has no kind (§1)")
        if p["audience"] in ("hold", "answer"):
            continue
        if missing := [k for k in ("employer", "role") if not p.get(k)]:
            raise ValueError(f"{path}: project {p.get('id')!r} has no {' or '.join(missing)} (§1, §2.4)")
        line = f"- {p['id']}: " + " | ".join(str(p[k]) for k in ("employer", "period", "role") if p.get(k)) + "."
        if p.get("tech"):
            line += " Tech: " + ", ".join(p["tech"]) + "."
        if p["audience"] == "interview":
            line += OFF_PAGE
        lines.append(line)
        if p["audience"] == "page":
            lines += [f"  - {f['id']} ({f['kind']}): {f['text']}" for f in p.get("facts") or []
                      if f.get("audience") in (None, "page")]
    text = (db.config_dir() / CANDIDATE).read_text(encoding="utf-8")
    return text.rstrip("\n") + "\n\n" + PROJECTS_HEADER + "\n\n" + "\n".join(lines) + "\n"


def prompt_fields(conn: sqlite3.Connection, posting: dict) -> dict:
    """triage.md's fields for a posting (§2.4): a missing title, location or JD
    is an empty string, as in gate 1. A posting with no company parks."""
    if posting["company_id"] is None:
        raise NeedsInput("no_company")
    return {"candidate_block": candidate_block(),
            "company": db.get(conn, "company", posting["company_id"])["name"],
            "title": posting["title"] or "",
            "location": posting["location"] or "",
            "jd": posting["jd_text"] or ""}


def triage_posting(payload: dict, *, conn: sqlite3.Connection, job_id: int) -> dict:
    skip_gate_1 = payload.get("skip_gate_1", False)  # a false block, overridden by the user (§2.4, §5)
    if type(skip_gate_1) is not bool:
        raise TypeError(f"skip_gate_1 must be a JSON boolean, not {skip_gate_1!r} (§2.4)")
    posting = db.get(conn, "posting", payload["posting_id"])
    posting_id = posting["id"]
    if posting["state"] != "discovered":               # a re-run repeats nothing, but its check still comes
        return {"posting_id": posting_id, "skipped": posting["state"], **checks(conn, posting_id)}
    title, jd = posting["title"] or "", posting["jd_text"] or ""
    if not skip_gate_1 and (decided := gate_1(title, jd, posting["location"] or "", company_name(conn, posting))):
        db.update(conn, "posting", posting_id, gate_1_fields(decided))
        return {"posting_id": posting_id, "verdict": decided["verdict"], **decided["result"]}
    fields = prompt_fields(conn, posting)
    threshold = yoe_threshold()                        # read before the call: a bad knob wastes nothing
    block = fields["candidate_block"]
    reply = llm.call("triage", conn=conn, job_id=job_id, reply=TriageReply,
                     candidate_block=block, company=fields["company"],
                     title=fields["title"], location=fields["location"], jd=fields["jd"])
    got = reply.fields
    scored = judged(got, scoring(got, title=title, jd=jd, facts=printed_facts(block), projects=project_ids(block)))
    verdict = scored["verdict"]["verdict"]           # Python's; the model's stays in triage_fields (§2.4)
    flags = list(dict.fromkeys(got["flags"] + python_flags(got, title, jd, threshold, scored)))   # first of each kept
    rationale = (OVERRIDE if skip_gate_1 else "") + (got.get("rationale") or scored["verdict"]["line"])
    columns = {"triage_verdict": verdict, "triage_score": scored["score"],
               "triage_flags": flags, "triage_rationale": rationale, "triage_fields": got,
               "triage_scoring": scored, "triage_block_hash": block_hash(block),
               "triage_model": reply.model, "triage_prompt_hash": reply.prompt_hash, **EVIDENCE_CLEARED}
    with db.transaction(conn):
        if db.get(conn, "posting", posting_id)["state"] == "discovered":   # it may have moved during the call
            columns["state"] = STATE[verdict]
        db.update(conn, "posting", posting_id, {**columns, "triage_at": db.STAMP})
    return {"posting_id": posting_id, "verdict": verdict, "score": columns["triage_score"],
            "flags": flags, **checks(conn, posting_id)}


def unchecked(conn: sqlite3.Connection, posting_id: int) -> dict | None:
    """A check_evidence payload {posting_id, triage_at} when the posting's check is still to come (§2.1, §2.4): a
    model apply or consider with at least one part to rule, in triaged, queued or tailored, no evidence_at, and
    among the checks of its current triage none pending, fewer than two failed and none dismissed. Else None."""
    p = db.get(conn, "posting", posting_id)
    fields, scored = p["triage_fields"] or {}, p["triage_scoring"] or {}
    if (p["triage_model"] is None or p["triage_verdict"] not in CHECKED_VERDICTS or not fields.get("requirements")
            or p["state"] not in db.QUEUE_STATES or p["evidence_at"] is not None or not scored.get("rows")
            or not asked(scored) or db.checks_given_up(conn, posting_id, p["triage_at"])):
        return None
    return {"posting_id": posting_id, "triage_at": p["triage_at"]}


def checks(conn: sqlite3.Connection, posting_id: int) -> dict:
    """{"enqueue": [check_evidence]} when the posting's check is still to come,
    from its state (unchecked), so a re-run after a crash still enqueues it;
    else {}. It inherits its parent's priority (§2.1, §2.4)."""
    found = unchecked(conn, posting_id)
    return {"enqueue": [{"kind": "check_evidence", "payload": found}]} if found else {}


def yoe_threshold() -> int:
    """policy.yoe_flag_threshold, which must be an int (§2.4, §7)."""
    threshold = llm.policy()["yoe_flag_threshold"]
    if type(threshold) is not int:
        raise TypeError(f"policy.yoe_flag_threshold must be an int, not {threshold!r} (§2.4, §7)")
    return threshold


def rechecked_flags(stored: list[str], fields: dict, scored: dict, verdict: str, lowered: bool = False) -> list[str]:
    """The flags after the check (§2.4): triage's stored list without the three
    check_flags raises (unless the model wrote one itself), then check_flags
    again from the check's scoring and the verdict stored after it, so every
    other flag stays as triage stored it."""
    kept = [f for f in stored or [] if f not in CHECK_FLAGS or f in fields["flags"]]
    return list(dict.fromkeys(kept + check_flags(scored, verdict, lowered)))


def lowest(stored: str, recomputed: str) -> str:
    """The verdict after the check: the lower of the two, so it can only fall (§2.4)."""
    return min(stored, recomputed, key=RANK.__getitem__)


def check_evidence(payload: dict, *, conn: sqlite3.Connection, job_id: int) -> dict:
    """The evidence check (§2.4): one call reads triage's rows against the
    facts they cite, and each asked row counts at the lower of the two readings.
    Writes the score, scoring, flags and the evidence columns, and the
    verdict recomputed from its reading, which can only fall: on a posting
    still triaged it writes the verdict and moves the state by it; a queued or
    tailored posting keeps its verdict and state, its scoring holds the lowered
    verdict, and it is flagged check_lowered_verdict. Of the flags it
    recomputes only the three its rulings can change (check_flags); every
    other stays as triage stored it.
    A posting triaged again since the job was enqueued, or already checked, or
    not a model apply or consider with at least one requirement row, or no
    longer in triaged, queued or tailored, ends skipped with no call, and so
    does one with no part to rule (nothing_to_check), and, with
    policy.evidence_check false, one that would be asked (off): triage's
    verdict, score and flags stand, and evidence_at stays NULL."""
    posting_id = payload["posting_id"]
    posting = db.get(conn, "posting", posting_id)
    fields = posting["triage_fields"] or {}
    if posting["triage_at"] != payload["triage_at"]:
        return {"posting_id": posting_id, "skipped": "retriaged"}
    if posting["evidence_at"] is not None:
        return {"posting_id": posting_id, "skipped": "checked"}
    if (posting["triage_model"] is None or posting["triage_verdict"] not in CHECKED_VERDICTS
            or not fields.get("requirements")):
        return {"posting_id": posting_id, "skipped": "not_checkable"}
    if posting["state"] not in db.QUEUE_STATES:       # skipped, applied or expired since: unchecked, moved_on
        return {"posting_id": posting_id, "skipped": "moved_on"}
    title, jd = posting["title"] or "", posting["jd_text"] or ""
    facts = kept_facts(posting["triage_scoring"])      # the fact texts triage read, whatever the ledger says now
    kept = kept_projects(posting["triage_scoring"])
    first = scoring(fields, title=title, jd=jd, facts=facts, projects=kept)
    if not asked(first):                             # nothing to rule: no call
        return {"posting_id": posting_id, "skipped": "nothing_to_check"}
    if not llm.evidence_check():                     # switched off: triage's reading stands
        return {"posting_id": posting_id, "skipped": "off"}
    asking = prompt_fields(conn, posting)            # today's block (§2.4)
    asking["rows"] = rows_text(fields, first, asking["candidate_block"])
    reply = llm.call("evidence_check", conn=conn, job_id=job_id, reply=CheckReply,
                     candidate_block=asking["candidate_block"], company=asking["company"], title=asking["title"],
                     location=asking["location"], jd=asking["jd"], rows=asking["rows"])
    got = reply.fields
    scored = judged(fields, scoring(fields, title=title, jd=jd, facts=facts, rulings=got["rulings"], projects=kept))
    extras = {"block_hash": block_hash(asking["candidate_block"]),
              **check_extras(got, fields, title=title, jd=jd, scored=scored,   # missing_met may cite any printed fact
                             facts=printed_facts(asking["candidate_block"]),
                             projects=project_ids(asking["candidate_block"]))}
    with db.transaction(conn):
        now = db.get(conn, "posting", posting_id)      # it may have been triaged again during the call
        if now["triage_at"] != payload["triage_at"] or now["evidence_at"] is not None:
            return {"posting_id": posting_id, "skipped": "retriaged" if now["evidence_at"] is None else "checked"}
        scored["verdict"]["verdict"] = verdict = lowest(now["triage_verdict"], scored["verdict"]["verdict"])
        columns = {}
        if now["state"] == "triaged":                # the verdict and the state follow the check's reading
            columns = {"triage_verdict": verdict, "state": STATE[verdict]}
        lowered = now["state"] != "triaged" and verdict != now["triage_verdict"]   # queued or tailored: kept, flagged
        flags = rechecked_flags(now["triage_flags"], fields, scored, columns.get("triage_verdict", now["triage_verdict"]),
                                lowered)
        db.update(conn, "posting", posting_id, {
            **columns, "triage_score": scored["score"], "triage_scoring": scored, "triage_flags": flags,
            "evidence_fields": got, "evidence_scoring": extras, "evidence_model": reply.model,
            "evidence_prompt_hash": reply.prompt_hash, "evidence_at": db.now(conn)})
    return {"posting_id": posting_id, "score": scored["score"], "first_score": scored["first_score"],
            "verdict": verdict, "lowered": [r["n"] for r in scored["rows"] if r["credit"] < r["first_credit"]],
            "flags": flags}
