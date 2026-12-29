"""
triage_posting: gate 1 (the two hard stops, then a location clearly outside
the US, then a title naming a short-term or contract role, then a title naming
an off-target role, then a title naming no engineering or research work, then a title naming work outside the
field, a family of OFF_FIELD), gate 2 (one structured model call), the score, the
verdict and the flags; and
check_evidence, the evidence check, a second call that reads the rows against
the cited facts. Implements docs/architecture.md §2.4.

Gate 1 is a string match and makes no call. Gate 2 asks the model to extract,
never to score: it lists every qualification item in the posting with its
weight and its parts, each part with its status and evidence. Python checks
that each item is in the posting, each part in its item and each evidence id a
fact the block printed, combines each row's counted parts into its credit, and
computes the score from the rows with WEIGHTS, and the verdict from the score
and the rows (decide); the model's own verdict is kept in triage_fields and
decides only to skip: its skip vetoes. Flags never move either. Storage is unconditional (P3): the
posting already exists, and triage only updates it.

The evidence check never sees triage's why, verdict, score or rationale. Each
part it rules counts at the lower of the two readings, and its row is combined
again, so it can lower a score and never raise one. It recomputes the verdict,
which can only fall: on a posting still triaged it writes the verdict and its
state; a queued or tailored posting keeps both and is flagged
check_lowered_verdict.
"""

import contextlib
import copy
import hashlib
import math
import re
import sqlite3
from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from jobagent import ats, db, deadline, gate, jobs, llm, posting_read, roles
from jobagent.jobs import NeedsInput
from jobagent.verify import ledger, record

ROOT = Path(__file__).resolve().parents[3]
CANDIDATE_PATH = ROOT / "config" / "candidate.md"    # resolved from the module
CLAIMS_PATH = ROOT / "config" / "claims.yaml"
FROZEN_BLOCK = None    # tests set a frozen whole block, read as written (§3)

HARD_STOPS = ("U.S. Person", "Permanent Resident")   # §2.4 gate 1, exactly these two

# Each phrase as whole words, its last word in the forms §2.4 lists. Between
# words, any run of whitespace counts, or none, or a hyphen (ASCII, U+2010,
# U+2011 or the en dash U+2013) joining them with no space; a spaced dash ("the
# US - Persons") is punctuation. The US abbreviation is in capitals (US, U.S,
# U.S., U. S or U. S., any whitespace inside), since lower-case "us" is the
# pronoun, and a period counts only inside it; United States and the other words
# are any case. A match followed directly by the equal-opportunity sentence's
# words ("with disabilities", "with a disability", "requiring accommodation"...)
# is not a stop. Matched on the text with the invisible characters removed, as
# ats.clean stores it, so the rationale can quote it.
_SEP = r"(?:\s*|[-\u2010\u2011\u2013])"
_US = rf"(?:U\.\s*S\.?|US|(?i:united{_SEP}states))"
_EEO = rf"with{_SEP}(?:a{_SEP})?disabilit(?:y|ies)|(?:requiring|needing|who{_SEP}need){_SEP}(?:a{_SEP})?(?:reasonable{_SEP})?accommodations?"
_NOT_EEO = rf"(?!(?i:{_SEP}(?:{_EEO}))(?!\w))"
GATE_1 = {
    "U.S. Person": re.compile(rf"(?<!\w){_US}{_SEP}(?i:persons?)(?!\w){_NOT_EEO}"),
    "Permanent Resident": re.compile(rf"(?<!\w)(?i:permanent{_SEP}residen(?:ts?|cy))(?!\w){_NOT_EEO}"),
}

# Gate 1's location rule (§2.4): a location is outside the US when it names a
# country or region below and nothing US. Names are whole words in any case;
# abbreviations and codes are whole words in capitals; a two-letter code counts
# only after a comma, a country's only when it is not also a state's. Anything
# else goes to gate 2.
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

# Gate 1's title rule (§2.4, step 5f): a title naming a short-term or contract
# role, as whole words in any case, a hyphen in co-op or contract-to-hire any of
# the four joining hyphens; or a duration in months. "resident" alone is not on
# the list, and the word "contract" never counts as the second word of "smart
# contract"; "contractor" and "contract-to-hire" after "smart" still do.
SHORT_TERM = ("intern", "internship", "internships", "co-op", "fellow", "fellows", "fellowship", "fellowships",
              "residency", "apprentice", "apprenticeship", "contract", "contractor", "contract-to-hire",
              "temporary", "temp", "seasonal", "freelance")
_HYPHEN = "[-\u2010\u2011\u2013]"
SHORT_TERM_TITLE = re.compile(
    r"(?<!\w)(?:" + "|".join(re.escape(w).replace(r"\-", _HYPHEN) for w in sorted(SHORT_TERM, key=len, reverse=True))
    + rf")(?!\w)|(?<!\w)\d+(?:{_HYPHEN}|\s*)months?(?!\w)", re.I)
SMART = re.compile(rf"(?<!\w)smart(?:\s+|{_HYPHEN})$", re.I)   # "smart contract" is a blockchain job, not a term

# Gate 1's off-target title rule (§2.4, v3.1): a title naming a forward deployed
# engineer, a solutions architect, a manager, or a level above the target, as whole words in
# any case, a space matching any whitespace and the hyphen any of the four joining
# hyphens. "Solutions Engineer" and "Software Architect" are untouched. Staff, as a whole word, is a level above the
# target (Robin, Nov 8), except in "Member of Technical Staff", in any case or spacing, which is no level.
OFF_TARGET = ("forward deployed", "forward-deployed", "solutions architect", "solution architect", "principal",
              "distinguished", "director", "manager", "managers", "head of", "VP", "vice president", "chief", "CTO", "CEO", "CFO", "COO",
              "CIO", "CISO", "staff")
# "Member of Technical Staff" and its variants, in any case or spacing (the check of 0137): "Member of the Technical
# Staff", "Members of Technical Staff", "Technical Staff Member".
MEMBER_OF_TECHNICAL_STAFF = re.compile(
    r"(?<!\w)(?:members?\s+of\s+(?:the\s+)?technical\s+staff|technical\s+staff\s+members?)(?!\w)", re.I)
OFF_TARGET_TITLE = re.compile(
    r"(?<!\w)(?:" + "|".join(re.escape(w).replace(r"\-", _HYPHEN).replace(r"\ ", r"\s+")
                             for w in sorted(OFF_TARGET, key=len, reverse=True)) + r")(?!\w)", re.I)

# Gate 1's no-engineering title rule (§2.4, waves): a title naming none of these,
# as whole words in any case, each also with a final "s", is a skip.
ENGINEERING = ("engineer", "engineering", "developer", "software", "SWE", "programmer", "scientist", "researcher",
               "research", "architect", "tech", "technical", "devops", "SRE", "MTS")
ENGINEERING_TITLE = re.compile(
    r"(?<!\w)(?:" + "|".join(re.escape(w) for w in sorted(ENGINEERING, key=len, reverse=True)) + r")s?(?!\w)", re.I)

# Gate 1's field rule (§2.4, issue 189), read last: a title naming a family below is a skip. Each family's label for
# its rationale; its terms that count anywhere in the title, those that count only in its role (the title up to its
# first separator, role_of); the terms that keep it anywhere in the title; and the companies it never skips at,
# trimmed, in any case. Families are read in this order and the first that matches decides (Robin, Nov 18).
OFF_FIELD = {
    "hardware": {
        "label": "hardware or another engineering field",
        "anywhere": ("hardware", "firmware", "embedded", "FPGA", "ASIC", "SoC", "EE", "silicon", "RTL", "PCB", "analog",
                     "RF", "semiconductor", "chip", "physical design", "design verification", "verification engineer",
                     "substrate", "package layout", "advanced packaging", "turbomachinery", "system safety",
                     "mechanical", "electrical", "manufacturing", "manufacture", "computer architecture",
                     "cyber physical", "CPS", "data center", "datacenter", "data centre", "optical", "photonic",
                     "thermal", "battery", "batteries", "power system", "mechatronics", "avionics", "propulsion",
                     "civil", "structural", "aerospace", "aeronautical", "biomedical", "nuclear", "petroleum",
                     "geotechnical", "metallurgical", "HVAC", "signal integrity", "power integrity"),
        "role": ("controls", "control", "facilities", "facility", "power", "process", "flight test", "field service",
                 "supplier quality", "instrumentation", "protection", "commissioning", "construction"),
        "unless": (), "companies": ()},
    "systems": {
        "label": "Systems Engineer",
        "anywhere": ("systems engineer", "system engineer", "systems engineering", "system engineering"),
        "role": (),
        "unless": ("AI", "ML", "machine learning", "agentic", "LLM", "distributed", "reasoning", "MCP", "inference"),
        "companies": ("Cloudflare",)},
    "ml": {
        "label": "machine learning without AI",
        "anywhere": ("machine learning engineer", "machine learning researcher", "machine learning research",
                     "machine learning scientist", "ML engineer", "ML researcher", "ML research", "ML scientist",
                     "MLE"),
        "role": (), "unless": ("AI", "LLM", "GenAI", "generative", "applied"), "companies": ()},
    "vision_voice": {
        "label": "signal, vision or voice",
        "anywhere": ("signal processing", "DSP", "computer vision", "vision", "voice", "speech", "audio", "perception",
                     "imaging"),
        "role": (), "unless": (), "companies": ()},
    "rl_robotics": {
        "label": "RL or robotics",
        "anywhere": ("reinforcement learning", "RL", "robot", "robotic", "roboticist"),
        "role": (), "unless": (), "companies": ()},
    "mobile": {
        "label": "mobile",
        "anywhere": ("iOS", "Android", "mobile", "React Native", "Swift"),
        "role": (), "unless": (), "companies": ()},
    "lead": {"label": "lead", "anywhere": ("lead", "leader", "leadership"), "role": (), "unless": (), "companies": ()},
    "associate": {"label": "associate", "anywhere": ("associate",), "role": (),
                  "unless": ("engineer", "developer", "programmer", "SWE", "SDE"), "companies": ()},
    "phd": {
        "label": "PhD or postdoc",
        "anywhere": ("PhD", "Ph.D", "postdoc", "post doc", "postdoctoral", "post doctoral"),
        "role": (), "unless": ("MS", "M.S", "master", "master's", "BS", "B.S", "bachelor", "bachelor's"),
        "companies": ()},
    "mts": {
        "label": "Member of Technical Staff",
        "anywhere": ("member of technical staff", "members of technical staff", "member of the technical staff",
                     "members of the technical staff", "technical staff member", "MTS"),
        "role": (), "unless": (),
        "companies": ("OpenAI", "Anthropic", "xAI", "Microsoft", "Microsoft AI", "Reflection AI", "Abridge",
                      "Blossom-Health", "Brainbase Labs", "Capy", "Cloudflare", "Cohere", "Collinear AI", "Composio",
                      "DoorDash", "Etched", "Fireworks AI", "Handshake", "Labelbox", "Lila Sciences", "Mercor",
                      "Modal", "Perplexity", "Vercel", "Veritus", "embedding-vc", "salient")},
    "consulting": {"label": "consulting", "anywhere": ("consultant", "consulting"), "role": (), "unless": (),
                   "companies": ()},
    "product": {
        "label": "product work",
        "anywhere": ("product manager", "product management", "product owner", "product support", "product marketing",
                     "product design", "product designer", "product operations", "product ops", "product analyst",
                     "product specialist", "product strategy", "product lead"),
        "role": (), "unless": (), "companies": ()},
    "recruiting": {
        "label": "recruiting",
        "anywhere": ("recruiter", "recruiting", "recruitment", "sourcer", "sourcing", "talent"),
        "role": (), "unless": (), "companies": ()},
    "supervisor": {"label": "supervisor", "anywhere": ("supervisor",), "role": (), "unless": (), "companies": ()},
    "sales": {
        "label": "sales or solutions",
        "anywhere": (),
        "role": ("sales", "presales", "pre sales", "account executive", "business development", "solutions engineer",
                 "solution engineer", "solutions engineering", "solution engineering", "GTM", "go to market",
                 "value engineer"),
        "unless": (), "companies": ()},
    "customer": {"label": "customer or commercial", "anywhere": (), "role": ("customer", "commercial"), "unless": (),
                 "companies": ()},
    "reliability": {
        "label": "reliability or DevOps",
        "anywhere": ("site reliability", "SRE", "reliability", "DevOps", "dev ops", "production engineer",
                     "production engineering"),
        "role": (), "unless": (), "companies": ()},
    "platform": {"label": "platform engineer", "anywhere": (), "role": ("platform",), "unless": (), "companies": ()},
    "security": {
        "label": "security",
        "anywhere": ("security", "cybersecurity", "cyber security", "AppSec", "InfoSec", "SecOps"),
        "role": (), "unless": (), "companies": ()},
    "data": {"label": "data", "anywhere": ("data", "analytics", "analyst", "business intelligence"), "role": (),
             "unless": (), "companies": ()},
    "cloud": {"label": "cloud", "anywhere": ("cloud",), "role": (), "unless": (), "companies": ()},
    "network": {"label": "network", "anywhere": ("network", "networking"), "role": (), "unless": (), "companies": ()},
    "infrastructure": {"label": "infrastructure", "anywhere": ("infrastructure", "infra", "Kubernetes"), "role": (),
                       "unless": (), "companies": ()},
    "deployed": {
        "label": "forward deployed",
        "anywhere": ("forward deployment", "forward deployer", "deployed engineer", "deployment engineer",
                     "deployment strategist", "FDE"),
        "role": (), "unless": (), "companies": ()},
    "support": {
        "label": "support or IT",
        "anywhere": (),
        "role": ("support", "help desk", "helpdesk", "service desk", "technical services", "desktop", "technician",
                 "IT", "Linux", "Windows"),
        "unless": (), "companies": ()},
    "security_work": {
        "label": "security work",
        "anywhere": ("detection and response", "detection & response", "incident response", "vulnerability",
                     "vulnerabilities", "threat", "GRC", "compliance", "pentest", "pentesting", "penetration"),
        "role": (), "unless": (), "companies": ()},
    "implementation": {
        "label": "implementation",
        "anywhere": ("implementation", "professional services", "onboarding"),
        "role": (), "unless": (), "companies": ()},
    "devrel": {
        "label": "developer relations or field",
        "anywhere": ("developer advocate", "developer relations", "DevRel", "evangelist", "field engineer",
                     "field engineering", "field application"),
        "role": (), "unless": (), "companies": ()},
    "legal": {"label": "legal", "anywhere": (), "role": ("legal",), "unless": (), "companies": ()},
    "operations": {"label": "operations", "anywhere": (), "role": ("operations", "ops"),
                   "unless": ("operations research", "ML ops", "LLM ops"), "companies": ()},
    "other_work": {
        "label": "work outside engineering",
        "anywhere": (),
        "role": ("trainer", "curriculum", "education", "specialist", "investigator", "business partner", "marketing",
                 "strategist", "writer"),
        "unless": (), "companies": ()},
    "science": {
        "label": "natural science",
        "anywhere": ("chemistry", "chemist", "chemical", "biology", "biological", "biologist", "materials", "physics",
                     "physicist", "protein", "molecular", "molecules", "antibody", "life sciences", "climate",
                     "condensed matter", "diffraction", "solid state", "genomics", "clinical", "cheminformatics",
                     "bioinformatics", "BioML", "soft matter"),
        "role": (),
        "unless": ("software", "applied AI", "AI engineer", "AI architect", "data engineer", "field engineer",
                   "consultant"),
        "companies": ()},
}
OFF_FIELD_CASE_SENSITIVE = ("IT", "SoC", "EE")        # match only as written: "it" in a role is the pronoun
# The role ends at its first separator: a comma, ( [ | :, " @ ", a dash with whitespace on at least one side, or a
# dash right after "engineer" or "developer" in any case.
_DASH = "[-‐‑–—]"
ROLE_END = re.compile(rf"[,(\[|:]| @ |\s{_DASH}|{_DASH}\s|(?<=(?i:engineer)){_DASH}|(?<=(?i:developer)){_DASH}")


def _terms(terms) -> re.Pattern | None:
    """Whole words, a final s allowed, a space matching any run of whitespace and the four joining hyphens; the
    OFF_FIELD_CASE_SENSITIVE terms as written, every other in any case (§2.4). None for no terms."""
    if not terms:
        return None
    def one(t):
        body = r"[\s\-‐‑–]+".join(map(re.escape, t.split()))
        return f"{body}s?" if t in OFF_FIELD_CASE_SENSITIVE else f"(?i:{body}s?)"
    return re.compile(r"(?<!\w)(?:" + "|".join(one(t) for t in sorted(terms, key=len, reverse=True)) + r")(?!\w)")


_OFF_FIELD_TERMS = {f: {k: _terms(spec[k]) for k in ("anywhere", "role", "unless")} for f, spec in OFF_FIELD.items()}

# The §2.4 score block; §10 checks it against the document.
WEIGHTS = {
    "credit": {"met": 1, "partial": 0.5, "missing": 0},            # per counted part
    "check": {"supported": 1, "partial": 0.5, "unsupported": 0},   # a ruled part counts at the lower reading
    "combine": {"and": "mean", "or": "highest"},   # a row's credit from its counted parts', by its join
    "status": {"met_from": 0.75, "missing_to": 0.25},   # a row's shown status from its credit
    "unscored_kinds": ("soft", "eligibility"),      # a part of these kinds is never counted; a row's kind is a label
    "section": {"required": 1, "preferred": 0.5},   # s: how much a row of each section counts
    "seniority_read": {"at target": 0, "below target": 0, "above target": -15},
    "clamp": (0, 100),
    "verdict": {"skip_below": 55, "key_weight": 4},   # the verdict line: Python's verdict (v3.1)
    "mismatch": {"consider_from": 85, "skip_from": 60},
}

YEARS = re.compile(r"(\d+)\s*\+\s*(?:years?|yrs?)\b", re.I)    # "N+ years" (§2.4)
STATE = {"apply": "triaged", "consider": "triaged", "skip": "rejected"}
OVERRIDE = "gate 1 overridden: "                    # leads the rationale of a skip_gate_1 job (§2.4)

# What a block writes over every gate-2 column, so a re-triaged posting keeps no old judgment (§2.4).
# Any triage clears the evidence check's columns: a re-triaged posting keeps no old check (§2.4).
EVIDENCE_CLEARED = {"evidence_fields": {}, "evidence_scoring": {}, "evidence_model": None,
                    "evidence_prompt_hash": None, "evidence_at": None}
CLEARED = {"triage_score": None, "variant": None, "triage_model": None, "triage_prompt_hash": None,
           "triage_flags": [], "triage_fields": {}, "triage_scoring": {}, "triage_block_hash": None,
           **EVIDENCE_CLEARED}                       # the requirement list by list_columns: an extracted one is never cleared
CHECKED_VERDICTS = db.CHECKED_VERDICTS               # the model verdicts the evidence check reads (§2.4)
CHECK_INCOMPLETE = "check_incomplete"               # an asked row the check gave no ruling (§2.4)
CHECK_LOWERED_FLAG = db.CHECK_LOWERED_FLAG          # the check lowered the verdict of a queued posting (§2.4)
CHECK_FLAGS = (CHECK_INCOMPLETE, db.MISMATCH_FLAG, CHECK_LOWERED_FLAG)   # the flags the check's rulings can change (§2.4)
RANK = {"skip": 0, "consider": 1, "apply": 2}       # the check only lowers: a verdict never rises

AUDIENCES = ("page", "interview", "hold", "answer")   # a project's audience; a fact's, when it has one (§1); answer:
                                                     # answers and letters only, never this block (issue 705)
FACT_AUDIENCES = (*AUDIENCES, "founding")            # a fact may also back only the founding bullets, never this block (§1)
FROM_CANDIDATE = "candidate.md"                     # the one evidence that is not a fact id (§2.4)
ELIGIBILITY_FLAG = db.ELIGIBILITY_FLAG               # a required eligibility row not met (§2.4)
NEEDS_A_FACT = ("technical", "domain")              # kinds candidate.md alone can never evidence (§2.4)
PROJECTS_HEADER = ledger.PROJECTS_HEADER          # opens the section candidate_block generates; candidate.md may not hold it
FACT_LINE = re.compile(r"^  - (\S+) \((\w+)\): (.*)$", re.M)   # a fact as candidate_block prints it
PROJECT_LINE = re.compile(r"^- (\S+): (.*)$", re.M)                # a project as candidate_block prints it
TECH = " Tech: "                                                   # opens a project line's Tech list

# Python's checks (§2.4): what normalizing a quote and the posting folds away.
DASHES = re.compile("[\u2010-\u2015\u2212]")
NBSP = re.compile("[\u00a0\u2007\u202f]")
QUOTE_MARKS = re.compile("[\'\"\u2018\u2019\u201c\u201d\u00ab\u00bb`]")


Kind = Literal["technical", "experience", "domain", "education", "soft", "eligibility"]


class Part(BaseModel):
    """One thing a qualification item asks for (§2.4, step 5f), quoted from the
    item, validated as strictly as the reply. The leniencies, since a reply
    failing on them costs a paid retry: no evidence key reads as an empty
    list, and no optional key as false."""
    model_config = ConfigDict(extra="allow", strict=True)
    BRIEF: ClassVar[tuple] = ("why",)                 # left out of the brief wording: written after its answer (#133)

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
    kept, and lands in triage_fields with the rest (§2.4)."""
    model_config = ConfigDict(extra="allow", strict=True)
    BRIEF: ClassVar[tuple] = ("rationale",)           # left out of the brief wording: written after its verdict (#133)

    actually_about: str
    discipline: Literal["same", "adjacent", "different", "not_a_role"]
    title_misleading: bool
    seniority_read: Literal["below target", "at target", "above target"]
    location_fit: Literal["us", "non_us", "unclear"]   # orders the queue, never the score (§2.4)
    requirements: list[Requirement]
    variant: Literal["A", "B", "C", "D", "E"]
    export_risk: Literal["none", "possible", "likely"]
    export_quote: str
    flags: list[str]
    verdict: Literal["apply", "consider", "skip"]
    rationale: str


class Ruling(BaseModel):
    """The check's reading of one asked part, by its row n and its place in
    the row (§2.4). Any ints: one naming no row or no part is ignored and
    recorded as no_such_row or no_such_part, never a failed reply."""
    model_config = ConfigDict(extra="allow", strict=True)
    BRIEF: ClassVar[tuple] = ("why",)                 # left out of the brief wording: written after its answer (#133)
    n: int
    part: int
    ruling: Literal["supported", "partial", "unsupported"]
    why: str


class MissingMet(BaseModel):
    """A part triage had missing that the check says the facts show: shown, never scored (§2.4).
    A missing evidence key reads as an empty list, as a part's does.
    Any ints: one naming no missing part is not_missing."""
    model_config = ConfigDict(extra="allow", strict=True)
    BRIEF: ClassVar[tuple] = ("why",)                 # left out of the brief wording: written after its answer (#133)
    n: int
    part: int
    evidence: list[str] = Field(default_factory=list)
    why: str


class LeftOut(BaseModel):
    """A qualification in the posting that no row covers: shown, never scored (§2.4)."""
    model_config = ConfigDict(extra="allow", strict=True)
    BRIEF: ClassVar[tuple] = ("why",)                 # left out of the brief wording: written after its answer (#133)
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


def hard_stops(title: str, jd: str) -> dict[str, str]:
    """Each hard stop that matches, in HARD_STOPS order, with the first text it
    matched, read from the title first and then the JD, the invisible characters
    removed (§2.4)."""
    found = {}
    for phrase in HARD_STOPS:
        for text in (ats.visible(title), ats.visible(jd)):
            if m := GATE_1[phrase].search(text):
                found[phrase] = m[0]
                break
    return found


def outside_us(location: str) -> bool:
    """Gate 1's location rule (§2.4): the location names a non-US country or
    region and nothing US. A missing location is an empty string, never outside."""
    text = ats.visible(location)
    return (any(p.search(text) for p in NON_US_PLACE)
            and not any(p.search(text) for p in US_PLACE))


def short_term(title: str) -> str | None:
    """Gate 1's title rule (§2.4): the first SHORT_TERM word or month duration
    the title names, as written, invisible characters removed; None when it
    names none. The word "contract" right after "smart" never counts; "contractor"
    and "contract-to-hire" there still do."""
    text = ats.visible(title)
    for m in SHORT_TERM_TITLE.finditer(text):
        if not (m[0].lower() == "contract" and SMART.search(text[:m.start()])):
            return m[0]
    return None


def off_target(title: str) -> str | None:
    """Gate 1's off-target title rule (§2.4, v3.1): the first OFF_TARGET term the
    title names, as written, invisible characters removed; None when it names none. "Member of Technical Staff" is set
    aside first, so its Staff is no level (Robin, Nov 8)."""
    m = OFF_TARGET_TITLE.search(MEMBER_OF_TECHNICAL_STAFF.sub(" ", ats.visible(title)))
    return m[0] if m else None


def not_engineering(title: str) -> bool:
    """Gate 1's no-engineering title rule (§2.4, waves): the title, invisible
    characters removed, names none of ENGINEERING."""
    return ENGINEERING_TITLE.search(ats.visible(title)) is None


def role_of(title: str) -> str:
    """The title's role (§2.4, the field rule): the title, invisible characters removed, up to its first separator
    (ROLE_END), stripped; a title with none is all role."""
    text = ats.visible(title)
    m = ROLE_END.search(text)
    return (text[:m.start()] if m else text).strip()


# The families that leave Python's table under policy.title_read `decide`, where Jev and the description read decide
# those titles (§2.4, The switch; Fable's design of Dec 24, issue 1696). Every other family decides whatever it says.
JEV_FAMILIES = ("platform", "associate", "ml", "mts", "cloud", "infrastructure")


def off_field(title: str, company: str) -> dict | None:
    """Gate 1's field rule (§2.4, issue 189): the first family of OFF_FIELD, in order, whose anywhere terms the
    title names or whose role terms its role names, unless one of its unless terms is anywhere in the title or the
    company, trimmed and in any case, is one of its companies. Under policy.title_read `decide` (gate.title_read) the
    six of JEV_FAMILIES match nothing, so no title is skipped by both Python and Jev (issue 1696); the policy is read
    only when one of the six would match. {family, label, match}, the match as written and the
    first in the title; None when no family matches."""
    text, role = ats.visible(title), role_of(title)
    name = (company or "").strip().casefold()
    for family, spec in OFF_FIELD.items():
        terms = _OFF_FIELD_TERMS[family]
        found = [m for pattern, where in ((terms["anywhere"], text), (terms["role"], role))
                 if pattern is not None and (m := pattern.search(where))]
        if not found:
            continue
        if terms["unless"] is not None and terms["unless"].search(text):
            continue
        if name in {c.casefold() for c in spec["companies"]}:
            continue
        if family in JEV_FAMILIES and gate.title_read() == "decide":
            continue
        return {"family": family, "label": spec["label"], "match": min(found, key=lambda m: m.start())[0]}
    return None


def hard_stop_decision(title: str, jd: str) -> dict | None:
    """Gate 1's first rule on its own, which a paste sent straight to the tailor
    also meets (rule 1, §5): {verdict, rationale, result}, or None."""
    if matched := hard_stops(title, jd):
        quoted_ = "; ".join(f'{phrase} ("{text}")' for phrase, text in matched.items())
        return {"verdict": "blocked", "rationale": db.GATE_1_RATIONALES["hard_stop"] + quoted_,
                "result": {"hard_stops": list(matched)}}
    return None


def block_on_add(conn, posting_id: int) -> str | None:
    """A posting you added by hand, checked for the two hard stops as it is written (rule 1; Robin, Nov 8): a match is
    stored as gate 1 stores one, blocked and rejected, Override still reaching it; returns the rationale, or None when
    nothing matched and the posting waits untriaged for you. Nothing else runs."""
    posting = db.get(conn, "posting", posting_id)
    if not (decided := hard_stop_decision(posting["title"] or "", posting["jd_text"] or "")):
        return None
    db.update(conn, "posting", posting_id, {**CLEARED, **list_columns(conn, posting_id, []), "triage_verdict": decided["verdict"],
                                            "state": "rejected", "triage_at": db.now(conn), "triage_rationale": decided["rationale"]})
    return decided["rationale"]


def company_name(conn, posting: dict) -> str:
    """The posting's company name, which gate 1's field rule reads; "" for a posting with no company (§2.4)."""
    return "" if posting["company_id"] is None else db.get(conn, "company", posting["company_id"])["name"]


def gate_1_fields(conn, posting_id: int, decided: dict) -> dict:
    """What a gate 1 decision writes on a posting (rule 1, §2.4): the gate-2 columns cleared, the verdict, rejected,
    triage_at now and the rationale."""
    return {**CLEARED, **list_columns(conn, posting_id, []), "triage_verdict": decided["verdict"],
            "state": "rejected", "triage_at": db.STAMP, "triage_rationale": decided["rationale"]}


def gate_on_poll(conn, *, company_id: int | None = None) -> dict:
    """Gate 1 at every poll and discovery, whatever policy.poll_triage says, over the postings marked while it was false
    (issue 171, §2.3), from state: every posting the poller marked that gate 1 hasn't read yet (db.poll_waiting; optionally one company's), in one transaction. Each
    one gate 1 blocks or skips gets the verdict, state and rationale its triage_posting job's gate 1 writes (rule 1),
    with no model call; every other one stays discovered, untriaged until you click Triage or Tailor; each is marked
    gated, so none is read twice. Nothing is enqueued. {blocked, skipped, passed}, how many of each."""
    counts = {"blocked": 0, "skipped": 0, "passed": 0}
    with db.transaction(conn):
        for posting_id in db.poll_waiting(conn, company_id=company_id):
            posting = db.get(conn, "posting", posting_id)
            decided = gate_1(posting["title"] or "", posting["jd_text"] or "", posting["location"] or "",
                             company_name(conn, posting), own=own(posting))
            fields = {"poll_gate": db.POLL_GATE_DONE}
            if decided is None:
                counts["passed"] += 1
            else:
                fields |= gate_1_fields(conn, posting_id, decided)
                counts["blocked" if decided["verdict"] == "blocked" else "skipped"] += 1
            db.update(conn, "posting", posting_id, fields)
    return counts


def regate(conn, *, dry_run: bool = False) -> dict:
    """cli regate (issue 189, §2.4): today's gate 1, all six rules, over every stored posting db.regate_ready
    chooses, in one transaction, with no model call, no job and no network. Each one gate 1 decides gets what
    gate_on_poll writes for a decided one, and nothing else changes; under dry_run nothing is written.
    {read, rules: each rule's count by its GATE_1_RATIONALES key, fields: the field rule's count by family label,
    largest first, untriaged: how many stay untriaged}."""
    rules = dict.fromkeys((r for r in db.GATE_1_RATIONALES if r not in db.JEV_ONLY_RULES), 0)   # Python's alone
    families: dict[str, int] = {}
    read = 0
    with contextlib.nullcontext() if dry_run else db.transaction(conn):   # a dry run may read a read-only copy
        for posting_id in db.regate_ready(conn):
            read += 1
            posting = db.get(conn, "posting", posting_id)
            decided = gate_1(posting["title"] or "", posting["jd_text"] or "", posting["location"] or "",
                             company_name(conn, posting), own=own(posting))
            if decided is None:
                continue
            rules[next(r for r, start in db.GATE_1_RATIONALES.items() if decided["rationale"].startswith(start))] += 1
            if field := decided["result"].get("off_field"):
                label = OFF_FIELD[field["family"]]["label"]
                families[label] = families.get(label, 0) + 1
            if not dry_run:
                db.update(conn, "posting", posting_id, gate_1_fields(conn, posting_id, decided))
    order = list(spec["label"] for spec in OFF_FIELD.values())
    return {"read": read, "rules": rules,
            "fields": dict(sorted(families.items(), key=lambda kv: (-kv[1], order.index(kv[0])))),
            "untriaged": read - sum(rules.values())}


def own(posting: dict) -> bool:
    """Is this posting his own (db.his_own): one he added (source manual) or brought back (kept_at set)? No title rule
    and no description read skips it (§2.4; Robin, Dec 24; issues 1682 and 1696). A posting that carries neither field,
    as in an older compare file, is not."""
    return db.his_own({"source": posting.get("source"), "kept_at": posting.get("kept_at")})


def gate_1(title: str, jd: str, location: str, company: str, *, own: bool = False) -> dict | None:
    """Gate 1's decision (§2.4), the same for the pipeline, cli calibrate,
    cli compare and cli regate: the hard stops, then the location rule, then the short-term
    title rule, then the off-target title rule, then the no-engineering title rule,
    then the field rule, which reads the posting's company name ("" for none).
    `own` is own()'s answer for the posting: one he added or brought back himself meets only the
    hard stops and the location rule, never a title rule (Robin, Dec 24; issues 1682 and 1696).
    {verdict, rationale, result}, result the job result's own keys; None when
    no rule decides and the posting goes to gate 2."""
    if decided := hard_stop_decision(title, jd):
        return decided
    if outside_us(location):
        return {"verdict": "skip", "rationale": db.GATE_1_RATIONALES["outside_us"] + location,
                "result": {"outside_us": location}}
    if own:                                          # his own: no title rule skips it (issues 1682, 1696)
        return None
    if (match := short_term(title)) is not None:
        return {"verdict": "skip", "rationale": db.GATE_1_RATIONALES["short_term"] + match,
                "result": {"short_term": match}}
    if (match := off_target(title)) is not None:
        return {"verdict": "skip", "rationale": db.GATE_1_RATIONALES["off_target"] + match,
                "result": {"off_target": match}}
    if not_engineering(title):
        return {"verdict": "skip", "rationale": db.GATE_1_RATIONALES["not_engineering"],
                "result": {"not_engineering": True}}
    if (field := off_field(title, company)) is not None:
        return {"verdict": "skip", "rationale": f"{db.GATE_1_RATIONALES['off_field']}{field['label']}: {field['match']}",
                "result": {"off_field": {"family": field["family"], "match": field["match"]}}}
    return None


def normalized(text: str) -> str:
    """Text as Python's quote check compares it (§2.4): the invisible characters
    removed, Unicode dashes read as a hyphen and non-breaking spaces as a space,
    quote marks removed, whitespace collapsed, case folded."""
    text = QUOTE_MARKS.sub("", NBSP.sub(" ", DASHES.sub("-", ats.visible(text))))
    return " ".join(text.split()).casefold()


def list_columns(conn, posting_id: int, items: list[dict]) -> dict:
    """The requirement-list columns a triage writes: its items, or none on a block, as before; nothing at all over a list
    the extractor gave, which triage never overwrites (build 7.5, §2.4, §2.6)."""
    if db.get(conn, "posting", posting_id)["requirement_list_source"] == "extractor":
        return {}
    return {"requirement_list": items, "requirement_list_model": None, "requirement_list_prompt_hash": None,
            "requirement_list_source": "triage" if items else None}


def requirement_items(fields: dict) -> list[dict]:
    """A triage reply's items for the posting's requirement list: text and section only, never a
    weight, credit, status or evidence, and no eligibility row, which no page can prove (§1, §2.6)."""
    return [{"text": r["text"], "section": r["section"]} for r in fields.get("requirements") or [] if r.get("kind") != "eligibility"]


def within(quote: str, text: str) -> bool:
    """Is the quote in the text, both normalized (§2.4)?"""
    quote = normalized(quote)
    return bool(quote) and quote in normalized(text)


def quoted(quote: str, *, title: str, jd: str) -> bool:
    """Is the quote in the title or the JD, both normalized as the quote is (§2.4)?"""
    return within(quote, title) or within(quote, jd)


def kept_evidence(evidence: list[str], facts: dict[str, str], projects: dict[str, str] | None = None) -> dict:
    """Python's evidence check (§2.4): an id the block never printed is
    dropped. Each kept fact keeps its text and, where known, its project's
    id, for the console."""
    kept = [e for e in evidence if e == FROM_CANDIDATE or e in facts]
    projects = projects or {}
    return {"evidence": kept, "dropped": [e for e in evidence if e not in kept],
            "facts": {e: facts[e] for e in kept if e in facts},
            "projects": {e: projects[e] for e in kept if e in facts and e in projects}}


def parts_of(row: dict) -> tuple[str, list[dict]]:
    """(join, parts) of a reply row, a missing optional read as false and a
    missing join as "and". A row from before step 5f, with no parts, is one
    part: its own text, kind, status, evidence and why (§2.4)."""
    if "parts" in row:
        return row.get("join", "and"), [{"optional": False, "evidence": [], **p} for p in row["parts"]]
    return "and", [{"text": row["text"], "kind": row["kind"], "optional": False, "status": row["status"],
                    "evidence": row.get("evidence", []), "why": row.get("why", "")}]


def combine(join: str, credits: list[float]) -> float:
    """A row's credit from its parts' (the score block's row line): the mean for and, the highest for or."""
    return sum(credits) / len(credits) if WEIGHTS["combine"][join] == "mean" else max(credits)


def status_of(credit: float) -> str:
    """A row's shown status from its credit (the score block's status line)."""
    s = WEIGHTS["status"]
    return "met" if credit >= s["met_from"] else "missing" if credit <= s["missing_to"] else "partial"


NEVER_CLAIMED = ("tool calling", "tool calls", "tool use", "function calling", "function calls", "MCP", "Model Context Protocol")
NEVER = re.compile(r"(?<!\w)(?:" + "|".join(r"[\s-]+".join(map(re.escape, t.split())) for t in NEVER_CLAIMED) + r")(?!\w)", re.I)


def never_claimed(text: str) -> bool:
    """Does a part name what Robin never claims, tool calling, function calling or MCP? Whole words in any
    case, a hyphen read as a space, so "tool-calling" and "tool/function calling" count (§2.4)."""
    return NEVER.search(text or "") is not None


V2_KEYS = ("evidence", "dropped", "facts", "projects", "no_evidence")   # a v2 row's own keys, from its one part
V2_CHECK_KEYS = ("asked", "ruling", "unruled")


def _row(n: int, row: dict, *, title: str, jd: str, facts: dict[str, str], projects: dict[str, str] | None) -> dict:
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
        never = counted and never_claimed(part["text"])   # missing whatever the reply says, applied last (_never, §2.4)
        credit = w["credit"][part["status"]]
        if counted and (unverified or no_evidence):
            credit = 0
        scored_parts.append({"p": p, "quote_found": in_row, "status": part["status"], **check, "counted": counted,
                             "credit": credit, "unverified": unverified, "no_evidence": no_evidence, "never_claimed": never})
    out = {"n": n, "quote_found": found, "scored": any(x["counted"] for x in scored_parts),
           "unverified": not found, "parts": scored_parts}
    _recombine(out, join)
    if "parts" not in row:                           # a v2 row: the v2 console reads its one part at row level
        out.update({k: scored_parts[0][k] for k in V2_KEYS})
    return out


def _recombine(r: dict, join: str) -> None:
    """A row's credit from its counted parts', or for display from all its parts' when none counts, and its status."""
    counted = [x["credit"] for x in r["parts"] if x["counted"]]
    r["credit"] = combine(join, counted or [x["credit"] for x in r["parts"]])
    r["status"] = status_of(r["credit"])


def _never(rows: list[dict], fields: dict) -> list[dict]:
    """Python's last word on the rows: each counted part naming what Robin never claims (NEVER_CLAIMED) at 0,
    its row combined again. It runs after the evidence check, which is asked what it always was (§2.4)."""
    for r, row in zip(rows, fields["requirements"]):
        if any(x["never_claimed"] for x in r["parts"]):
            for x in r["parts"]:
                if x["never_claimed"]:
                    x["read_credit"], x["credit"] = x["credit"], 0   # read_credit: what the check is asked on
            _recombine(r, parts_of(row)[0])
            if "parts" not in row:
                r.update({k: r["parts"][0][k] for k in V2_KEYS})
    return rows


def scoring(fields: dict, *, title: str, jd: str, facts: dict[str, str],
            rulings: list[dict] | None = None, projects: dict[str, str] | None = None) -> dict:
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
    unruled. A stored ruling with no part reads as part 1. Each row then also
    holds first_credit, each part first_credit, asked, ruling and unruled, and
    the result first_score."""
    rows = [_row(n, row, title=title, jd=jd, facts=facts, projects=projects)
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
        if "parts" not in row:
            r.update({k: r["parts"][0][k] for k in V2_KEYS + V2_CHECK_KEYS})
    rows = _never(rows, fields)
    return {"rows": rows, **_total(fields, rows), "scored_rows": sum(r["scored"] for r in rows),
            "first_score": first["score"]}


def _total(fields: dict, rows: list[dict]) -> dict:
    """required_fit, preferred_fit, fit and score from each row's credit (§2.4's score block). With no
    scored row nothing counts, so there is no fit: fit and score are None, never 0 (Robin, Nov 12)."""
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
    when the posting was triaged, so a ledger edit since changes nothing (§2.4).
    Read from each part, and from a row stored before step 5f."""
    facts = {}
    for row in (scoring_ or {}).get("rows", []):
        facts.update(row.get("facts") or {})
        for part in row.get("parts") or []:
            facts.update(part.get("facts") or {})
    return facts


def kept_projects(scoring_: dict) -> dict[str, str]:
    """Every fact id triage_scoring kept with its project's id, as kept_facts keeps its text."""
    projects = {}
    for row in (scoring_ or {}).get("rows", []):
        projects.update(row.get("projects") or {})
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
            body = m[2].removesuffix(" (not on the résumé)")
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
    """Why one counted part lost credit (§5's reasons), with to for a part the check lowered:
    unverified when its row's quote isn't in the posting, not_in_item when its own isn't in its row."""
    lowered = x.get("ruling") is not None and x["credit"] < x["first_credit"]
    reason = ("unverified" if not row_found else "not_in_item" if not x["quote_found"]
              else "never_claimed" if x.get("never_claimed") and part["status"] != "missing"
              else "no_citation" if x["no_evidence"] and not part["evidence"]
              else "no_evidence" if x["no_evidence"] else "lowered" if lowered else part["status"])
    return {"reason": reason, **({"to": x["ruling"]} if reason == "lowered" else {})}


def score_account(fields: dict, scored: dict) -> dict | None:
    """Where a stored v2 or v3 score lost points, for the console (§5, §6);
    None for a reply with no requirement rows. losses: every scored row below
    full credit, required rows first and heaviest first within each. status is
    the row's status as triage's counted parts give it, before Python's checks
    and the check. A row whose own quote isn't in the posting takes unverified,
    however many parts it has. Otherwise a row with one counted part takes that
    part's reason: not_in_item (its quote isn't in its row), no_citation (a met
    or partial part citing nothing), no_evidence (its cited evidence didn't
    check out), lowered (the evidence check lowered it from its status, `to`
    its ruling), missing or partial; a row with several takes its shown
    status (met, partial or missing). A row with parts (step 5f) also lists
    each counted part below full credit, {p, text, status, reason, to?}, with
    the same reasons. deductions: the seniority penalty
    when it applied, its points from WEIGHTS. before_check: the score before the
    evidence check, when the check changed it. to_check: every eligibility part
    not met, {n, p, text, section, status}, its text and status the part's,
    which no score counts; a v2 eligibility row is its one part. no_scored:
    true when no row counts toward the score, so there is no fit and the
    console says so instead of "Nothing: every scored row is fully met."
    (Robin, Nov 12)."""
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
        if "parts" in row:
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
    order: what eligibility_to_check and to_check read, whatever the row's kind.
    A v2 eligibility row is its one part (§2.4)."""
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
    """A model skip's line when the reply has no rationale, the brief wording's (#133, §2.4): what code knows, the model's
    verdict and its reading of the role."""
    about = " ".join(str(fields.get("actually_about") or "").split()).rstrip(".")
    return f"Skip: the model's own verdict; it reads the role as {about}." if about else "Skip: the model's own verdict."


def decide(fields: dict, scored: dict) -> dict:
    """Python's verdict, by the score block's verdict line (§2.4, v3.1), as
    {verdict, reason, line}: a skip for a different discipline or not a role
    (reason discipline), or for the model's own skip, which vetoes (model);
    else a consider when no row is scored, since there is no fit (no_scored,
    Robin, Nov 12); else a skip for a score under the line (score); else a consider when
    a required scored row of weight 4 or 5 is not met, its shown status, the
    preferred scored rows standing in when no required row is scored (key_row);
    else an apply (met). line is the one sentence the console shows. The model's
    apply or consider never changes the verdict; only its skip does. score is
    the fit, and the lines say so; a model skip's line is the model's rationale."""
    v = WEIGHTS["verdict"]
    if fields["discipline"] in DISCIPLINE_LINES:
        return {"verdict": "skip", "reason": "discipline", "line": DISCIPLINE_LINES[fields["discipline"]]}
    if fields["verdict"] == "skip":                  # the model's skip vetoes: a fixed-term or a missing-degree
        return {"verdict": "skip", "reason": "model",  # role with a plain title has no other signal
                "line": fields.get("rationale") or model_skip_line(fields)}   # the brief wording has none (#133)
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
    None until it is triaged; the rationale for a gate-1 decision, a reply with
    no requirement rows or stored rows too old to read; otherwise Python's line,
    or the rationale where that line would contradict the stored verdict: a
    reply from before v3.1, whose verdict was the model's, or a recomputed
    verdict above the stored one. A lower one is a check's lowered reading on a
    posting that kept its verdict, flagged, and its line stands."""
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
    """Python's own flags, after the model's: yoe_above_N, export_risk_*,
    export_quote_unverified when a risk's quote isn't in the posting (the risk
    is left as given), then with the scoring, requirement_unverified (a counted
    part of a scored row whose quote, or its row's, isn't found),
    met_without_evidence, no_scored_requirements, eligibility_to_check (an
    eligibility part not met in a required row, such as a clearance, whatever
    the row's kind; one in a preferred row raises nothing), check_incomplete (an asked part the evidence check gave
    no ruling), verdict_score_mismatch, read against the verdict stored (Python's
    unless given), and check_lowered_verdict when lowered.
    None moves the verdict, the score or the state (§2.4)."""
    flags = []
    years = [int(n) for n in YEARS.findall(f"{title}\n{jd}")]
    if years and max(years) > threshold:
        flags.append(f"yoe_above_{max(years)}")
    if fields["export_risk"] != "none":
        flags.append(f"export_risk_{fields['export_risk']}")
        if not quoted(fields["export_quote"], title=title, jd=jd):
            flags.append("export_quote_unverified")
    if scored is not None:
        if any(x["unverified"] and x["counted"] for r in scored["rows"] for x in r["parts"]):   # nothing else can cost
            flags.append("requirement_unverified")
        if any(x["no_evidence"] for r in scored["rows"] for x in r["parts"]):
            flags.append("met_without_evidence")
        if not scored["scored_rows"]:
            flags.append("no_scored_requirements")
        if any(row["section"] == "required" and part["status"] != "met"
               for _, row, _, part in eligibility_parts(fields, scored)):
            flags.append(ELIGIBILITY_FLAG)           # a clearance or a residence required: unscored, flagged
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


def expectation_misses(fields: dict, expect: dict, *, title: str, jd: str, block: str) -> list[str]:
    """Where a triage reply differs from an eval case's expect (§3, step 5f):
    its verdict, Python's from the case's own block (§2.4, v3.1), its row count, and each expected item, found as the first row
    whose text holds it, both normalized, that no earlier item took (so a row
    merging two items meets only one), with its weight, shown status (after
    Python's checks, from the case's own block), section and kind. One line each."""
    misses = []
    rows = fields["requirements"]
    scored = scoring(fields, title=title, jd=jd, facts=printed_facts(block), projects=project_ids(block))
    verdict = decide(fields, scored)["verdict"]       # Python's verdict, the one that decides (§2.4)
    if "verdict" in expect and verdict != expect["verdict"]:
        model = f" (the model's {fields['verdict']})" if fields["verdict"] != verdict else ""
        misses.append(f"verdict {verdict}{model}, expected {expect['verdict']}")
    if "rows" in expect and len(rows) != expect["rows"]:
        misses.append(f"{len(rows)} rows, expected {expect['rows']}")
    taken = set()                                    # a row matches at most one expected item, in order
    for item in expect.get("items", []):
        start = normalized(item["text"])
        found = next(((r, row) for r, row in zip(scored["rows"], rows)
                      if r["n"] not in taken and start in normalized(row["text"])), None)
        if found is None:
            merged = any(start in normalized(row["text"]) for row in rows)   # only a row an earlier item took
            misses.append(f"no row holds {item['text']!r}" + (" apart from one an earlier item took" if merged else ""))
            continue
        r, row = found
        taken.add(r["n"])
        got = {"weight": row["weight"], "status": r["status"], "section": row["section"], "kind": row["kind"]}
        misses += [f"{item['text']!r}: {key} {got[key]}, expected {item[key]}"
                   for key in ("weight", "status", "section", "kind") if key in item and got[key] != item[key]]
    return misses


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
    """The projects in config/claims.yaml, read on every call; the parse is
    reused while the text is unchanged, as llm.policy reuses its own."""
    text = CLAIMS_PATH.read_text(encoding="utf-8")
    if text not in _CLAIMS:
        _CLAIMS.clear()
        _CLAIMS[text] = llm.load_yaml(text)["projects"]
    return _CLAIMS[text]


INVENTORY_LINE = re.compile(r"(\*\*Not in the inventory:\*\*)(.*?)(?=\n\s*\n|\Z)", re.S)
FAMILIAR_LINE = re.compile(r"(\*\*Working familiarity:\*\*)(.*?)(?=\n\s*\n|\Z)", re.S)


def candidate_text() -> str:
    """config/candidate.md as triage reads it: its "Not in the inventory" and "Working familiarity" lines with the
    claims ledger's skills block applied, the block winning (record.skills_lists, Robin, Nov 8), as the tailor reads them;
    a line the block doesn't change is kept as written. candidate.md itself is never edited."""
    text = CANDIDATE_PATH.read_text(encoding="utf-8")
    if not (INVENTORY_LINE.search(text) or FAMILIAR_LINE.search(text)):   # triage never required them: nothing to apply
        return text
    inventory = ledger.not_in_inventory(str(CANDIDATE_PATH)) if INVENTORY_LINE.search(text) else []
    familiar = ledger.working_familiarity(str(CANDIDATE_PATH)) if FAMILIAR_LINE.search(text) else []
    claims = llm.load_yaml(CLAIMS_PATH.read_text(encoding="utf-8")) or {}
    kept_inventory, kept_familiar, _ = record.skills_lists(inventory, familiar, claims)
    if kept_inventory != inventory:
        text = INVENTORY_LINE.sub(lambda m: m[1] + " " + ", ".join(kept_inventory) + ".", text, count=1)
    if kept_familiar != familiar and FAMILIAR_LINE.search(text):
        text = FAMILIAR_LINE.sub(lambda m: m[1] + " " + ", ".join(kept_familiar) + ".", text, count=1)
    return text


def candidate_block() -> str:
    """The candidate block (§2.4): config/candidate.md, then one line per page
    or interview project in the claims ledger with its employer, period, role
    and tech, and under each page project one line per fact that may reach a
    page (id, kind, text; never a fact whose own audience is hold or interview).
    An interview project stays its one line, and a hold or answer project is left out
    whole, so no held fact reaches the prompt. Any other audience, a project's
    or a fact's, or a project with no employer or role, raises: only a period
    or a tech list may be missing (§1)."""
    if FROZEN_BLOCK is not None:
        return FROZEN_BLOCK.read_text(encoding="utf-8")
    lines = []
    for p in _ledger_projects():
        if p.get("audience") not in AUDIENCES:
            raise ValueError(f"{CLAIMS_PATH}: project {p.get('id')!r} has audience {p.get('audience')!r},"
                             f" not page, interview, hold or answer (§1)")
        for f in p.get("facts") or []:
            if "audience" in f and f["audience"] not in FACT_AUDIENCES:
                raise ValueError(f"{CLAIMS_PATH}: fact {f.get('id')!r} of {p.get('id')!r} has audience"
                                 f" {f['audience']!r}, not page, interview, hold, answer or founding (§1, §2.4)")
        if p["audience"] in ("hold", "answer") or p.get("candidate_block", True) is False:   # founding and project-17:
            continue                                                             # tailored pages only, name to facts (§1)
        if missing := [k for k in ("employer", "role") if not p.get(k)]:
            raise ValueError(f"{CLAIMS_PATH}: project {p.get('id')!r} has no {' or '.join(missing)} (§1, §2.4)")
        line = f"- {p['id']}: " + " | ".join(str(p[k]) for k in ("employer", "period", "role") if p.get(k)) + "."
        if p.get("tech"):
            line += " Tech: " + ", ".join(p["tech"]) + "."
        if p["audience"] == "interview":
            line += " (not on the résumé)"
        lines.append(line)
        if p["audience"] == "page":
            lines += [f"  - {f['id']} ({f['kind']}): {f['text']}" for f in p.get("facts") or []
                      if f.get("audience") in (None, "page") and f.get("candidate_block", True) is not False]   # JA23: pages only (§1)
    return (candidate_text().rstrip("\n")
            + "\n\n" + PROJECTS_HEADER + "\n\n" + "\n".join(lines) + "\n")


def prompt_fields(conn: sqlite3.Connection, posting: dict) -> dict:
    """triage.md's fields for a posting (§2.4): a missing title, location or JD
    is an empty string, as in gate 1. A posting with no company parks (P5)."""
    if posting["company_id"] is None:
        raise NeedsInput("no_company")
    return {"candidate_block": candidate_block(),
            "company": db.get(conn, "company", posting["company_id"])["name"],
            "title": posting["title"] or "",
            "location": posting["location"] or "",
            "jd": posting["jd_text"] or ""}


def triage_posting(payload: dict, *, conn: sqlite3.Connection, job_id: int) -> dict:
    skip_gate_1 = payload.get("skip_gate_1", False)  # a false block, overridden from the console (§2.4, §5)
    if type(skip_gate_1) is not bool:
        raise TypeError(f"skip_gate_1 must be a JSON boolean, not {skip_gate_1!r} (§2.4)")
    posting = db.get(conn, "posting", payload["posting_id"])
    posting_id = posting["id"]
    if skip_gate_1 and unread_yc(posting):           # an override never triages an empty description (issue 180)
        posting = yc_described(conn, posting)
    if skip_gate_1 and unread_search(posting):       # nor a search platform's job's (issues 373, 390)
        posting = search_described(conn, posting)
    if db.unfilled(conn, posting):                           # a link whose page isn't read: nothing to triage (§5, issue 1705)
        return {"posting_id": posting_id, "skipped": "page not read"}
    if posting["state"] != "discovered":               # a re-run repeats nothing (P3), but its check still comes
        return {"posting_id": posting_id, "skipped": posting["state"], **successors(conn, posting_id, payload, job_id)}
    if (full := full_skipped(conn, posting_id, payload, job_id, rationale=True)) is not None:   # before any call (#983)
        return full
    title, jd = posting["title"] or "", posting["jd_text"] or ""
    if not skip_gate_1 and (decided := gate_1(title, jd, posting["location"] or "", company_name(conn, posting),
                                              own=own(posting))):
        db.update(conn, "posting", posting_id, gate_1_fields(conn, posting_id, decided))
        return {"posting_id": posting_id, "verdict": decided["verdict"], **decided["result"],
                **picked_next(conn, posting_id, payload, job_id, tailor=False)}
    read = deadline.at_triage(conn, posting, job_id, overridden=skip_gate_1)   # Jev, once, before Claude (§2.3, issue 1377)
    if read is not None and "archived" in read:        # a passed deadline under decide: archived, no Claude call
        with db.transaction(conn):
            if db.get(conn, "posting", posting_id)["triage_verdict"] is None:
                db.update(conn, "posting", posting_id, {"triage_rationale": read["archived"]["reason"]})
        return {"posting_id": posting_id, "skipped": deadline.TRIAGE_SKIP, "deadline": read["archived"],
                **picked_next(conn, posting_id, payload, job_id, tailor=False)}
    said = {"deadline_read": {"deadline": read.get("deadline"), **({"error": read["error"]} if "error" in read else {})}} \
        if read is not None else {}
    fields = prompt_fields(conn, posting)
    threshold = yoe_threshold()                        # read before the call: a bad knob wastes nothing
    switch = gate.title_read()                         # once, so a change in Settings while Jev answers waits for the next job
    jev = (jev_read(conn, posting, fields["company"], job_id, switch)
           if jev_asks(conn, posting, skip_gate_1, job_id, switch) else None)
    if jev is not None and switch == "report":   # what Jev would have skipped, kept and not acted on (#1696)
        jev["would"], jev["found"] = jev["found"], None
    if jev is not None and jev["found"] is not None:   # Jev rejects it: a gate 1 skip, no Claude call (§2.4, issue 528)
        return {**jev_skipped(conn, posting_id, payload, job_id, jev), **said}
    said |= {"jev": jev_held(conn, posting_id, job_id, jev)} if jev is not None else jev_back(conn, posting, job_id)
    if not unsure_place(conn, posting_id, said.get("jev"), job_id):          # the night's unsure ones done: no Haiku (issue 1698)
        return {**unsure_held(conn, posting_id, payload, job_id), **said}
    if (read := described_read(conn, posting, said.get("jev"), job_id)) is not None:   # Haiku, before Claude (issue 1697)
        if read["skip"] is not None:
            return {**read_skipped(conn, posting_id, payload, job_id, said["jev"], read), **said}
        said["read"] = {k: v for k, v in read.items() if k != "skip"}
    if not unsure_place(conn, posting_id, said.get("jev"), job_id, take=True):   # others took the last ones meanwhile
        return {**unsure_held(conn, posting_id, payload, job_id), **said}
    block = fields["candidate_block"]
    reply = llm.call("triage", conn=conn, job_id=job_id, reply=TriageReply,
                     candidate_block=block, company=fields["company"],
                     title=fields["title"], location=fields["location"], jd=fields["jd"])
    got = reply.fields
    scored = judged(got, scoring(got, title=title, jd=jd, facts=printed_facts(block), projects=project_ids(block)))
    verdict = scored["verdict"]["verdict"]           # Python's; the model's stays in triage_fields (§2.4)
    flags = list(dict.fromkeys(got["flags"] + python_flags(got, title, jd, threshold, scored)))   # first of each kept
    rationale = (OVERRIDE if skip_gate_1 else "") + (got.get("rationale") or scored["verdict"]["line"])   # brief: Python's line (#133)
    columns = {"triage_verdict": verdict, "triage_score": scored["score"], "variant": got["variant"],
               "triage_flags": flags, "triage_rationale": rationale, "triage_fields": got,
               "triage_scoring": scored, "triage_block_hash": block_hash(block),
               "triage_model": reply.model, "triage_prompt_hash": reply.prompt_hash, **EVIDENCE_CLEARED}
    with db.transaction(conn):
        if db.get(conn, "posting", posting_id)["state"] == "discovered":   # it may have moved during the call
            columns["state"] = STATE[verdict]
        columns.update(list_columns(conn, posting_id, requirement_items(got)))
        db.update(conn, "posting", posting_id, {**columns, "triage_at": db.STAMP})
    return {"posting_id": posting_id, "verdict": verdict, "score": columns["triage_score"],
            "flags": flags, **said,
            **successors(conn, posting_id, payload, job_id)}


COMPANY_FULL_LINE = "Company full: {company} has no place left ({places} held or waiting for its pick), so it wasn't triaged."


def full_skipped(conn: sqlite3.Connection, posting_id: int, payload: dict, job_id: int, *,
                 rationale: bool = False) -> dict | None:
    """A posting whose company is already full, archived before any call (§2.5, A full company; issue 983): when the
    posting is untriaged or triaged, with no sent application, and its company already holds
    policy.max_applications_per_company places without it (db.company_full: never one you added or brought back), it is
    archived (db.archive_posting) in one transaction, read under the write lock, with `rationale` the row's words
    (COMPANY_FULL_LINE) on an untriaged posting, and the job ends `skipped: "company full"`; then the company's pick, as
    after a gate 1 skip (picked_next, tailor false), since another triage of the company may have waited for this one.
    None when the company still has a place."""
    pol = llm.policy()
    with db.transaction(conn):
        posting = db.get(conn, "posting", posting_id)
        if (posting["archived_at"] is not None or posting["state"] not in ("discovered", "triaged")
                or db.sent_application(conn, posting_id) or not db.company_full(conn, posting, pol)):
            return None
        places = db.company_places(conn, posting["company_id"], pol, besides=posting_id)
        db.archive_posting(conn, posting_id)
        if rationale and posting["triage_verdict"] is None:
            db.update(conn, "posting", posting_id, {"triage_rationale": COMPANY_FULL_LINE.format(
                company=company_name(conn, posting), places=places)})
    return {"posting_id": posting_id, "skipped": db.COMPANY_FULL,
            "company_full": {"company_id": posting["company_id"], "places": places},
            **picked_next(conn, posting_id, payload, job_id, tailor=False)}


def full_swept(conn: sqlite3.Connection, posting_id: int) -> dict:
    """Stop when full (§2.5, A full company; issue 1028): after each triage or check of a company, not only its last, once
    the company holds policy.max_applications_per_company places (db.company_places: open applications, selected
    postings, triaged apply and consider postings waiting for the pick, the posting itself included), each of its other
    untriaged postings that counts toward its night (db.full_untriaged: never yours or brought back, none whose triage
    is running) is archived with no call, its queued triages dismissed (db.archive_posting), and COMPANY_FULL_LINE in
    its `triage_rationale`, in one transaction under the write lock. {} when none is, else `company_full`, {company_id,
    places, archived}, for the job's result."""
    pol = llm.policy()
    with db.transaction(conn):
        posting = db.get(conn, "posting", posting_id)
        company_id = posting["company_id"]
        if company_id is None or not db.company_full(
                conn, {"id": None, "company_id": company_id, "source": None, "kept_at": None}, pol):
            return {}
        places = db.company_places(conn, company_id, pol)
        archived = db.full_untriaged(conn, company_id, besides=posting_id)
        line = COMPANY_FULL_LINE.format(company=company_name(conn, posting), places=places)
        for other in archived:
            db.archive_posting(conn, other)
            db.update(conn, "posting", other, {"triage_rationale": line})
    return {"company_full": {"company_id": company_id, "places": places, "archived": archived}} if archived else {}


def jev_asks(conn: sqlite3.Connection, posting: dict, skip_gate_1: bool, job_id: int, switch: str) -> bool:
    """Does this triage ask Jev first (§2.4, Jev before triage; issues 528 and 1696)? Under policy.title_read `report` or
    `decide` (`switch`, as the job read it), yes, one he brought back included, whose reads are only his to look at; under `off`, as
    policy.jev_before_triage says, and never for one brought back (kept_at). Under any, not for a posting you overrode
    (skip_gate_1), and not on the run that takes a batch's reply: Jev kept the posting on the run that sent the request,
    and asking again could throw away a reply already paid for (db.batch_held)."""
    asked = switch != "off" or (llm.jev_before_triage() and posting.get("kept_at") is None)
    return asked and not skip_gate_1 and not db.batch_held(conn, job_id)


def jev_read(conn: sqlite3.Connection, posting: dict, company: str, job_id: int, switch: str) -> dict:
    """Jev before triage (§2.4, issues 528 and 551): one jev_gate call on the posting's state (gate.state), every block
    of the first call asked, read at gate.FLOOR (gate.read); then, only when it rejects nothing, a second call on the
    description alone (gate.description_state), the blocks that name `description` asked, none when the description
    is empty. {state, answers, found, model, prompt_hash, description}: `answers` both calls', `found` the block that
    rejects it, or None when Jev keeps it, never a block that reads the title or the description for his own posting
    (own; issues 1682 and 1696), `description` {read, cut, length} once the first call kept it. A failed call
    raises, as any call does, and decides nothing (§2.1). A broken registry (gate.problems(), a hand edit after the lane
    started) raises before the first call, so nothing is paid or skipped (issue 599).

    Under policy.title_read `report` or `decide` (`switch`, as the job read it; issue 1696) the first call is the posting's title read: kept in
    `posting.title_read` as soon as it answers, so a retry never pays for it twice, and not asked while the kept one
    stands (db.title_read_current). The second reading takes both calls' answers together, so a description block whose
    `with` reads the title can fire, and `unsure` is the id of the block the title is unsure of (gate.lean), None when
    it is sure, skipped or his own. Under `off` nothing of this is kept or read, and the second call's answers are read
    alone, as before."""
    if found := gate.problems():
        raise ValueError(f"{gate.PROMPT}.md breaks its grammar, so Jev is not asked: {'; '.join(found)}")
    state = gate.state(posting, company)
    first, second = gate.calls()
    his, keeping = own(posting), switch != "off"
    blocks = [b for b in gate.categories() if b["id"] in first]

    def leans(answers, state, found) -> str | None:  # never his own, never a posting a block rejected
        block = None if his or found is not None else gate.lean(answers, state)
        return block["id"] if block is not None else None

    if keeping and db.title_read_current(posting, blocks):
        kept = posting["title_read"]
        found = gate.read(kept["answers"], state, own=his)
    else:
        got = llm.decide(gate.PROMPT, conn=conn, job_id=job_id, model=llm.JEV_MODEL, state=state, questions=first)
        found = gate.read(got.answers, state, own=his)
        kept = {"answers": dict(got.answers), "model": got.model, "prompt_hash": got.prompt_hash}
        if keeping:                                  # written before the second call, which may fail
            kept |= {"hashes": {b["id"]: b["hash"] for b in blocks}, "unsure": leans(got.answers, state, found),
                     "at": db.now(conn)}
            db.update(conn, "posting", posting["id"], {"title_read": kept})
    out = {"state": state, "answers": dict(kept["answers"]), "found": found, "model": kept["model"],
           "prompt_hash": kept["prompt_hash"]}
    if out["found"] is None and second:
        described, out["description"] = gate.description_state(posting)
        if described is not None:
            more = llm.decide(gate.PROMPT, conn=conn, job_id=job_id, model=llm.JEV_MODEL, state=described, questions=second)
            out["answers"].update(more.answers)
            out |= {"model": more.model, "prompt_hash": more.prompt_hash}   # this run's call, when the title's was kept
            if keeping:
                state = {**state, **described}
            out["found"] = gate.read(out["answers"] if keeping else more.answers, state if keeping else described, own=his)
    if keeping:
        out["unsure"] = leans(out["answers"], state, out["found"])
        if out["unsure"] != kept["unsure"]:
            db.update(conn, "posting", posting["id"], {"title_read": {**kept, "unsure": out["unsure"]}})
    return out


def jev_kept(jev: dict) -> dict:
    """What a triage's result keeps of Jev's reading (§2.4, issues 528 and 551): the model, the prompt's hash, every
    answer of both calls, and whether the description was read, cut, and its cleaned length; under policy.title_read
    `report` or `decide` the block the title is unsure of too, and under `report` the skip Jev would have made, `would`,
    None when none (issue 1696)."""
    return {"model": jev["model"], "prompt_hash": jev["prompt_hash"], "answers": jev["answers"],
            **{k: jev[k] for k in ("description", "unsure", "would") if k in jev}}


def jev_held(conn: sqlite3.Connection, posting_id: int, job_id: int, jev: dict) -> dict:
    """jev_kept's record for this job's result, written first on the posting's title read as `run`, {job_id, jev}, under
    policy.title_read `report` or `decide` (§1, §2.4; issue 1696): a Claude call that waits for a batch ends this run with
    no result, and the run that takes the reply never asks Jev, so jev_back gives it the record from there."""
    kept = jev_kept(jev)
    if "unsure" in jev:                              # jev_read wrote the title read on this run, or found it standing
        read = db.get(conn, "posting", posting_id)["title_read"]
        ran = read.get("run") or {}                  # a retry keeps the place its job took (unsure_place, issue 1698)
        placed = {"placed": True} if ran.get("job_id") == job_id and ran.get("placed") else {}
        db.update(conn, "posting", posting_id, {"title_read": {**read, "run": {"job_id": job_id, "jev": kept, **placed}}})
    return kept


def jev_back(conn: sqlite3.Connection, posting: dict, job_id: int) -> dict:
    """{jev: the record} on the run that takes a batch's reply (db.batch_held), which asks Jev nothing, when an earlier
    run of this same job left one (jev_held). {} otherwise, another job's record included, and a retry with no batch
    request once policy.title_read is `off`: an old record never asks Haiku, skips or holds there (issue 1787)."""
    run = (posting["title_read"] or {}).get("run") or {}
    return {"jev": run["jev"]} if run and run["job_id"] == job_id and db.batch_held(conn, job_id) else {}


UNSURE_CAP = db.UNSURE_CAP                           # `held` on the result of a job the night's cap ended (issue 1698)


def unsure_place(conn: sqlite3.Connection, posting_id: int, jev: dict | None, job_id: int, *, take: bool = False) -> bool:
    """May this triage go on to its paid reads (§2.4, Unsure titles; issue 1698)? Yes, unless the title is unsure and
    policy.jev_unsure_per_night unsure postings already have the night's places (db.unsure_triaged). Asked before Haiku's
    read, which costs nothing of the cap, and again before the Claude call with `take`, which counts and takes the place
    under one write lock (`placed` on the title read's `run`), so triage slots running at once, or a night's jobs all
    waiting for one batch, never pass the cap together. A job that has its place keeps it on every later run, and one
    whose read a batch already answered or was sent goes on to use it. `jev` is what the job's result keeps of Jev: a
    record that holds `would` was made on report, which decides nothing, so the cap holds under `decide` alone."""
    if jev is None or jev.get("unsure") is None or "would" in jev:
        return True
    if not take and db.batch_held(conn, job_id):
        return True
    with db.transaction(conn):
        read = db.get(conn, "posting", posting_id)["title_read"]
        if read["run"].get("placed"):                # this job's own: jev_held wrote `run` for it, or jev_back found it
            return True
        if db.unsure_triaged(conn, db.triage_day(conn)) >= llm.unsure_per_night():
            return False
        if take:
            db.update(conn, "posting", posting_id, {"title_read": {**read, "run": {**read["run"], "placed": True}}})
    return True


def unsure_held(conn: sqlite3.Connection, posting_id: int, payload: dict, job_id: int) -> dict:
    """The end of a triage the night's unsure cap stopped (unsure_place): the posting stays `discovered`, with no
    verdict, for a later night, and the company's pick runs as after a skip, since it may have waited for this job. One
    being triaged again (db.tonight_triage, cli retriage) still has its old verdict, which the night's run and Triage all
    pass over (db.UNTRIAGED_SQL), so its old triage is cleared, as api.bring_back clears one (issue 1787)."""
    with db.transaction(conn):
        posting = db.get(conn, "posting", posting_id)
        if posting["state"] == "discovered" and posting["triage_verdict"] is not None:
            db.update(conn, "posting", posting_id, {**CLEARED, "triage_verdict": None, "triage_rationale": None,
                                                    "triage_at": None})
    return {"posting_id": posting_id, "held": UNSURE_CAP, **picked_next(conn, posting_id, payload, job_id, tailor=False)}


def jev_skipped(conn: sqlite3.Connection, posting_id: int, payload: dict, job_id: int, jev: dict) -> dict:
    """A posting Jev rejects, skipped as gate 1 skips one (§2.4, issue 528): gate_1_fields with gate.reason's
    rationale, triage_model NULL, so the console, Override and the counts read it as gate 1's, and the row naming the
    call that decided it under triage_fields.jev (model, prompt hash, block, rule, values), which none of them reads;
    written only while the posting is still discovered, read under the write lock, since it may have moved during the
    call. Then the company's pick, as after a gate 1 skip (picked_next, tailor false). The result names the block, the
    values, the model and the prompt's hash, with every answer."""
    found = jev["found"]
    decided = {"model": jev["model"], "prompt_hash": jev["prompt_hash"],
               **{k: found[k] for k in ("block", "rule", "value", "unless_value", "with_value")},
               **({"description": jev["description"]} if "description" in jev else {})}
    return {**_skip_written(conn, posting_id, payload, job_id, gate.reason(found, jev["state"]), {"jev": decided}),
            "jev": {**jev_kept(jev), **decided}}


def _skip_written(conn: sqlite3.Connection, posting_id: int, payload: dict, job_id: int, rationale: str,
                  fields: dict) -> dict:
    """A read's skip written as gate 1 writes one, `fields` its triage_fields, only while the posting is still
    discovered, then the company's pick; one that moved during the call is left as it is, as a re-run leaves it. The
    job's result, less what the read itself says."""
    with db.transaction(conn):
        state = db.get(conn, "posting", posting_id)["state"]
        if state == "discovered":
            db.update(conn, "posting", posting_id, {**gate_1_fields(conn, posting_id, {
                "verdict": "skip", "rationale": rationale}), "triage_fields": fields})
    if state != "discovered":
        return {"posting_id": posting_id, "skipped": state, **successors(conn, posting_id, payload, job_id)}
    return {"posting_id": posting_id, "verdict": "skip", **picked_next(conn, posting_id, payload, job_id, tailor=False)}


def described_read(conn: sqlite3.Connection, posting: dict, jev: dict | None, job_id: int) -> dict | None:
    """Haiku's read of the description after Jev's of the title (posting_read.at_triage; §2.4, issue 1697), or None with
    no call. `jev` is what the job's result keeps of Jev, asked on this run or on the run that sent a batch's request
    (jev_back), so the run that takes a reply asks the same thing and its paid read is used. None without it (an
    override, or Jev never asked), under policy.title_read `off`, whose record names no `unsure`, and where Jev would
    have skipped the posting under `report`: under `decide` nothing would be read there. A record that holds `would` was
    made on report, so its read only reports, whatever the setting says since: the skip moves from `skip` to `would`."""
    if jev is None or "unsure" not in jev or jev.get("would") is not None:
        return None
    read = posting_read.at_triage(conn, posting, jev, job_id)
    if read is not None and "would" in jev:
        read = {**read, "skip": None, "would": read.get("would") or read["skip"]}
    return read


def read_skipped(conn: sqlite3.Connection, posting_id: int, payload: dict, job_id: int, jev: dict, read: dict) -> dict:
    """A posting the description read rejects, skipped as Jev's skip is (_skip_written; §2.4, issue 1697): the rationale
    posting_read.reason's, gate 1's words for the rule and the sentence it rests on, so the console, Override and
    the counts read it as gate 1's. triage_fields.read names the call that decided it (model, prompt hash, part, block,
    rule, answer, quotes, Haiku's reasoning), and triage_fields.jev the title's answer it completes. The result's `read`
    is the whole checked reply with the skip."""
    skip = read["skip"]
    title = {"model": jev["model"], "prompt_hash": jev["prompt_hash"], "block": skip["block"], "value": skip["value"]}
    return {**_skip_written(conn, posting_id, payload, job_id, posting_read.reason(skip),
                            {"jev": title, "read": {"model": read["model"], "prompt_hash": read["prompt_hash"], **skip}}),
            "read": {**{k: v for k, v in read.items() if k != "skip"}, **skip}}


YC_UNREAD = "yc_page_unread"                         # an override's YC job page that couldn't be read (issue 180)


def unread_yc(posting: dict) -> bool:
    """A YC job stored with no description (§2.3, The ycombinator board): one gate 1 skipped on its title or location,
    whose page was never read; `discovered` once overridden, or back at its gate 1 state after a read that failed."""
    found = ats.recognize(posting["url"] or "")
    return (found is not None and found[0] == "ycombinator" and found[2] is not None
            and not (posting["jd_text"] or "").strip()
            and (posting["state"] == "discovered" or (posting["state"] == "rejected" and db.gate_1_decided(posting))))


EIGHTFOLD_UNREAD = "eightfold_details_unread"         # an override's search-site job whose details couldn't be read (issue 373)


def unread_search(posting: dict) -> bool:
    """A search platform's job stored with no description (§2.3, Search boards; issues 373 and 390): one gate 1 skipped
    on its title or location, whose details were never read; `discovered` once overridden, or back at its gate 1 state
    after a read that failed."""
    found = ats.recognize(posting["url"] or "")
    return (found is not None and found[0] in ats.PLATFORMS and found[2] is not None
            and not (posting["jd_text"] or "").strip()
            and (posting["state"] == "discovered" or (posting["state"] == "rejected" and db.gate_1_decided(posting))))


def search_described(conn: sqlite3.Connection, posting: dict) -> dict:
    """An overridden search platform's job's details read before its triage, as a YC job's page is (issues 373 and 390;
    §2.4, Overriding a false block), at the site's pace: the description stored on the posting, which is `discovered` again, and the
    posting returned. Details that can't be read (a failure, a 404, no description, a second 429) park the job
    EIGHTFOLD_UNREAD with the reason in `detail.why` and set the posting back to `rejected`, its gate 1 verdict kept, so
    no paid call runs on an empty description; answering the job reads them again."""
    from jobagent.agents import discover               # discover imports this module

    kind, host, job_id = ats.recognize(posting["url"])
    try:
        with ats.client() as client:
            jd, jd_html = ats.PLATFORMS[kind].describe(client, discover.search_site(conn, kind, host, client=client), job_id)
    except ats.BoardError as e:
        with db.transaction(conn):
            db.update(conn, "posting", posting["id"], {"state": "rejected"})
        raise NeedsInput(EIGHTFOLD_UNREAD, detail={"why": f"its details couldn't be read: {e}"}) from e
    with db.transaction(conn):
        db.update(conn, "posting", posting["id"], {"jd_text": jd, "jd_html": jd_html, "jd_fetched_at": db.now(conn),
                                                   "state": "discovered"})
    return db.get(conn, "posting", posting["id"])


def yc_described(conn: sqlite3.Connection, posting: dict) -> dict:
    """An overridden YC job's own page read before its triage (issue 180, Robin's answer, Nov 19; §2.4, Overriding a
    false block), through the YC reader, its pace and its refusals: the description stored on the posting, which is
    `discovered` again, and the posting returned. A 429 defers the job by its Retry-After; a page that can't be read
    (a failure, a 404, no description, a stop holding or one this read sets) parks the job YC_UNREAD with the reason in
    `detail.why` and sets the posting back to `rejected`, its gate 1 verdict kept, so no paid call runs on an empty
    description; answering the job reads the page again."""
    from jobagent.agents import poll                   # poll imports this module
    from jobagent.ats import ycombinator

    def unread(why: str, **detail):
        with db.transaction(conn):
            db.update(conn, "posting", posting["id"], {"state": "rejected"})
        raise NeedsInput(YC_UNREAD, detail={"why": why, **detail})

    if (stop := db.yc_stopped(conn)) is not None:
        unread(f"{stop['why']}, so YC pages aren't read until the next poll", stop=stop)
    if (until := db.yc_limited(conn)) is not None:     # a 429's wait holds every YC read (§2.3)
        raise jobs.Defer(poll.YC_LIMITED, run_after=until)
    try:
        with ats.client() as client:
            jd, jd_html = ycombinator.describe(posting["url"], client=client)
    except ycombinator.Limited as e:
        raise jobs.Defer(poll.YC_LIMITED, run_after=poll.later(conn, e.retry_after)) from e
    except ycombinator.Blocked as e:
        unread(f"{e.why}, so YC pages aren't read until the next poll", yc_stop=e.stop())
    except ats.BoardError as e:
        unread(f"its page couldn't be read: {e}")
    with db.transaction(conn):
        db.update(conn, "posting", posting["id"], {"jd_text": jd, "jd_html": jd_html, "jd_fetched_at": db.now(conn),
                                                   "state": "discovered"})
    return db.get(conn, "posting", posting["id"])


def checks(conn: sqlite3.Connection, posting_id: int, *, chain: bool = False) -> dict:
    """{"enqueue": [check_evidence]} when the posting's check is still to come,
    from its state (db.unchecked), so a re-run after a crash still enqueues it;
    else {}. It inherits its parent's priority (§2.1, §2.4), and a chain job's
    check carries chain on (§2.1, The chain)."""
    found = db.unchecked(conn, posting_id=posting_id)
    marked = [{**p, db.CHAIN: True} if chain else p for p in found]
    return {"enqueue": [{"kind": "check_evidence", "payload": p} for p in marked]} if found else {}


def chained(payload: dict) -> bool:
    """Does this job carry the chain (§2.1, The chain)?"""
    return payload.get(db.CHAIN) is True


def tailor_next(conn: sqlite3.Connection, posting_id: int, payload: dict, job_id: int) -> dict:
    """For a chain job whose posting ends apply or consider with its check landed or none
    to come (db.chain_tailor): a triaged posting selected, set to queued, and {"enqueue":
    [tailor_resume]}; else {}. From state, so a re-run after the select enqueues it once
    (§2.1, The chain). A job you cancelled selects nothing: checked under the write lock (§2.1, Cancelling)."""
    if not chained(payload) or (found := db.chain_tailor(conn, posting_id, me=job_id)) is None:
        return {}
    with db.transaction(conn):
        jobs.stop_point(conn, job_id)
        prior = db.get(conn, "posting", posting_id)["state"]
        if prior == "triaged":
            db.update(conn, "posting", posting_id, {"state": "queued"})   # the chain selects it (§1)
    # What Cancel puts back (§2.1, Cancelling), only when this run moved the posting: a re-run after a crash finds it
    # already queued by its first run, records nothing, and Cancel falls back to the verdict (fix round 5 of #23).
    picked = {**found, db.PICKED_FROM: {"state": prior}} if prior == "triaged" else found
    return {"enqueue": [{"kind": "tailor_resume", "payload": picked}]}


def picked_next(conn: sqlite3.Connection, posting_id: int, payload: dict, job_id: int, *, tailor: bool = True) -> dict:
    """Where a triage or its check ends (§2.5, issue 230): once no other posting of the company has a triage or check
    to run (db.pick_waits), the company's places are picked (db.pick_places), in one transaction with the selects; when
    the pick archived a posting, the result's `pick` names {company_id, picked, archived}, so it can be traced. Each picked posting a chain triaged or checked
    (db.chain_picked; this job's own when `tailor` and it carries the chain) that db.chain_tailor allows, never one a
    tailor already ran for but this job's own, is selected (triaged to queued) and gets its tailor_resume (§2.1, The
    chain), whichever job ran the pick. While the pick waits, nothing is tailored: the company's last triage or check
    picks: the wait is read under the write lock, and a job that waits is marked so (db.mark_pick_waited), so with
    triage slots running at once exactly one of a company's last triages picks (issue 376). Before it, on every triage
    and check, a company already full has the rest of its untriaged postings archived (full_swept, issue 1028). A posting with no company
    has no places to pick: its chain tailors it as before (tailor_next). A job you
    cancelled while it ran picks nothing here: checked under the write lock (§2.1, Cancelling); its end picks instead
    (picked_at_end, issue 235)."""
    company_id = db.get(conn, "posting", posting_id)["company_id"]
    if company_id is None:
        return tailor_next(conn, posting_id, payload, job_id) if tailor else {}
    swept = full_swept(conn, posting_id)             # stop when full, after each triage or check (issue 1028)
    found, enqueue = _pick(conn, posting_id, company_id, payload, job_id, tailor=tailor, stop=True)
    if found is None:                                # another triage or check of the company picks (§2.5)
        return swept
    return {**swept, **({"pick": {"company_id": company_id, **found}} if found["archived"] else {}),
            **({"enqueue": enqueue} if enqueue else {})}


def picked_at_end(conn: sqlite3.Connection, job: dict) -> dict:
    """The company's pick when a triage_posting or check_evidence job fails for good or is cancelled (§2.1, The chain;
    §2.5; issue 235), inside the caller's transaction, as a gate 1 skip picks: tailor false for its own posting, any
    other picked posting a chain triaged or checked getting its tailor_resume. Only once no other job of the company
    will run (db.pick_waits). {} for any other kind, a posting with no company or none named; else `pick`, always, so
    the pick can be traced: {company_id, waits: true} when it waits, else {company_id, picked, archived, tailored},
    with the tailors in `enqueue`, which the caller enqueues as the job's successors."""
    payload = job["payload"] if isinstance(job["payload"], dict) else {}
    posting_id = payload.get("posting_id")
    if job["kind"] not in db.PICK_KINDS or type(posting_id) is not int:
        return {}
    row = conn.execute("SELECT company_id FROM posting WHERE id = ?", (posting_id,)).fetchone()
    if row is None or row["company_id"] is None:
        return {}
    company_id = row["company_id"]
    if db.pick_waits(conn, posting_id, company_id):
        return {"pick": {"company_id": company_id, "waits": True}}
    found, enqueue = _pick(conn, posting_id, company_id, payload, job["id"], tailor=False, stop=False)
    tailored = [item["payload"]["posting_id"] for item in enqueue]
    return {"pick": {"company_id": company_id, **found, "tailored": tailored}, **({"enqueue": enqueue} if enqueue else {})}


def _pick(conn: sqlite3.Connection, posting_id: int, company_id: int, payload: dict, job_id: int, *, tailor: bool,
          stop: bool) -> tuple[dict, list[dict]]:
    """The company's places picked and its chain postings selected, in one transaction (picked_next): (db.pick_places's
    {picked, archived}, the tailor_resume items). With `stop`, a job you cancelled raises Cancelled first, and then,
    in the same transaction, a pick that waits for another job of the company (db.pick_waits) marks this job and
    returns (None, []) (issue 376)."""
    pol = llm.policy()
    enqueue = []
    with db.transaction(conn):
        if stop:
            jobs.stop_point(conn, job_id)
            if db.pick_waits(conn, posting_id, company_id):
                db.mark_pick_waited(conn, job_id)
                return None, []
        found = db.pick_places(conn, company_id, pol)
        for picked in found["picked"]:
            if picked == posting_id:
                if not (tailor and chained(payload)):
                    continue
            elif not db.chain_picked(conn, picked) or db.latest_tailor(conn, picked) is not None:
                continue
            if (item := db.chain_tailor(conn, picked, me=job_id)) is None:
                continue
            prior = db.get(conn, "posting", picked)["state"]
            if prior == "triaged":
                db.update(conn, "posting", picked, {"state": "queued"})   # the chain selects it (§1)
            # What Cancel puts back, only when this run moved it (§2.1, Cancelling; fix round 5 of #23)
            enqueue.append({"kind": "tailor_resume",
                            "payload": {**item, db.PICKED_FROM: {"state": prior}} if prior == "triaged" else item})
    return found, enqueue


def successors(conn: sqlite3.Connection, posting_id: int, payload: dict, job_id: int) -> dict:
    """A triage's successors: its check when one is to come, and the company's pick waits for it; else the pick, and
    for a chain job a picked posting's tailor (picked_next, §2.1, §2.5). Stop when full sweeps once a triage (issue
    1028): here only on the check's path, since picked_next sweeps on its own (issue 1127, from #1039's review)."""
    if found := checks(conn, posting_id, chain=chained(payload)):
        return {**full_swept(conn, posting_id), **found}   # stop when full, after each triage (issue 1028)
    return picked_next(conn, posting_id, payload, job_id)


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


TAILORS = "_tailors"                                  # _check's own mark: the path that tailors its chain's posting


def check_evidence(payload: dict, *, conn: sqlite3.Connection, job_id: int) -> dict:
    """The evidence check (_check, §2.4), then the company's pick (picked_next, §2.5, issue 230), on every path: the
    check's own posting tailored where a chain check tailored it before."""
    if (full := full_skipped(conn, payload["posting_id"], payload, job_id)) is not None:   # before any call (#983)
        return full
    result = _check(payload, conn=conn, job_id=job_id)
    tailor = result.pop(TAILORS, False)
    return {**result, **picked_next(conn, payload["posting_id"], payload, job_id, tailor=tailor)}


def _check(payload: dict, *, conn: sqlite3.Connection, job_id: int) -> dict:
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
    longer in triaged, queued or tailored, ends skipped with no call (P3), and so
    does one with no part to rule (nothing_to_check, Robin, Nov 12), and, with
    policy.evidence_check false, one that would be asked (off, issue 150): triage's
    verdict, score and flags stand, evidence_at stays NULL, and the chain's tailor comes.
    A check whose request is already in a batch (db.batch_held) is finished with its
    reply and used, as with the knob on (fix round 1 of #160)."""
    posting_id = payload["posting_id"]
    posting = db.get(conn, "posting", posting_id)
    fields = posting["triage_fields"] or {}
    if posting["triage_at"] != payload["triage_at"]:
        return {"posting_id": posting_id, "skipped": "retriaged"}
    if posting["evidence_at"] is not None:            # a re-run after a crash: the chain's tailor still comes
        return {"posting_id": posting_id, "skipped": "checked", TAILORS: True}
    if (posting["triage_model"] is None or posting["triage_verdict"] not in CHECKED_VERDICTS
            or not fields.get("requirements")):
        return {"posting_id": posting_id, "skipped": "not_checkable"}
    if posting["state"] not in db.QUEUE_STATES:       # skipped, applied or expired since: unchecked, moved_on
        return {"posting_id": posting_id, "skipped": "moved_on"}
    title, jd = posting["title"] or "", posting["jd_text"] or ""
    facts = kept_facts(posting["triage_scoring"])      # the fact texts triage read, whatever the ledger says now
    kept = kept_projects(posting["triage_scoring"])
    first = scoring(fields, title=title, jd=jd, facts=facts, projects=kept)
    if not asked(first):                             # nothing to rule: no call (Robin, Nov 12)
        return {"posting_id": posting_id, "skipped": "nothing_to_check", TAILORS: True}
    if not llm.evidence_check() and not db.batch_held(conn, job_id):   # switched off: triage's reading stands (issue 150);
        return {"posting_id": posting_id, "skipped": db.CHECK_OFF,    # a request already in a batch is finished and used
                TAILORS: True}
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
            "flags": flags, TAILORS: True}
