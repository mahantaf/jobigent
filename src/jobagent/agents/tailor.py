"""
tailor_resume: generate, the four layers, revise, at most policy.tailor_passes
passes, the recruiter review on a page that passed them when policy.review_in_tailor
is on, then a PDF and a tailored posting, or a park with every failure or the
scorecard. revise_resume: passes with the fixes you ticked and their own review, and a
page that waits for you to choose it. tailor_answer: the form questions, an application's form read
by the filler's rules and its written answers and cover letter drafted in one call, checked in code
(Robin, Nov 12), then each passing draft read a second time, by Jev and the voice check, and its flagged free
sentences edited at most twice, every edit held in Python (issue 351); under policy.answer_writer topics, the topics
writer instead (issue 711, §2.6, The form questions: the topics writer), each passing draft then read by four
readers on Jev, rewritten once, edited at most twice or withdrawn (issue 712, §2.6, The form questions: the readers),
and its cover letter the story-bank writer's while policy.letter_writer is stories (issue 740, §2.6, The form
questions: the two writers in one form). Implements docs/architecture.md §2.6, with the
jobs' storage from §1 and §2.1, and the form reader of §2.7.

The model never writes LaTeX. It returns bullets by bank ID, each unchanged or
rewritten, and Python renders the .tex from the variant's exemplar, keeping
everything else about the page as the exemplar has it. Every check, and every
decision about what passes, is Python's.
"""

import fcntl
import hashlib
import itertools
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import traceback
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, ClassVar, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pypdf.errors import PyPdfError as PdfError

from jobagent import db, fields, jobs, llm, sections, stories
from jobagent.agents import review, tailor_skills, triage
from jobagent.verify import ai_tells, clarity, knockouts, ledger, pdf, plain, record, review_inputs, review_score, review_typed, scorecard, voice

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "config"                             # tests point this at a tiny ledger and bank of their own
OUT = ROOT / "out"
COMPILE_TIMEOUT = 180                                # seconds: a cold, throttled Mac that may fetch a package (§2.6)
ONLY_CACHED = False                                  # every compile from Tectonic's cache, never the network: the tests set it
TECTONIC_INSTALLED = Path.home() / ".local" / "bin" / "tectonic"   # the build guide's; launchd's PATH lacks it
VARIANTS = {"A": "cv-a-devtools", "B": "cv-b-aiapp", "C": "cv-c-backend", "D": "cv-d-quant", "E": "cv-e-research"}
REVIEW_PARK = "review_park"                          # a page whose review is under 60: the job's reason (§2.6)
STOP_CHARS = 1000                                    # how much of a stop's reason a pass records (§2.6)
EXPECTED_STOPS = (jobs.NeedsInput, jobs.Defer, llm.InvalidReply, ValidationError, subprocess.TimeoutExpired)   # with an API error (§2.6)
PAGE_FILES = (".pdf", ".tex", ".log")                # what a landed page is (§2.6)
FILES_GONE = "The page's files are gone. Run the job again."   # Accept anyway with a file gone: never a path (Robin, Nov 12)
REVISED_GONE = "The revised page's files are gone. Keep the current page."
MIN_PHRASES = 5                                      # the method's floor; fewer warns, and zero still passes (§2.6)
PAGES = pdf.PAGES                                    # every variant is two pages (§2.6)
ANCHOR = pdf.ANCHOR                                  # the role each variant prints whole on page 1 (§2.6)
HEADERS = review_inputs.ROLE_HEADERS                 # by page_role
TRAVEL = clarity.TRAVEL                              # left out of the public code: the working candidate's own material
BLOCK = re.compile(rf"\\({review_inputs.HEADERS})\s*\n\s*\\begin\{{cvbullets\}}(.*?)\\end\{{cvbullets\}}\n?", re.S)
SKILL = re.compile(r"\\cvskill\{([^}]*)\}\{([^}]*)\}")
ITEM_ID = re.compile(rf"%\s*({ledger.BULLET_ID})")
ESCAPES = {"\\": r"\textbackslash{}", "%": r"\%", "&": r"\&", "#": r"\#", "_": r"\_", "$": r"\$", "{": r"\{", "}": r"\}",
           "~": r"$\sim$", "^": r"\textasciicircum{}", "×": r"$\times$", "<": r"$<$", ">": r"$>$"}   # < and > as the bank sets them


class Bullet(BaseModel):
    id: str
    projects: list[str]
    rewrite: str | None = None                       # None: the bank's text, unchanged
    facts: list[str] = []                            # a rewrite's: the fact IDs in claims.yaml it states (§2.6)


class Sentence(BaseModel):
    text: str
    projects: list[str]


class SkillRow(BaseModel):
    label: str
    terms: list[str]


class Change(BaseModel):
    """One bullet the tailor added, dropped, swapped in or moved compared with the reply it revised, and why (§2.6)."""
    BRIEF: ClassVar[tuple] = ("why",)                 # left out of the brief wording: written after its answer (#133)
    bullet: str
    change: Literal["add", "drop", "swap", "move"]
    replaces: str | None = ""
    why: str


class TailorReply(BaseModel):
    """The tailor_resume prompt's reply (§2.6)."""
    variant: Literal["A", "B", "C", "D", "E"]
    bullets: list[Bullet]
    summary: list[Sentence]
    skills: list[SkillRow]
    phrases: list[str]
    changes: list[Change] = []                       # its only reasoning, once it revises a reply; never a layer failure (§2.6)
    summary_asked: Literal["yes", "no"] = "no"       # does Robin's change ask for a different summary? plan and variant pages (#47)


class PlanItem(BaseModel):
    """One requirement the page answers, with the bank bullets that best show it (§2.6, The plan; Robin, Nov 10)."""
    BRIEF: ClassVar[tuple] = ("why",)                 # left out of the brief wording: written after its answer (#133)
    requirement: str = ""                            # its ID in the posting's list, or empty where the text is quoted
    text: str
    bullets: list[str]
    why: str


class PlanReply(TailorReply):
    """tailor_resume's reply with policy.tailor_select plan: the plan, and the section order with its reason (§2.6)."""
    BRIEF: ClassVar[tuple] = ("order_reason",)        # left out of the brief wording: written after the order (#133)
    plan: list[PlanItem]
    order: list[str]
    order_reason: str
    change_refused: str = ""                         # why it can't follow Robin's change, in plain words; empty otherwise (issue #37)


class Spare(BaseModel):
    """A bullet the plan leaves off, with the requirement it answers (issue 2023)."""
    id: str
    requirement: str | None = ""                     # its ID in the posting's list, or the posting's own line quoted; a null
    #                                                  reads as empty, so it never fails the paid reply (issue 2048)


class SparePlanReply(PlanReply):
    """The plan's reply with policy.plan_spares (issue 2023): the spare bullets last, and no field code discards or
    prints itself (a rewrite and its facts, and the summary, with rewrites off). A reply of the old shape reads too."""
    summary: list[Sentence] = []
    spare: list[Spare] = []


class Number(BaseModel):
    value: str
    measures: str


class Ambiguity(BaseModel):
    phrase: str
    kind: Literal["parse", "detail"]
    readings: list[str]


class OutsiderReply(BaseModel):
    """The outsider_read prompt's reply (§2.6, layer 3)."""
    restatement: str
    what: str
    why: str
    result: str
    numbers: list[Number]
    unclear_terms: list[str]
    ambiguous: list[Ambiguity]


class Unsupported(BaseModel):
    source: Literal["text", "restatement"]
    kind: Literal["fact", "number", "role"]
    assertion: str
    nearest_fact: str | None = None


class JudgeReply(BaseModel):
    """The entailment_judge prompt's reply (§2.6, layer 4). Any entry fails."""
    unsupported: list[Unsupported]


class Takeaway(BaseModel):
    text: str
    line: str


class ReadSection(BaseModel):
    section: str
    takeaways: list[Takeaway] = Field(max_length=review_inputs.TAKEAWAYS)


class ReadTerm(BaseModel):
    term: str
    line: str
    stopped: bool


class ReadQuestion(BaseModel):
    question: str
    line: str


class PageReadReply(BaseModel):
    """The page_read prompt's reply (§2.6, layer 3): what a reader kept, at most three things a section."""
    sections: list[ReadSection]                      # one for the summary and one for each role: verify/page_read.check_sections
    terms: list[ReadTerm]
    questions: list[ReadQuestion]


class Misread(BaseModel):
    takeaway: str
    claim: str
    nearest_fact: str | None = None


class RewriteClaim(BaseModel):
    claim: str
    why: str = ""


class RewriteVerdict(BaseModel):
    id: str
    unsupported: list[RewriteClaim]


class RewriteJudgeReply(BaseModel):
    """The rewrite_judge prompt's reply (§2.6): what each After claims that its Before and facts don't."""
    rewrites: list[RewriteVerdict]


class PageJudgeReply(BaseModel):
    """The page_read_judge prompt's reply (§2.6, layer 3): the takeaways the facts don't support."""
    misreads: list[Misread]


@dataclass(frozen=True)
class Compiled:
    pdf: Path
    log: Path
    errors: list[str]                                # the failure lines; empty when it compiled


class Corpus:
    """What the checks read, once per run: the ledger, the bank, the exemplars."""

    def __init__(self, config: Path | None = None):
        self.config = Path(config or CONFIG)
        self.latex = self.config / "latex"
        self.ledger = llm.load_yaml((self.config / "claims.yaml").read_text(encoding="utf-8"))
        self.projects = {p["id"]: p for p in self.ledger["projects"]}
        self.bank = ledger.load_bank(str(self.latex / "bullets.tex"))
        self.bank_src = (self.latex / "bullets.tex").read_text(encoding="utf-8")
        self.held = set((self.ledger.get("meta") or {}).get("held_bullets") or [])
        self.founding = ledger.founding_bullets(self.ledger)   # never rewritten, and the omit list lets its words through (§2.6)
        self.excluded = ledger.founding_excluded(self.ledger)   # left out of the public code: the working candidate's own material
        self.exclusive = review_inputs.exclusive_pairs(self.ledger)   # so no review's fix brings in both (build 7.3)
        self.backers: dict[str, list[dict]] = {}
        for p in self.ledger["projects"]:
            for bid in p.get("exemplars", []):
                self.backers.setdefault(bid, []).append(p)
        self.pairs = clarity.pairs_of(self.ledger)
        self.selections = clarity.selections_of(self.ledger)
        self.versions = clarity.versions_of(self.ledger)
        self.entries = review_inputs.entries_of(self.ledger)   # bullet ID -> its Projects entry's header (§2.6)
        self.pinned = clarity.pinned_of(self.ledger)
        self.entry_pins = clarity.entry_pins_of(self.ledger)   # J7 second in Jobigent whenever it prints (rule R6, §2.6)
        self.vocabulary = clarity.vocabulary(self.ledger)
        self.standards = clarity.standards_of(self.ledger)   # never counted as technologies (meta.standards, issue 747)
        candidate = str(self.config / "candidate.md")
        # candidate.md's two lists with Robin's skills block applied, the block winning (Nov 8); candidate.md is never edited
        self.inventory, self.familiar, self.skills_moved = record.skills_lists(
            ledger.not_in_inventory(candidate), ledger.working_familiarity(candidate), self.ledger)
        self.checks = pdf.load_checks(self.config / "resume-checks.yaml")
        self.waivable = tuple(self.checks["waivable_never_say"])
        self.exemplars = {v: parse_exemplar((self.latex / f"{name}.tex").read_text(encoding="utf-8"))
                          for v, name in VARIANTS.items() if (self.latex / f"{name}.tex").is_file()}
        self.roles = review_inputs.role_lines(self.bank_src)
        self.tied_terms = tied_terms(self.exemplars)
        self._stories: dict | None = None

    def story_bank(self) -> dict:
        """config/stories.yaml, read once on first use, for the form questions (§2.7): `stories`, `reasons` and
        `closings` as stories.load returns them; `sentences`, each source (`story:<id>`, `reason:<id>`,
        `closing:<id>`) to its sentences as stories.split splits its text, whitespace made one; `projects`, each story
        source to its ledger projects; and `pairs`, the near-duplicate sentence pairs no answer uses both of."""
        if self._stories is None:
            path = self.config / "stories.yaml"
            told, reasons, closings = stories.load(path, self.ledger)
            sources = [("story", e) for e in told] + [("reason", e) for e in reasons] + [("closing", e) for e in closings]
            self._stories = {"stories": told, "reasons": reasons, "closings": closings,
                             "sentences": {f"{k}:{e['id']}": [stories.flat(x) for x in stories.split(e["text"])] for k, e in sources},
                             "projects": {f"story:{e['id']}": list(e["projects"]) for e in told},
                             "pairs": stories.pairs(path, told + reasons + closings)}
        return self._stories

    def pinned_for(self, variant: str | None) -> frozenset:
        """left out of the public code: the working candidate's own material"""
        return frozenset(self.pinned.get(variant or "", [])) | frozenset(self.entry_pins)

    def pins_of(self, reply: dict) -> frozenset:
        """The pins of the page a reply built: a variant page's (`pinned_for`), and on a plan page the entry pins only,

left out of the public code: the working candidate's own material
"""
        pins = frozenset(self.entry_pins) if "plan" in reply else self.pinned_for(reply.get("variant"))
        if reply.get("publications") == PUBLICATIONS_LINE:
            pins |= frozenset(b["id"] for b in reply.get("bullets") or [] if b.get("id") in PAPERS_LINES)
        return pins

    def page_projects(self):
        return [p for p in self.ledger["projects"] if p.get("audience") == "page"]

    def skill_terms(self) -> set[str]:
        """The skills rows' closed set, lowercased: a page project's tech, a term an exemplar
        prints or meta.skill_terms, never one candidate.md rules out or meta.never_in_skills (§2.6)."""
        meta = self.ledger.get("meta") or {}
        terms = {t for p in self.page_projects() for t in p.get("tech") or []} | set(meta.get("skill_terms") or [])
        terms |= {t for e in self.exemplars.values() for _, row in e["skills"] for t in row}
        never = self.skill_never()
        return {t.lower() for t in terms if record.tech_name(t) not in never}

    def skill_never(self) -> set[str]:
        """What never goes in a skills row, through record.tech_name: candidate.md's "not in the inventory" terms,

left out of the public code: the working candidate's own material
"""
        meta = self.ledger.get("meta") or {}
        listed = record.listed_skills(self.ledger)
        names = lambda t: [t, *(lambda s: [s["name"], *(s.get("aliases") or [])] if s else [])(listed.get(record.tech_name(t)))]
        return {record.tech_name(n) for t in self.familiar for n in names(t)} | \
            {record.tech_name(t) for t in [*self.inventory, *(meta.get("never_in_skills") or [])]}

    def allows_skill(self, term: str) -> bool:
        """A skills term in the closed set: its text, case aside, and its name through record.tech_name, so an
        exact-case term ("ReAct") lets no other in ("React", React.js's beginner alias) (§2.6)."""
        return term.lower() in self.skill_terms() and record.tech_name(term) not in self.skill_never()

    def skill_terms_listed(self) -> list[str]:
        """The closed set as a prompt shows it: each term once, as first written (§2.6)."""
        allowed, seen = self.skill_terms(), {}
        terms = [t for p in self.page_projects() for t in p.get("tech") or []]
        terms += list((self.ledger.get("meta") or {}).get("skill_terms") or [])
        terms += [t for e in self.exemplars.values() for _, row in e["skills"] for t in row]
        for term in terms:
            if term.lower() in allowed:
                seen.setdefault(term.lower(), term)
        return sorted(seen.values(), key=str.lower)

    def skill_labels(self) -> set[str]:
        return {label for e in self.exemplars.values() for label, _ in e["skills"]}

    def raw_macro(self, macro: str) -> str:
        m = re.search(rf"^\\newcommand\{{\\{macro}\}}\{{(.*)\}}\s*$", self.bank_src, re.M)
        return m[1] if m else ""


def split_terms(row: str) -> list[str]:
    """A skills row's terms: split on commas outside parentheses."""
    return [t.strip() for t in re.split(r",(?![^()]*\))", row) if t.strip()]


def tied_terms(exemplars: dict) -> dict[str, str]:
    """Each exemplar's skills term as written, by its plain text: a tied term ("Technical~Writing") renders tied; a tie
    across a comma (",~Database~Sharding") belongs to the exemplar's row, never the term, so it is dropped (§2.6)."""
    return {ledger.plain(t): t.lstrip("~") for e in exemplars.values() for m in SKILL.finditer(e["src"])
            for t in split_terms(m[2]) if "~" in t.lstrip("~")}


def parse_exemplar(src: str) -> dict:
    """An exemplar's summary as written, its role blocks in order and its skills rows."""
    return {"src": src, "summary": review_inputs.arg_after(src, "cvsummary"),
            "roles": [(m[1], ITEM_ID.findall(m[2])) for m in BLOCK.finditer(src)],
            "skills": [(m[1], split_terms(ledger.plain(m[2]))) for m in SKILL.finditer(src)]}


# ---------------------------------------------------------------- rendering


def escape(text: str) -> str:
    """Plain text as LaTeX: every special character escaped, 5x as 5×."""
    return "".join(ESCAPES.get(c, c) for c in re.sub(r"(?<=\d)x\b", "×", text))


CITATION = re.compile(r"\(([^()]*)\)\.?\s*$")         # the parenthesis that closes a bullet: its citation (§2.6)


def cites_code(raw: str) -> bool:
    """Does this bank bullet's citation link its paper's code (§2.6)?"""
    cite = CITATION.search(raw)
    return bool(cite) and re.search(r"\\href\{[^}]*\}\{code\}", cite[1]) is not None


def spans(raw: str) -> list[tuple[str, str, str]]:
    """(plain text, LaTeX, where) for each link and bold span of a bank bullet or an exemplar
    summary, longest first, so a rewrite that keeps the words keeps them. where: "cite" for a
    link inside the bullet's closing citation, "link" for any other link, "bold" (§2.6)."""
    cite = CITATION.search(raw)
    found = [(ledger.plain(m[2]), rf"\href{{{m[1]}}}{{{escape(ledger.plain(m[2]))}}}",
              "cite" if cite and m.start() >= cite.start() else "link")
             for m in re.finditer(r"\\href\{([^}]*)\}\{([^}]*)\}", raw)]
    found += [(ledger.plain(m[1]), rf"\textbf{{{escape(ledger.plain(m[1]))}}}", "bold")
              for m in re.finditer(r"\\textbf\{([^{}]*)\}", raw)]
    return sorted(found, key=lambda s: -len(s[0]))


def render_text(text: str, raw: str) -> str:
    """Generated text as LaTeX, its source's links and bold put back where the same words
    recur: bold at their first occurrence; a link from the bullet's closing citation (a venue,
    "code") only inside the rewrite's closing citation, at its words' last whole-word
    occurrence there, never on an earlier "code"; any other link at its words' last whole-word
    occurrence (§2.6). Placeholders keep one span from landing inside another."""
    kept: list[str] = []
    for words, tex, where in spans(raw):
        if not words:
            continue
        if where != "bold":
            cite = CITATION.search(text) if where == "cite" else None
            start = cite.start() if cite else 0
            found = [] if where == "cite" and not cite else \
                list(re.finditer(rf"(?<!\w){re.escape(words)}(?!\w)", text[start:]))
            if found:
                a, b = start + found[-1].start(), start + found[-1].end()
                text = f"{text[:a]}\0{len(kept)}\0{text[b:]}"
                kept.append(tex)
        elif words in text:
            text = text.replace(words, f"\0{len(kept)}\0", 1)
            kept.append(tex)
    pieces = re.split(r"\0(\d+)\0", text)
    return "".join(kept[int(p)] if i % 2 else escape(p) for i, p in enumerate(pieces))


def role_of(corpus: Corpus, bid: str) -> str:
    """The header a bullet prints under: its Projects entry's, else by its first project's page_role (§2.6)."""
    return review_inputs.header_of(corpus.backers[bid][0], bid, corpus.entries)


def entry_headers(corpus: Corpus) -> list[str]:
    """The Projects entries' headers, in ledger order (§2.6)."""
    return list(dict.fromkeys(corpus.entries.values()))


def printed_role(corpus: Corpus):
    """Bullet ID -> the role line it prints under, or None for an ID no project backs: what a swap and an add are held to (§2.6)."""
    return lambda bid: corpus.roles.get(role_of(corpus, bid), role_of(corpus, bid)).splitlines()[0] if bid in corpus.backers else None


def view_names(corpus: Corpus, reply: dict | None = None) -> plain.Names:
    """What an ID means to a reader of this page: each bank bullet as it prints, a rewrite as written,
    each fact's text, the page's skills rows and the roles, each named by its title and employer (§6)."""
    bullets = {bid: text for bid, (_, text) in corpus.bank.items()}
    if reply:
        bullets.update({b["id"]: printed(corpus, b) for b in reply.get("bullets", []) if b.get("id") in corpus.bank})
    facts = {f["id"]: f.get("text", "") for p in corpus.ledger["projects"] for f in p.get("facts", []) if "id" in f}
    employers = [r["employer"] for r in corpus.ledger.get("roles") or [] if r.get("employer")]
    return plain.Names(bullets, facts, skills=(reply or {}).get("skills", []), roles=corpus.roles, employers=employers)


def placed(corpus: Corpus, reply: dict) -> dict[str, list[str]]:
    """A pass's bullet IDs by role, as the page prints them (§2.6)."""
    return {corpus.roles.get(header, header).splitlines()[0]: [b["id"] for b in bullets]
            for header, bullets in blocks(corpus, {"bullets": [b for b in reply.get("bullets", []) if b.get("id") in corpus.backers]}).items()}


def blocks(corpus: Corpus, reply: dict) -> dict[str, list[dict]]:
    """Header macro -> its bullets, in the reply's order."""
    out: dict[str, list[dict]] = {}
    for b in reply["bullets"]:
        out.setdefault(role_of(corpus, b["id"]), []).append(b)
    return out


def printed(corpus: Corpus, bullet: dict) -> str:
    return bullet["rewrite"] if rewritten(corpus, bullet) else corpus.bank[bullet["id"]][1]


def rewritten(corpus: Corpus, bullet: dict) -> bool:
    """Did the model change this bullet? A rewrite equal to the bank's text didn't."""
    text = bullet.get("rewrite")
    return text is not None and " ".join(text.split()) != corpus.bank[bullet["id"]][1]


PROJECTS = re.compile(r"\\section\{Projects\}")
SECTION_START = re.compile(r"(?:%-+\n)?\\section\{|\\end\{document\}")


PUBLICATIONS_SECTION = re.compile(r"(?:%-+\n)?\\section\{Publications\}.*?(?=(?:%-+\n)?\\section\{|\\end\{document\})", re.S)


def without_publications(src: str) -> str:
    """A page's .tex with its Publications section taken out, its separator line and all (issue 558)."""
    return PUBLICATIONS_SECTION.sub("", src, count=1)


SECTION_HEAD = re.compile(r"(?:%-+\n)?\\section\{([^}]*)\}")
EDUCATION_SECTION = re.compile(r"(?:%-+\n)?\\section\{Education\}.*?(?=(?:%-+\n)?\\section\{|\\end\{document\})", re.S)
WORK_SECTIONS = ("Research Experience", "Industry Experience", "Projects")   # tailor_facts.ROLE_SECTIONS, the work sections


def education_moved(src: str, first: bool) -> str:
    """A page's .tex with its Education section where every page prints it (issue 627): first, directly after the summary,
    on an education-first page, else directly after the page's first work section. A page with no Education section, or
    no work section to follow, is returned as it is."""
    m = EDUCATION_SECTION.search(src)
    if not m:
        return src
    block, rest = m[0], src[:m.start()] + src[m.end():]
    heads = list(SECTION_HEAD.finditer(rest))
    if first:
        at = heads[0].start() if heads else None
    else:
        work = next((k for k, h in enumerate(heads) if h[1] in WORK_SECTIONS), None)
        if work is None:
            return src
        after = SECTION_START.search(rest, heads[work].end())
        at = after.start() if after else None
    if at is None:
        return src
    return rest[:at] + block + rest[at:]


RAISED = "raised"                                    # a reply's sections the fill moved up to page 1's foot (issue 994)


def section_pattern(name: str) -> re.Pattern:
    """A section of a page's .tex by its heading, its separator line and all, up to the next section or the document's end."""
    return re.compile(rf"(?:%-+\n)?\\section\{{{re.escape(name)}\}}.*?(?=(?:%-+\n)?\\section\{{|\\end\{{document\}})", re.S)


def raised_tex(src: str, raised: list[dict] | None) -> str:
    """A page's .tex with each section the fill moved up (issue 994, Robin, Dec 6), `{section, before}`, moved whole to
    directly before the section page 2 started with, so it prints at page 1's foot; a move whose section or place the
    .tex doesn't print is left out, and the .tex is otherwise unchanged."""
    for move in raised or []:
        block = section_pattern(move["section"]).search(src)
        if block is None or move["section"] == move["before"]:
            continue
        rest = src[:block.start()] + src[block.end():]
        at = re.search(rf"(?:%-+\n)?\\section\{{{re.escape(move['before'])}\}}", rest)
        if at is None:
            continue
        text = block[0] if block[0].endswith("\n\n") else block[0].rstrip("\n") + "\n\n"
        src = rest[:at.start()] + text + rest[at.start():]
    return src


def has_projects(src: str) -> bool:
    return bool(PROJECTS.search(src))


def place_entries(src: str, missing: list[str], render_block) -> str:
    """The page with each missing Projects entry added at the end of its Projects section, and the
    section's heading removed when no entry is left under it (§2.6)."""
    m = PROJECTS.search(src)
    if not m:
        return src
    end = SECTION_START.search(src, m.end())
    end = end.start() if end else len(src)
    body = src[m.end():end].rstrip("\n") + "\n" + "".join("\n" + render_block(h) for h in missing)
    if not BLOCK.search(body):
        start = src.rfind("%---", 0, m.start())
        start = start if start >= 0 and not src[start:m.start()].strip("%-\n") else m.start()
        return src[:start] + src[end:]
    return src[:m.end()] + body + "\n" + src[end:]


def render(corpus: Corpus, reply: dict) -> str:
    """The .tex: the variant's exemplar with its summary, bullets and skills
    rows replaced. Preamble, contact line, sections, role headers, education and
    publications stay as the exemplar has them, except Projects entries: one with
    no bullets prints nothing, and one the exemplar lacks is added at the end of
    the Projects section (§2.6)."""
    exemplar = corpus.exemplars[reply["variant"]]
    src = exemplar["src"]
    summary = render_text(" ".join(s["text"] for s in reply["summary"]), exemplar["summary"])
    src = src.replace(rf"\cvsummary{{{exemplar['summary']}}}", rf"\cvsummary{{{summary}}}")
    by_role = blocks(corpus, reply)

    def block(m):
        lines = []
        for b in by_role.get(m[1], []):
            macro, _ = corpus.bank[b["id"]]
            if rewritten(corpus, b):
                lines.append(f"  \\cvitem{{{render_text(b['rewrite'], corpus.raw_macro(macro))}}}  % {b['id']} rewritten")
            else:
                lines.append(f"  \\cvitem{{\\{macro}}}  % {b['id']}")
        if not lines:                                # a Projects entry with nothing on the page prints nothing
            return ""
        return "\\%s\n\\begin{cvbullets}\n%s\n\\end{cvbullets}\n" % (m[1], "\n".join(lines))
    src = BLOCK.sub(block, src)
    src = place_entries(src, [h for h in entry_headers(corpus) if by_role.get(h) and f"\\{h}\n" not in src],
                        lambda h: block(re.match(r"\\(\w+)", f"\\{h}")))
    if line_page(reply):                             # left out of the public code: the working candidate's own material
        src = without_publications(src)
    src = education_moved(src, education_first(reply) is not None)   # Education on page 1, first where it leads (issue 627)
    term = lambda t: corpus.tied_terms.get(t) or escape(t)   # an exemplar's tied term keeps its ties, so it breaks only between items
    found = list(SKILL.finditer(src))
    own = {m[1]: m[2] for m in found}                # the variant's rows as written

    def row(r):
        """A row the reply prints as its variant does renders as the exemplar wrote it, a tie across a comma included,
        so the two last items wrap together (Robin's order, Nov 11); any other row, term by term (§2.6)."""
        raw = own.get(r["label"])
        if raw is not None and split_terms(ledger.plain(raw)) == list(r["terms"]):
            return raw
        return ", ".join(map(term, r["terms"]))
    rows = "\n".join(f"\\cvskill{{{escape(r['label'])}}}{{{row(r)}}}" for r in reply["skills"])
    return raised_tex(src[:found[0].start()] + rows + src[found[-1].end():], reply.get(RAISED))   # page 1's foot (issue 994)


# ---------------------------------------------------------------- the deterministic layers


def fail(layer: str, where: str, message: str, **data) -> dict:
    """A layer failure: its original line, and any data its plain sentence reads (§2.6)."""
    return {"layer": layer, "where": where, "message": message, **data}


def normalized(text: str) -> str:
    return " ".join(text.split()).casefold()


def check_structure(corpus: Corpus, reply: dict, *, variant: str | None, jd: str, shaped: bool = True,
                    rewrites: bool | None = None) -> list[dict]:
    """Layer 0: what must hold before the page can be rendered at all (§2.6). A founding bullet
    (meta.founding_bullets, L21) prints as the bank has it, never rewritten; since issue 76 it prints on every
    page that prints its role, an entry pin, and no requirement gates it. `rewrites` overrides policy.rewrites:
    a plan page's change in Robin's words runs with them off (issue #37)."""
    rewrites = rewrites_enabled() if rewrites is None else rewrites
    out = []
    for b in reply["bullets"]:
        if b["id"] in corpus.founding and rewritten(corpus, b):
            out.append(fail("structure", b["id"], f"{b['id']} prints as the bank has it, never rewritten"))
    ids = {b["id"] for b in reply["bullets"]}
    if (founding := sorted(ids & corpus.founding)) and (beside := sorted(ids & corpus.excluded)):
        out.append(fail("structure", beside[0], f"{', '.join(beside)} and {', '.join(founding)} never print on one page: keep one"))
    if variant and reply["variant"] != variant:
        out.append(fail("structure", "variant", f"variant must be {variant}, not {reply['variant']}"))
    if reply["variant"] not in corpus.exemplars:
        return out + [fail("structure", "variant", f"no exemplar for variant {reply['variant']}")]
    seen, usable = set(), []
    for b in reply["bullets"]:
        bid = b["id"]
        if bid not in corpus.backers or bid not in corpus.bank or not re.fullmatch(ledger.BULLET_ID, bid):
            out.append(fail("structure", bid, f"{bid} is not a bullet in the bank"))
        elif bid in corpus.held or all(p.get("audience") != "page" for p in corpus.backers[bid]):
            out.append(fail("structure", bid, f"{bid} is held and never prints"))
        elif bid in seen:
            out.append(fail("structure", bid, f"{bid} is listed twice"))
        else:
            backers = {p["id"] for p in corpus.backers[bid]}
            if not b["projects"] or not set(b["projects"]) <= backers:
                out.append(fail("structure", bid, f"{bid} is tagged {b['projects']}; the bank backs it with {sorted(backers)}"))
            if b["rewrite"] is not None and not rewrites:
                out.append(fail("structure", bid, f"{bid} has a rewrite: bullets come from the bank as printed"))
            elif rewritten(corpus, b) and bid in never_rewritten(corpus):   # the check of b2b8c83
                out.append(fail("structure", bid, f"Print {bid} as the bank has it: a pinned line is never rewritten."))
            usable.append(b)
        seen.add(bid)
    entries = set(entry_headers(corpus)) if has_projects(corpus.exemplars[reply["variant"]]["src"]) else set()
    wanted = [header for header, _ in corpus.exemplars[reply["variant"]]["roles"] if header not in entries]
    placed = blocks(corpus, {"bullets": usable})
    if shaped:                                       # the variant's roles fix the page; with the plan, the order does (§2.6)
        out += [fail("structure", header, f"{header} has no bullets") for header in wanted if not placed.get(header)]
        out += [fail("structure", b["id"], f"{b['id']} prints under {header}, which variant {reply['variant']} doesn't have")
                for header, bs in placed.items() if header not in wanted and header not in entries for b in bs]
    if not reply["summary"]:
        out.append(fail("structure", "summary", "the summary is empty"))
    pages = {p["id"] for p in corpus.page_projects()}
    for i, s in enumerate(reply["summary"], 1):
        if not s["projects"] or not set(s["projects"]) <= pages:
            out.append(fail("structure", f"summary[{i}]", f"summary sentence {i} is tagged {s['projects']}, not page projects"))
    if not reply["skills"] or not all(r["terms"] for r in reply["skills"]):
        out.append(fail("structure", "skills", "every skills row needs terms"))
    posting = normalized(jd)
    for phrase in reply["phrases"]:
        if not phrase.strip() or normalized(phrase) not in posting:
            out.append(fail("structure", "phrases", f'claimed phrase "{phrase}" is not in the posting'))
    return out


def check_claims(corpus: Corpus, reply: dict, reader: ledger.Reading | None = None) -> list[dict]:
    """Layer 1 on everything printed; generated text gets check_generated, its names as `reader` reads them (§2.6, #72)."""
    out = []
    every_tech = ledger.all_tech(corpus.ledger["projects"])
    for b in reply["bullets"]:
        if rewritten(corpus, b):
            backers = cited_only([corpus.projects[p] for p in b["projects"]], b.get("facts") or [])   # its cited facts alone
            found = ledger.check_generated(b["id"], b["rewrite"], backers, ledger=corpus.ledger, inventory=corpus.inventory,
                                           waivable=corpus.waivable, reader=reader)
        else:
            found = ledger.check_bullet(b["id"], corpus.bank[b["id"]][1], corpus.backers[b["id"]],
                                        all_tech=every_tech, held_bullet=False)
        out += [fail("claims", b["id"], m) for m in found]
    for i, s in enumerate([] if is_version_summary(corpus, reply) else reply["summary"], 1):   # approved text (Robin, Nov 12)
        backers = [corpus.projects[p] for p in s["projects"]]
        out += [fail("claims", f"summary[{i}]", m) for m in
                ledger.check_generated(f"summary[{i}]", s["text"], backers, ledger=corpus.ledger, inventory=corpus.inventory,
                                       waivable=corpus.waivable, summary=True, reader=reader)]
    terms, labels, never = corpus.skill_terms(), corpus.skill_labels(), corpus.skill_never()
    for row in reply["skills"]:
        if row["label"] not in labels:
            out.append(fail("claims", "skills", f"skills row label '{row['label']}' is none of the variants' labels"))
        out += [fail("claims", "skills", f"skills term '{t}' is not in the closed set") for t in row["terms"]
                if (t.lower() not in terms or record.tech_name(t) in never)
                and not tailor_skills.allows(corpus, row["label"], t)]   # a listed skill in its own row (issue 364)
    return out


def lint_items(corpus: Corpus, reply: dict) -> list[dict]:
    """Layer 2's input: generated text only, never a heading macro (§4)."""
    return ([{"where": b["id"], "text": printed(corpus, b), "kind": "bullet"} for b in reply["bullets"]]
            + [{"where": f"summary[{i}]", "text": s["text"], "kind": "summary"} for i, s in enumerate(reply["summary"], 1)]
            + [{"where": f"skills {r['label']}", "text": ", ".join(r["terms"]), "kind": "skills"} for r in reply["skills"]])


def check_tells(corpus: Corpus, reply: dict) -> tuple[list[dict], dict]:
    """Layer 2: (failures, the whole report)."""
    report = ai_tells.check_ai_tells(lint_items(corpus, reply))
    return ([fail("ai_tells", h["where"], f"{h['where']}: {h['rule']} '{h['token']}' at offset {h['offset']}")
             for h in report["hard"]], report)


def check_clarity(corpus: Corpus, reply: dict, *, domain: str, core: list[str] | None = None, themes: tuple = ()) -> list[dict]:
    """Layer 3, clarity. Of the bullet rules a summary sentence gets the jargon rule only:
    the word and verb limits are for a bullet (§2.6); and the summary rule: no bullet's
    metrics, and, where the posting's list says which items are core (`core`, their
    texts), no ledger technology that no core item names (Robin, Nov 8)."""
    out = []
    tech, plain_terms, domain_of = corpus.vocabulary
    read = lambda text: clarity.bullet_issues(text, tech=tech, plain=plain_terms, domain_of=domain_of, domain=domain,
                                         standards=corpus.standards)
    for b in reply["bullets"]:
        out += [fail("clarity", b["id"], f"{b['id']}: {issue}") for issue in read(printed(corpus, b))]
    for i, s in enumerate(reply["summary"], 1):
        out += [fail("clarity", f"summary[{i}]", f"summary[{i}]: {issue}") for issue in read(s["text"]) if issue.startswith("jargon")]
    shown = [(b["id"], printed(corpus, b)) for b in reply["bullets"]]   # the summary rule: a theme, never a bullet restated (build 7.6)
    # Every summary is held to the one rule, the exemplars' own sentences too (Robin, Nov 8: the exemption is gone).
    for i, bid, why in clarity.summary_copies([s["text"] for s in reply["summary"]], shown, tech):
        out.append(fail("clarity", f"summary[{i}]", f"summary[{i}] {why}: name the theme, never the bullet's numbers or wording",
                        bullet=bid))
    written = not is_version_summary(corpus, reply)  # a version's summary is approved text: no writing rule reads it (Nov 12)
    if written:                                      # the record sentence (Robin, Nov 12)
        out += [fail("clarity", f"summary[{i}]", f"summary[{i}]: {issue}")
                for i, issue in clarity.summary_issues([s["text"] for s in reply["summary"]])]
    if core is not None and written:                 # only with the extracted list, whose items say what is core
        for i, name in clarity.summary_tools([s["text"] for s in reply["summary"]], tech, core, themes,
                                                    corpus.standards):
            out.append(fail("clarity", f"summary[{i}]", f"summary[{i}] names {name}, a detailed tool no core item asks for: "
                            "name the role's core requirements or the theme", tech=name))
    for i, why in record.summary_years([s["text"] for s in reply["summary"]] if written else [], corpus.ledger):   # Robin, Nov 8
        out.append(fail("clarity", f"summary[{i}]", f"summary[{i}] {why}: a skill's years come from the skills block only"))
    for header, bs in blocks(corpus, reply).items():
        if clarity.over_cap(bs):
            out.append(fail("clarity", header, f"{header} prints {len(bs)} bullets, over the {clarity.MAX_PER_ROLE} a role may print",
                            bullets=len(bs)))
        for bid, after, before in clarity.pair_breaks([b["id"] for b in bs], corpus.pairs):
            out.append(fail("clarity", bid, f"{bid} must sit directly after {after}, follows {before or 'nothing'}"))
        for bid, after in clarity.selection_breaks([b["id"] for b in bs], corpus.selections):
            out.append(fail("clarity", bid, f"{bid} is a selection and must be the last bullet in its role; {after} follows it"))
    template = corpus.exemplars.get(reply.get("variant"), {}).get("src", "")
    if line_page(reply):                             # the page prints no Publications section (issue 558)
        template = without_publications(template)
    ids = [b["id"] for bs in blocks(corpus, reply).values() for b in bs]
    for bid, other in clarity.version_clashes(ids, corpus.versions, clarity.page_lines(template, corpus.versions), reply.get("variant")):
        out.append(fail("clarity", bid, f"{bid} is a version of {other}, which the page already prints"))
    for bid in clarity.missing_pins(ids, reply.get("variant"), corpus.pinned):
        out.append(fail("clarity", "page", f"{bid} is pinned to variant {reply.get('variant')} and the page leaves it out", pinned=bid))
    by_header = {header: [b["id"] for b in bs] for header, bs in blocks(corpus, reply).items()}
    for bid, header, at in clarity.entry_pin_breaks(by_header, corpus.entry_pins):
        out.append(fail("clarity", bid, f"{bid} prints at place {at} in {header} whenever that entry prints", pinned=bid))
    return out


# ---------------------------------------------------------------- the plan (§2.6, The plan; Robin, Nov 10)

PLATFORM_THEMES = ("distributed systems", "microservices")   # left out of the public code: the working candidate's own material
PLAN_GATED = ("Gannet", "Driftwood", "project-16")   # print only for a requirement about their terms (cv-rules.md, PLAN RULE TERMS)
MENTORING = "mentoring"                              # the terms L17 needs to print beside L21 (Robin, Nov 10)
CEO = re.compile(r"\bCEO\b", re.I)                   # L21's line: a plan summary never names him (Robin, Nov 10)
MARLPIT, MARLPIT_AFTER = "Marlpit", ("project-13", "project-11")   # Marlpit directly after Brackwater or the detector
BRACKWATER = "project-13"                      # one version in Research on every plan page, directly before Marlpit's (Nov 10)
COPY_RUN = 5                                         # words in a row a plan summary may not share with the posting (Nov 10)
TAIL = ("Publications", "Skills")                   # a plan page's last sections, in this order (Robin, Nov 10); Education
                                                     # prints on page 1 since issue 627 (education_placed)
SERVICE = "Peer-Review Service"                      # where it prints: after Publications, before Skills (Robin, Nov 10)
MAX_SUMMARY_SENTENCES = 3


PLAN_PROMPT = "tailor_plan"                         # tailor_resume.md with the plan (§3); its policy lines only where it runs (§7)


def requirements_field(posting: dict, corpus: "Corpus | None" = None) -> str:
    """tailor_plan's requirement list: the posting's extracted items by ID, else a line asking for the posting's own lines;
    given the corpus, then the line saying how Jobigent's bullets are chosen (issue 556; rule R2, jobagent_line)."""
    items = posting.get("requirement_list") or []
    listed = (review_inputs.requirements_field(items) if items else
              "none extracted: quote the posting's own lines in `text`, leaving `requirement` empty")
    return listed if corpus is None else f"{listed}\n\n{jobagent_line(corpus, posting)}"


# The plan from triage's own rows (issue 2071, Robin, Dec 28): extraction costs 7.2 of a page's 44.6 cents, and triage's
# rows already hold nearly every requirement the plans cite. Under policy.plan_from triage a tailor whose tailor_select is
# plan makes no extraction call: the rows are the plan's list, their IDs stamped by code.
MUST_HAVE_SKIPPED = ("not run: the plan read triage's requirement rows (policy.plan_from triage), and the must-have check "
                     "needs the extractor's list")


def triage_list(posting: dict, used: set = frozenset()) -> list[dict]:
    """The posting's stored triage rows as the plan's requirement list (issue 2071): `triage.requirement_items`'s, in
    their stored order, each with its section and an ID. A row whose words are an item's of the posting's stored list
    keeps that item's ID, a row that repeats an earlier one's words is left out (issue 2199), the earlier one required
    when any of its repeats is (issue 2205), and any other takes the next number the posting never used (`used`,
    extract.ids_ever's), so an ID never names two requirements of one posting (`sections.assign_ids`). Empty where triage
    stored no rows."""
    rows = [r for r in triage.requirement_items(posting.get("triage_fields") or {}) if (r["text"] or "").strip()]
    first: dict[str, dict] = {}                      # a repeat would match no stored item, and take a new ID each run
    for r in rows:
        kept = first.setdefault(review_score.strict(r["text"]), r)
        if r["section"] == "required":               # listed as preferred and as required, it is a must-have
            kept["section"] = "required"
    return sections.assign_ids(list(first.values()), review.extract.with_ids(posting.get("requirement_list") or []), used)


def plans_from_triage(posting: dict) -> bool:
    """Does this tailor's plan read triage's rows: policy.plan_from triage, tailor_select plan, and rows to read?"""
    return llm.plan_from() == "triage" and llm.tailor_select() == "plan" and bool(triage_list(posting))


def with_triage_list(conn: sqlite3.Connection, posting: dict, job_id: int | None = None) -> dict:
    """The posting as this run's passes read it, its list triage's rows (issue 2071). A stored list that is triage's own,
    or none, is stored again with the IDs, so a Revise and the plan's citations find them; an extractor's or a prompt's
    stays as it is. `job_id`, the tailor's own job: the IDs its earlier run cited are not counted as used, so run again
    it asks the same request and a paid reply replays (issue 2199)."""
    items = triage_list(posting, review.extract.ids_ever(conn, posting, but_job=job_id))
    if posting.get("requirement_list_source") in (None, "triage") and items != posting.get("requirement_list"):
        with db.transaction(conn):
            db.update(conn, "posting", posting["id"], {"requirement_list": items, "requirement_list_source": "triage"})
    return {**posting, "requirement_list": items, "requirement_list_source": "triage"}


def cite_words(reply: dict, posting: dict) -> None:
    """Each plan item that cites a row by its ID given that row's words in `text` where the reply left them out (issue
    2071), so the page's plan still reads once an extraction replaces the list. Changes `reply` in place."""
    listed = {it["id"]: it for it in posting.get("requirement_list") or [] if it.get("id")}
    for item in reply.get("plan") or []:
        if item.get("requirement") in listed and not (item.get("text") or "").strip():
            item["text"] = review_score.item_text(listed[item["requirement"]])


# Publications only on a research page (issue 558, Robin, Nov 23, 7:12 PM: "We still keep Research experience for those but
# remove the publications from them. To see if a posting care about research experience, record track of publications, any
# kind of thing again we can use Jev"). Jev reads the posting once per tailored page through the jev_research prompt,
# designed by Fable (Robin, 7:17 PM: "Any Jev design (prompts & everything) should go to Fable"); Python takes the highest of
# its three answers, and at RESEARCH_AT or above the page is a research page and prints Publications as before. Any other
# page prints no Publications section and the one-line publications bullet in the research role: G10, with the award, or
# left out of the public code: the working candidate's own material
RESEARCH_PROMPT = "jev_research"
RESEARCH_AT = 0.6                                    # Fable's threshold, uncalibrated until Robin's paid check (issue 558)
RESEARCH_CHARS = 12_000                              # the posting's text Jev reads, at most
AWARD = "Distinguished Paper Award"                  # the award's name in the page's own summary: G10b, not G10
PAPERS_LINES = ("G10", "G10b")                       # the one-line publications bullet, with the award and without
PUBLICATIONS_LINE = "line"                           # left out of the public code: the working candidate's own material
PUBLICATIONS_MOVED = "moved"                         # and where the fill moved its research role, trimmed, to page 1: the
                                                     # full list prints on page 2, the line dropped (issue 952, Robin, Dec 5)
CODE_KEYS = ("research", "publications", "degree", "spare")   # what a reply holds for code, never shown to the model again
RESEARCH_FAILED_SAID = ("Jev couldn't read whether this posting cares about research, so the page prints the one-line "
                        "publications bullet and no Publications section.")


def research_state(posting: dict) -> dict:
    """What Jev reads (issue 558): the posting's title and its text, cut to RESEARCH_CHARS."""
    return {"title": " ".join((posting.get("title") or "").split()), "description": (posting.get("jd_text") or "")[:RESEARCH_CHARS]}


def read_research(conn: sqlite3.Connection, job_id: int | None, posting: dict) -> dict:
    """One Jev call on whether the posting cares about research (issue 558): every block of the jev_research prompt, each
    the probability of yes, the highest deciding. {research, answers, top, model, prompt_hash}; a failed call,
    {research: False, failed: why}, and the page prints the one line."""
    try:
        got = llm.decide(RESEARCH_PROMPT, conn=conn, job_id=job_id, model=llm.JEV_MODEL, state=research_state(posting),
                         questions=None)
    except (llm.DecideError, llm.InvalidReply) as e:
        return {"research": False, "failed": f"{type(e).__name__}: {e}"[:300], "said": RESEARCH_FAILED_SAID}
    answers = {name: float(p) for name, p in got.answers.items()}
    top = max(answers.values())
    return {"research": top >= RESEARCH_AT, "answers": answers, "top": top, "model": got.model, "prompt_hash": got.prompt_hash}


def kept_read(reply: dict | None, key: str = "research") -> dict | None:
    """The research read a page's reply carries, to reuse: its answer, never a failed call, which a later run asks again
    (the review of ece10cf, #567); None when it has none (issue 558). `key` "degree", the degree read, kept the same way
    (issue 627)."""
    read = (reply or {}).get(key)
    return None if read is None or read.get("failed") else read


def page_research(run) -> dict:
    """The run's research read (issue 558): asked once, the first time a page is built, and kept for every later pass; a
    Revise reads the page it starts from instead, so a rebuild never asks twice. A run with no job (bench-select's
    version) asks nothing and prints the page as before, Publications and all."""
    if getattr(run, "research", None) is None:
        if getattr(run, "conn", None) is None:
            return {"research": True, "skipped": "no job"}
        run.research = read_research(run.conn, run.job_id, run.posting)
    return run.research


def research_line(read: dict | None) -> bool:
    """Does the page print the one line instead of Publications: a read that says no research, or that failed?"""
    return read is not None and not read.get("research")


def line_page(reply: dict) -> bool:
    """Does this reply's page print the one line instead of Publications (issue 558): its `publications`, or its read?"""
    if reply.get("publications") == PUBLICATIONS_MOVED:   # the full list prints again, on page 2 (issue 952)
        return False
    return reply.get("publications") == PUBLICATIONS_LINE or research_line(reply.get("research"))


def publications_rule(corpus: Corpus, reply: dict, read: dict) -> list[dict]:
    """left out of the public code: the working candidate's own material"""
    from jobagent.agents import tailor_facts as tf
    applied, line = [], research_line(read)
    reply["research"] = read
    if line:
        reply["publications"] = PUBLICATIONS_LINE
        if tf.PUBLICATIONS in (reply.get("order") or []):
            reply["order"] = [s for s in reply["order"] if s != tf.PUBLICATIONS]
            applied.append({"what": "took Publications out of the section order", "why": "the posting cares about no research"})
    else:
        reply.pop("publications", None)
    ids = [b["id"] for b in reply["bullets"]]
    printed = [bid for bid in ids if bid in PAPERS_LINES]
    if not (line or printed):
        return applied
    summary = " ".join(s.get("text") or "" for s in reply.get("summary") or [])
    want = PAPERS_LINES[1] if AWARD.lower() in summary.lower() else PAPERS_LINES[0]
    if want not in corpus.bank or want in corpus.held:
        return applied
    for k, b in enumerate(reply["bullets"]):
        if b["id"] in PAPERS_LINES and b["id"] != want:
            reply["bullets"][k] = version_bullet(corpus, want)
            applied.append({"what": f"printed {want} for {b['id']}", "why": "the award prints once: "
                            + ("the summary names it" if want == PAPERS_LINES[1] else "the summary doesn't name it")})
    if printed:
        return applied
    research = [k for k, b in enumerate(reply["bullets"]) if role_of(corpus, b["id"]) == "graHeader"]
    at = research[-1] + 1 if research else len(reply["bullets"])
    reply["bullets"].insert(at, version_bullet(corpus, want))
    applied.append({"what": f"added {want}, the publications line, last in Research Experience",
                    "why": "the posting cares about no research, so the page prints the line instead of Publications"})
    pins = corpus.pins_of(reply)
    papers = [b["id"] for b in reply["bullets"] if role_of(corpus, b["id"]) == "graHeader"]
    if len(papers) > clarity.MAX_PER_ROLE:
        out = next((bid for bid in reversed(papers) if bid != want and bid not in pins), None)
        if out is not None:
            reply["bullets"][:] = [b for b in reply["bullets"] if b["id"] != out]
            for item in reply.get("plan") or []:
                item["bullets"] = [bid for bid in item.get("bullets") or [] if bid != out]
            applied.append({"what": f"took {out} out of Research Experience", "why": f"{want} takes its place: a role at "
                            f"{clarity.MAX_PER_ROLE} takes a swap, never an add"})
    return applied


# left out of the public code: the working candidate's own material
# left out of the public code: the working candidate's own material
# left out of the public code: the working candidate's own material
# left out of the public code: the working candidate's own material
# jev_degree prompt, designed by Fable (Robin, Nov 23, 7:17 PM), its own prompt so jev_research's hash and every stored research read stay valid; Python takes the highest
# of its answers, at DEGREE_AT or above an ask. A failed call reads as no ask, says so, and is asked again on the next build.
DEGREE_PROMPT = "jev_degree"
DEGREE_AT = 0.5                                      # Fable's threshold, uncalibrated until Robin's paid check (issue 627)
DEGREE_FAILED_SAID = ("left out of the public code: the working candidate's own material"
                      "graduates, so Education prints after the first work section.")
EDUCATION_FIRST = {"degree": "the posting asks for a master's or doctorate",
                   "graduates": "the posting hires recent or upcoming graduates", "research": "a research page"}   # why, by read
GRADUATES_BLOCK = "hires_graduates"                  # jev_degree's graduates block: its yes reads as "graduates" (issue 627)


def read_degree(conn: sqlite3.Connection, job_id: int | None, posting: dict) -> dict:
    """left out of the public code: the working candidate's own material"""
    try:
        got = llm.decide(DEGREE_PROMPT, conn=conn, job_id=job_id, model=llm.JEV_MODEL, state=research_state(posting),
                         questions=None)
    except (llm.DecideError, llm.InvalidReply) as e:
        return {"asks": False, "failed": f"{type(e).__name__}: {e}"[:300], "said": DEGREE_FAILED_SAID}
    answers = {name: float(p) for name, p in got.answers.items()}
    top = max(answers.values())
    return {"asks": top >= DEGREE_AT, "answers": answers, "top": top, "model": got.model, "prompt_hash": got.prompt_hash}


def page_degree(run) -> dict:
    """The run's degree read (issue 627), as page_research keeps the research read: asked once, the first time a page is
    built, and kept for every later pass; a Revise reads the page it starts from. A run with no job (bench-select's version)
    asks nothing and reads as no ask."""
    if getattr(run, "degree", None) is None:
        if getattr(run, "conn", None) is None:
            return {"asks": False, "skipped": "no job"}
        run.degree = read_degree(run.conn, run.job_id, run.posting)
    return run.degree


def education_first(reply: dict) -> str | None:
    """Why this reply's page prints Education first (issue 627): "degree", its posting asks for a master's or a doctorate;
    "graduates", it hires recent or upcoming graduates, when the degree read's graduates block alone is at DEGREE_AT or
    above; or "research", a research page by issue 558's read; None prints it after the first work section. A read with
    no job behind it (`skipped`) is no read."""
    degree, research = reply.get("degree") or {}, reply.get("research") or {}
    if degree.get("asks"):
        passed = {k for k, p in (degree.get("answers") or {}).items() if p >= DEGREE_AT}
        return "graduates" if passed == {GRADUATES_BLOCK} else "degree"
    if research.get("research") and not research.get("skipped"):
        return "research"
    return None


def education_placed(order: list[str], first: bool) -> list[str]:
    """A section order with Education where every page prints it (issue 627): directly after the summary when `first`,
    else directly after the first work section; an order without Education, or with no work section, as it is."""
    from jobagent.agents import tailor_facts as tf
    if tf.EDUCATION not in order:
        return list(order)
    rest = [s for s in order if s != tf.EDUCATION]
    if first:
        at = rest.index(tf.SUMMARY) + 1 if tf.SUMMARY in rest else 0
    else:
        work = next((k for k, s in enumerate(rest) if s in tf.ROLE_SECTIONS), None)
        if work is None:
            return list(order)
        at = work + 1
    return [*rest[:at], tf.EDUCATION, *rest[at:]]


def education_rule(reply: dict, read: dict) -> list[dict]:
    """The degree read kept on a reply (issue 627), and what the page's record says of it: Education printed first and
    why, and a failed read's sentence; Education after the first work section, every other page's place, says nothing. Changes `reply` in place; the rule's lines, {what, why}, the failure's with `said`."""
    reply["degree"] = read
    why = education_first(reply)
    out = [{"what": "printed Education first, directly after the summary", "why": EDUCATION_FIRST[why]}] if why else []
    if read.get("failed"):
        out.append({"what": "read the posting as asking for no master's or doctorate", "why": "Jev's degree read failed",
                    "said": read.get("said") or DEGREE_FAILED_SAID})
    return out


# Jobigent on every requirement first page that has room for it (issue 556, Robin, Nov 23, 6:43 PM: "I think it is good
# to have the projects section (if there is room) even in the pages that our projects are not related to them"): code
# adds its entry's first bullet and J7 (rule R6) wherever the reply prints neither, and a page with no room for them
# leaves them off, failing nothing (plan_page). Rule R2 (Robin's bullet review, Nov 12) now decides only how the entry's
# left out of the public code: the working candidate's own material
# (resume-checks.yaml `jobagent_asks`, ledger.entry_asked) lets them be chosen as any requirement's; with none, more
# than those two print only under a requirement each backs. The five variants keep their bullets.
JOBAGENT_HEADER = "projJobAgentHeader"
JOBAGENT_ROOM_SAID = "Left off the Jobigent entry: the page had no room for it."   # left out of the public code: the working candidate's own material


def ai_asked(corpus: "Corpus", posting: dict) -> dict | None:
    """left out of the public code: the working candidate's own material"""
    return ledger.entry_asked(posting.get("requirement_list") or [], corpus.checks.get("jobagent_asks"))


def jobagent_line(corpus: "Corpus", posting: dict) -> str:
    """What the plan prompt reads about Jobigent below its requirement list (issue 556; rule R2): code adds its entry's

left out of the public code: the working candidate's own material
"""
    core = " and ".join(jobagent_core(corpus))
    if (item := ai_asked(corpus, posting)) is None:
        return ("left out of the public code: the working candidate's own material"
                "left out of the public code: the working candidate's own material")
    return ("left out of the public code: the working candidate's own material"
            "left out of the public code: the working candidate's own material")


def jobagent_core(corpus: "Corpus") -> list[str]:
    """The Jobigent entry's first bullet and its pins (J7, second, rule R6), in print order: what code adds to a plan page
    that has room (issue 556)."""
    ids = [bid for bid, header in corpus.entries.items() if header == JOBAGENT_HEADER and bid in corpus.bank and bid not in corpus.held]
    pinned = {bid: at for bid, (header, at) in corpus.entry_pins.items() if header == JOBAGENT_HEADER}
    core = [bid for bid in ids if bid not in pinned][:1]
    for bid, at in sorted(pinned.items(), key=lambda x: x[1]):
        core.insert(at - 1, bid)
    return core


def jobagent_added(corpus: "Corpus", reply: dict) -> list[dict]:
    """On a plan page, the Jobigent entry's first bullet and J7 put in where the reply prints the entry without them, or
    doesn't print it (issue 556; rule R6). The entry is rebuilt in place, the core first in its print order, so J7 prints
    second, then the reply's other Jobigent bullets in its order; an entry the reply doesn't print goes before the first
    bullet a Projects entry prints, so it comes first in Projects, else at the end. Changes `reply` in place; each change
    applied, {what, why}."""
    ids = [b["id"] for b in reply["bullets"]]
    core = jobagent_core(corpus)
    missing = [bid for bid in core if bid not in ids]
    if not missing:
        return []
    mine = lambda bid: bid in corpus.backers and role_of(corpus, bid) == JOBAGENT_HEADER
    printed = [b for b in reply["bullets"] if mine(b["id"])]
    at = next((i for i, bid in enumerate(ids) if mine(bid)), None)
    if at is None:
        at = next((i for i, bid in enumerate(ids) if bid in corpus.entries), len(ids))
    kept = {b["id"]: b for b in printed}
    entry = ([kept.get(bid) or {"id": bid, "projects": [corpus.backers[bid][0]["id"]], "rewrite": None, "facts": []} for bid in core]
             + [b for b in printed if b["id"] not in core])
    before = [b for b in reply["bullets"][:at] if not mine(b["id"])]
    after = [b for b in reply["bullets"][at:] if not mine(b["id"])]
    reply["bullets"][:] = before + entry + after
    return [{"what": f"added {', '.join(missing)} to the Jobigent entry", "why": "the entry prints its first bullet and J7 whenever it prints"
             if printed else "the Jobigent entry prints on every page that has room for it (Robin, Nov 23)"}]


def jobagent_droppable(corpus: "Corpus", reply: dict) -> list[str]:
    """The Jobigent bullets a page with no room for them leaves off (issue 556): its whole entry, when the entry prints
    nothing but its first bullet and J7 and the plan names neither, so code put it in; else none."""
    core = jobagent_core(corpus)
    printed = [b["id"] for b in reply["bullets"] if b["id"] in corpus.backers and role_of(corpus, b["id"]) == JOBAGENT_HEADER]
    named = {bid for item in reply.get("plan") or [] for bid in item.get("bullets") or []}
    return printed if printed and sorted(printed) == sorted(core) and not named & set(core) else []


def plan_terms(corpus: Corpus) -> dict[str, list[str]]:
    """cv-rules.md's PLAN RULE TERMS: project id -> its terms, the one place they are held (Robin, Nov 10)."""
    rules = (corpus.latex / "cv-rules.md").read_text(encoding="utf-8")
    m = re.search(r"^## PLAN RULE TERMS\b(.*?)(?=^## |\Z)", rules, re.M | re.S)
    out = {}
    for line in (m[1] if m else "").splitlines():
        if found := re.match(r"-\s*([\w-]+):\s*(.+)$", line.strip()):
            out[found[1]] = [t.strip() for t in found[2].split(",") if t.strip()]
    return out


def overlaps(corpus: Corpus) -> list[tuple[str, str]]:
    """left out of the public code: the working candidate's own material"""
    return [tuple(pair) for pair in (corpus.ledger.get("meta") or {}).get("overlaps") or []]


def plan_role(corpus: Corpus, bid: str) -> str:
    """The role a bullet prints under on a plan page: its bank role, L21 first under Software Engineer since issue 76
    (Robin, Nov 13; under Senior Software Engineer from Nov 10)."""
    return role_of(corpus, bid)


def plan_view(corpus: Corpus, reply: dict) -> dict:
    """The reply in the shape tailor_facts renders and checks, so they build the page: each role's bank bullets in
    print order, under the role they print under, a rewrite marked so its text prints under its own ID (§2.6, The plan;
    the rf-final2 run, Nov 10)."""
    entries: dict[str, list[dict]] = {}
    for b in reply["bullets"]:
        if b["id"] in corpus.bank and b["id"] in corpus.backers:
            header = plan_role(corpus, b["id"])
            entries.setdefault(header, []).append(
                {"text": printed(corpus, b), "project": b["projects"][0] if b["projects"] else corpus.backers[b["id"]][0]["id"],
                 "facts": [], "bank": b["id"], "rewritten": rewritten(corpus, b)})   # its ID kept, its text printed (rf-final2)
    return {"order": reply["order"], "order_reason": reply.get("order_reason"), "summary": reply["summary"],
            "entries": [{"header": h, "bullets": bs} for h, bs in entries.items()], "skills": reply["skills"], "phrases": reply["phrases"],
            **({RAISED: reply[RAISED]} if reply.get(RAISED) else {})}   # sections moved up to page 1's foot (issue 994)


def exempt_from_plan(corpus: Corpus) -> set[str]:
    """The lines that print without a requirement: J7 and the other entry pins, the selections, and the five-papers line,
    which a plan page from before Nov 12 prints and a Revise of it keeps unless a fix drops it."""
    from jobagent.agents import tailor_facts
    return set(corpus.entry_pins) | {tailor_facts.PAPERS_LINE, *PAPERS_LINES} | set(corpus.selections)


def cited_text(item: dict, posting: dict) -> str | None:
    """The requirement's words as the plan cites them: its list item's text by ID, else its quoted text when the posting
    holds it; None when it holds neither."""
    for it in posting.get("requirement_list") or []:
        if item["requirement"] and it.get("id") == item["requirement"]:
            return review_score.item_text(it)
    text = item.get("text") or ""
    return text if text.strip() and normalized(text) in normalized(posting.get("jd_text") or "") else None


def about(text: str, terms: list[str]) -> bool:
    return any(re.search(rf"(?<!\w){re.escape(t)}(?!\w)", text, re.I) for t in terms)


SHORT_NAMES = {"research": "Research Experience", "industry": "Industry Experience", "service": "Peer-Review Service",
               "peer review": "Peer-Review Service", "peer-review": "Peer-Review Service", "experience": "Industry Experience"}
G5 = "G5"                                            # the Brackwater version code adds when a reply has none (rf-final, Nov 10)


def section_name(name: str) -> str:
    """A section as the reply names it, its short form ("Research", "Industry") read as the exact name (rf-final, Nov 10)."""
    from jobagent.agents import tailor_facts as tf
    if name in tf.SECTIONS:
        return name
    return SHORT_NAMES.get(name.strip().casefold(), next((s for s in tf.SECTIONS if s.casefold() == name.strip().casefold()), name))


def plan_order(corpus: Corpus, reply: dict, posting: dict) -> list[str]:
    """The order a rule fully decides (Robin, Nov 10): Summary; the work sections by the title, each that has bullets; then
    Publications, Peer-Review Service where the reply keeps it, and Skills; and Education on page 1, directly after the
    first work section, or first on an education-first page (issue 627). The reply's sections are kept, an empty work
    section dropped."""
    from jobagent.agents import tailor_facts as tf
    named = [section_name(x) for x in reply["order"]]
    printed = {tf.section_of(e["header"]) for e in plan_view(corpus, reply)["entries"]}
    work = [tf.RESEARCH, tf.PROJECTS, tf.INDUSTRY] if tf.is_research(posting) else [tf.INDUSTRY, tf.PROJECTS, tf.RESEARCH]
    tail = [s for s in TAIL[:1] if not (s == tf.PUBLICATIONS and line_page(reply))]   # no Publications off research (#558)
    order = [tf.SUMMARY, *(w for w in work if w in printed), tf.EDUCATION, *tail, *([SERVICE] if SERVICE in named else []), TAIL[1]]
    return education_placed(order, education_first(reply) is not None)


RESEARCH_FULL = f"Keep Research Experience to {clarity.MAX_PER_ROLE} papers, Brackwater among them."   # the check of 35b545d


def research_full(corpus: Corpus, reply: dict) -> bool:
    """Research can't take a Brackwater version within the role cap (the check of 35b545d): more than six papers, or six
    with no Brackwater version among them. Papers are Research's bullets other than G10, which a plan page never prints
    (Robin, Nov 12)."""
    from jobagent.agents import tailor_facts as tf
    papers = [b["id"] for b in reply["bullets"] if role_of(corpus, b["id"]) == "graHeader" and b["id"] not in PAPERS_LINES]
    feeds = set(corpus.projects[BRACKWATER].get("exemplars", [])) if BRACKWATER in corpus.projects else set()
    room = clarity.MAX_PER_ROLE - (1 if line_page(reply) else 0)   # the one line takes one of the six (issue 558)
    return bool(papers) and (len(papers) > room or (bool(feeds) and not feeds & set(papers) and len(papers) >= room))


def term_labels(corpus: Corpus, term: str, variant: str | None) -> list[str]:
    """The labels the variants give a skills term, the reply's variant's first (the check of b8312c6)."""
    key = ledger.plain(term).lower()
    letters = [v for v in ([variant] if variant in corpus.exemplars else []) + sorted(corpus.exemplars) if v]
    out = []
    for v in dict.fromkeys(letters):
        out += [label for label, terms in corpus.exemplars[v]["skills"] if key in {ledger.plain(t).lower() for t in terms}]
    return list(dict.fromkeys(out))


def merge_single_rows(corpus: Corpus, reply: dict) -> list[dict]:
    """A skills row holding one term: the term moves to the end of the row whose label the variants give it, when the
    page has that row, and its own row goes (the check of b8312c6); otherwise it stays, and plan_failures says to move a
    term. The changes applied, {what, why}."""
    applied, rows = [], reply["skills"]
    for row in [r for r in rows if len(r["terms"]) == 1]:
        term = row["terms"][0]
        into = next((r for label in term_labels(corpus, term, reply.get("variant")) for r in rows
                     if r is not row and r["label"] == label), None)
        if into is None:
            continue
        into["terms"] = [*into["terms"], term]
        rows.remove(row)
        applied.append({"what": f"moved '{term}', the {row['label']} row's one term, to the end of the {into['label']} row, and dropped the row",
                        "why": f"every skills row holds at least two terms, and the variants list '{term}' under {into['label']}"})
    return applied


def role_pins_placed(corpus: Corpus, reply: dict) -> list[dict]:
    """Each pin of a résumé role (meta.entry_pins outside the Projects entries: L21, first under Software Engineer, issue 76)
    put at its place in that role wherever the role prints, in code and for free; each change {what, why}."""
    applied = []
    for bid, (header, at) in corpus.entry_pins.items():
        if header in corpus.entries.values() or bid not in corpus.bank or bid in corpus.held or bid not in corpus.backers:
            continue
        in_role = [i for i, b in enumerate(reply["bullets"]) if b["id"] in corpus.backers and plan_role(corpus, b["id"]) == header]
        ids = [reply["bullets"][i]["id"] for i in in_role]
        if not [x for x in ids if x != bid] or (len(ids) >= at and ids[at - 1] == bid):
            continue                                 # the role doesn't print, or the pin is in its place
        kept = next((b for b in reply["bullets"] if b["id"] == bid), None) or \
            {"id": bid, "projects": [corpus.backers[bid][0]["id"]], "rewrite": None, "facts": []}
        reply["bullets"][:] = [b for b in reply["bullets"] if b["id"] != bid]
        others = [i for i, b in enumerate(reply["bullets"]) if b["id"] in corpus.backers and plan_role(corpus, b["id"]) == header]
        reply["bullets"].insert(others[min(at - 1, len(others) - 1)] + (1 if at > len(others) else 0), kept)
        applied.append({"what": f"put {bid} at place {at} under {header}", "why": "it prints there whenever that role prints"})
    return applied


def bank_tags_settled(corpus: Corpus, reply: dict) -> list[dict]:
    """A bank bullet tagged with a project that no longer backs it, tagged with the one that does, in code and for free,
    when it prints as the bank has it or every fact its rewrite cites sits in that project: the tag then changes nothing a
    check reads (issue 76: L11 moved to project-2)."""
    applied = []
    for b in reply["bullets"]:
        backers = [p["id"] for p in corpus.backers.get(b["id"], [])]
        held = {f["id"] for f in corpus.projects[backers[0]].get("facts", [])} if backers else set()
        if backers and b.get("projects") and not set(b["projects"]) <= set(backers) \
                and (b.get("rewrite") is None or set(b.get("facts") or []) <= held):
            applied.append({"what": f"tagged {b['id']} {', '.join(backers)}, not {', '.join(b['projects'])}",
                            "why": "the ledger backs it with that project now"})
            b["projects"] = backers[:1]
    return applied


def apply_plan_rules(corpus: Corpus, reply: dict, posting: dict) -> list[dict]:
    """What code decides itself instead of failing a paid pass (the rf-final run, Nov 10): the section order from the title,
    the five-papers line (G10) dropped where a reply names it (Robin, Nov 12: a plan page never prints it), and a Brackwater
    version where a reply has none, placed directly before Marlpit's so Marlpit's rule holds, only within the role's cap,
    else nothing and `RESEARCH_FULL` fails (the check of 35b545d); and a one-term skills row merged into its neighbour.
    Since issue 76 (Robin, Nov 13) also a role's pin, L21, put first under Software Engineer wherever that role prints,
    and a bank bullet printed as the bank has it tagged with the project that backs it today, so a page from before the
    ledger moved L11 to project-2 still revises. Changes `reply` in place; each change applied, {what, why}, for
    the pass's `layers`."""
    from jobagent.agents import tailor_facts as tf
    applied = role_pins_placed(corpus, reply) + bank_tags_settled(corpus, reply)
    of = lambda bid: {p["id"] for p in corpus.backers.get(bid, [])}
    paper_line = tf.PAPERS_LINE
    if paper_line in [b["id"] for b in reply["bullets"]] and not line_page(reply):   # a research page's (issue 558)
        reply["bullets"][:] = [b for b in reply["bullets"] if b["id"] != paper_line]
        applied.append({"what": f"dropped {paper_line}, the five-papers line, from Research Experience",
                        "why": "a requirement-first page lists the papers themselves; the summary and Publications already say five"})
    research = [i for i, b in enumerate(reply["bullets"]) if role_of(corpus, b["id"]) == "graHeader"]
    feeds = set(corpus.projects[BRACKWATER].get("exemplars", [])) if BRACKWATER in corpus.projects else set()
    if research and not research_full(corpus, reply):   # counted before anything is applied
        ids = [b["id"] for b in reply["bullets"]]
        if feeds and G5 in corpus.bank and G5 not in corpus.held and not feeds & set(ids):
            reca = next((i for i in research if MARLPIT in of(reply["bullets"][i]["id"])), None)
            reply["bullets"].insert(reca if reca is not None else research[-1] + 1, {"id": G5, "projects": [BRACKWATER], "rewrite": None, "facts": []})
            applied.append({"what": f"added {G5}, Brackwater, " + ("directly before Marlpit" if reca is not None else "in Research Experience"),
                            "why": "a Brackwater version prints in Research on every plan page"})
    applied += jobagent_added(corpus, reply)        # Jobigent on every page that has room (issue 556)
    order = plan_order(corpus, reply, posting)
    if order != reply["order"]:
        applied.append({"what": f"set the section order to {', '.join(order)}", "why": f"the title decides it (was {', '.join(reply['order'])})"})
        reply["order"] = order
    return applied + merge_single_rows(corpus, reply)


def plan_failures(corpus: Corpus, reply: dict, posting: dict, company: str | None) -> list[dict]:
    """With the plan (Robin, Nov 10): the order's rules, the plan's citations, every printed bullet serving a requirement
    the plan names (pinned lines aside), and the content rules: published papers only in Research, Marlpit's place, Gannet,
    Driftwood and the thesis only for a requirement about their terms, no overlapping pair, at most three summary sentences.
    Each failure's text says what to do, since the next pass reads it (the rf-final run, Nov 10)."""
    from jobagent.agents import tailor_facts as tf
    out, order = [], reply["order"]
    out += [fail("structure", "order", f"Name sections exactly: {', '.join(tf.SECTIONS)} ('{s}' is not one).") for s in order if s not in tf.SECTIONS]
    if len(set(order)) != len(order):
        out.append(fail("structure", "order", "Name each section once in the order."))
    required = [s for s in tf.REQUIRED if not (s == tf.PUBLICATIONS and line_page(reply))]   # issue 558
    out += [fail("structure", "order", f"Add {s} to the order.") for s in required if s not in order]
    if line_page(reply) and tf.PUBLICATIONS in order:
        out.append(fail("structure", "order", f"Take {tf.PUBLICATIONS} out of the order: this posting cares about no research."))
    if order[:1] != [tf.SUMMARY] or order[-1:] != [tf.SKILLS]:
        out.append(fail("structure", "order", f"Put {tf.SUMMARY} first and {tf.SKILLS} last."))
    if "order_reason" in reply and not reply["order_reason"].strip():   # the brief wording asks none (#133)
        out.append(fail("structure", "order", "Give the order's reason in one sentence."))
    research_title = tf.is_research(posting)
    work = [tf.RESEARCH, tf.PROJECTS, tf.INDUSTRY] if research_title else [tf.INDUSTRY, tf.PROJECTS, tf.RESEARCH]
    if [s for s in order if s in tf.ROLE_SECTIONS] != [s for s in work if s in order]:   # Jobigent's place by title (Robin, Nov 10)
        out.append(fail("structure", "order", f"Order the work sections {', '.join(work)}: "
                                              f"{'a title that says Research' if research_title else 'a title that does not say Research'} reads so."))
    head = tuple(s for s in TAIL[:1] if not (s == tf.PUBLICATIONS and line_page(reply)))
    tail = (*head, SERVICE, TAIL[1]) if SERVICE in order else (*head, TAIL[1])
    if tuple(order[-len(tail):]) != tail:            # Publications never right after Research; Service after it (Robin, Nov 10)
        out.append(fail("structure", "order", f"End the page with {', '.join(tail[:-1])} and then {tail[-1]}." if len(tail) > 1 else
                        f"End the page with {tail[0]}."))
    first = education_first(reply)
    if tf.EDUCATION in order and order != education_placed(order, first is not None):   # page 1, every page (issue 627)
        out.append(fail("structure", "order", f"Put {tf.EDUCATION} directly after {tf.SUMMARY}: {EDUCATION_FIRST[first]}." if first
                        else f"Put {tf.EDUCATION} directly after the first work section, on page 1."))
    view = plan_view(corpus, reply)
    projects = [e["header"] for e in view["entries"] if tf.section_of(e["header"]) == tf.PROJECTS]
    if "projJobAgentHeader" in projects and projects[0] != "projJobAgentHeader":   # on every title (Robin, Nov 10)
        out.append(fail("structure", "projJobAgentHeader", "Put Jobigent's entry first in Projects."))
    printed_sections = {tf.section_of(e["header"]) for e in view["entries"]}
    out += [fail("structure", e["header"], f"Add {tf.section_of(e['header'])} to the order, or drop the bullets under {e['header']}.")
            for e in view["entries"] if tf.section_of(e["header"]) not in order]
    out += [fail("structure", s, f"Give {s} its bullets, or leave it out of the order.") for s in order if s in tf.ROLE_SECTIONS and s not in printed_sections]
    full = tf.RESEARCH in printed_sections and research_full(corpus, reply)
    if full:                                         # Brackwater within the cap (the check of 35b545d)
        out.append(fail("structure", "graHeader", RESEARCH_FULL))
    serving: dict[str, list[str]] = {}               # bullet ID -> the texts of the requirements it serves
    for k, item in enumerate(reply["plan"], 1):
        text = cited_text(item, posting)
        if text is None:
            out.append(fail("structure", f"plan[{k}]", f"Cite plan[{k}] by an ID from the posting's requirement list, or quote the "
                                                        f"posting's own line in `text` ({item['requirement'] or repr(item['text'])} is neither)."))
            continue
        for bid in item["bullets"]:
            serving.setdefault(bid, []).append(text)
    exempt = exempt_from_plan(corpus) | set(jobagent_core(corpus))   # Jobigent's first bullet and J7, code's (issue 556)
    exempt |= set(reply.get(FILLED) or [])            # the bullets code added to fill page 1 (issue 952)
    feeds = set(corpus.projects[BRACKWATER].get("exemplars", [])) if BRACKWATER in corpus.projects else set()
    ids = [b["id"] for b in reply["bullets"]]
    out += [fail("structure", bid, f"Name {bid} under the requirement it serves in the plan, or drop it: a page prints the plan's bullets.")
            for bid in ids if bid not in serving and bid not in exempt and bid not in feeds]   # Brackwater prints on every page (Nov 10)
    terms = plan_terms(corpus)
    for bid in ids:
        projects = {p["id"] for p in corpus.backers.get(bid, [])}
        if role_of(corpus, bid) == "graHeader" and bid not in exempt and not any(corpus.projects[p].get("paper") for p in projects):
            out.append(fail("structure", bid, f"Drop {bid} from Research Experience: it holds published papers only."))
        for p in projects & set(PLAN_GATED):
            if not any(about(text, terms.get(p, [])) for text in serving.get(bid, [])):
                out.append(fail("structure", bid, f"Drop {bid}, or name it under a requirement about {', '.join(terms.get(p, [])[:4])}… "
                                                  f"({p} prints only for one)."))
    research = [b["bank"] for e in view["entries"] if e["header"] == "graHeader" for b in e["bullets"] if b["bank"] not in exempt]   # the papers
    of = lambda bid: {p["id"] for p in corpus.backers.get(bid, [])}
    put_feed = "Put a Brackwater bullet (G5 or G5b) in Research Experience, directly before or after Marlpit."
    if feeds and not full and not any(BRACKWATER in of(bid) for bid in research):
        out.append(fail("structure", "graHeader", put_feed))
    for at, bid in enumerate(research):
        if MARLPIT not in of(bid):
            continue
        before, after = (of(research[at - 1]) if at else set()), (of(research[at + 1]) if at + 1 < len(research) else set())
        if feeds and BRACKWATER not in before | after:  # either before or after Marlpit (Robin, Nov 10)
            out.append(fail("structure", bid, put_feed))
        if not before & set(MARLPIT_AFTER):
            out.append(fail("structure", bid, f"Put {bid} (Marlpit) directly after the Brackwater bullet or the AI-project 11's."))
        if at == len(research) - 1:
            out.append(fail("structure", bid, f"Move {bid} (Marlpit) up: it is never the last paper in Research Experience."))
    for a, b in overlaps(corpus):
        if a in ids and b in ids:
            out.append(fail("structure", b, f"Drop {a} or {b}: they describe the same thing."))
    founders = [bid for bid in ids if bid in corpus.founding]
    if founders and "L17" in ids and not any(about(text, terms.get(MENTORING, [])) for text in serving.get("L17", [])):
        out.append(fail("structure", "L17", f"Drop L17, or name it under a requirement about mentoring or coaching: it prints beside "
                                            f"{founders[0]} only for one."))
    written = not is_version_summary(corpus, reply)  # the version's summary is approved text (Robin, Nov 12)
    if written and (found := CEO.search(" ".join(s["text"] for s in reply["summary"]))):
        out.append(fail("structure", "summary", f"Take the {found[0]} out of the summary: that line lives in L21."))
    out += [fail("structure", f"skills {r['label']}", f"Move a term into the {r['label']} row, or move '{r['terms'][0]}' to another row: "
                                                         "every skills row holds at least two terms.")
            for r in reply["skills"] if len(r["terms"]) == 1   # one the variants place nowhere on the page (the check of b8312c6)
            and not tailor_skills.is_addition(corpus, posting, r["label"], r["terms"][0])]   # a row the posting's skill made (issue 364)
    if written and (count := summary_sentences(reply["summary"])) > MAX_SUMMARY_SENTENCES:
        out.append(fail("structure", "summary", f"Cut the summary to {MAX_SUMMARY_SENTENCES} sentences or fewer (it has {count})."))
    if written and (copied := posting_copy(" ".join(s["text"] for s in reply["summary"]), posting.get("jd_text") or "")):
        out.append(fail("structure", "summary", f'Rewrite the summary from the page\'s bullets in his record\'s words, and put the posting\'s '
                                                f'phrases in the skills rows: it copies the posting ("{copied}").'))
    return out


def words_of(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:['’][a-z]+)?", text.casefold())


def posting_copy(summary: str, jd: str) -> str | None:
    """The first COPY_RUN words in a row the summary shares with the posting, stop words counted, or None: a field name
    like "large language models" is three and passes (Robin, Nov 10)."""
    runs = lambda ws: {tuple(ws[k:k + COPY_RUN]) for k in range(len(ws) - COPY_RUN + 1)}
    said, posted = words_of(summary), runs(words_of(jd))
    return next((" ".join(said[k:k + COPY_RUN]) for k in range(len(said) - COPY_RUN + 1) if tuple(said[k:k + COPY_RUN]) in posted), None)


SENTENCE_END = re.compile(r"[.!?]+(?=\s+[A-Z0-9]|\s*$)")   # a sentence's end: before a capital or a digit, or at the text's end


# Abbreviations set aside before counting (the check of 5aaa69d): every dot of one goes, but at the very end of a text,
# where its last dot also ends the sentence. One inside a text never ends a sentence, so "a Ph.D. Program" stays one; a
# sentence ending in "the U.S." mid-text joins the next, an undercount of one at worst.
ABBREVIATIONS = ("Ph.D.", "M.Sc.", "B.Sc.", "M.S.", "B.S.", "M.A.", "B.A.", "U.S.", "U.K.", "e.g.", "i.e.", "etc.", "vs.",
                 "et al.", "cf.", "approx.", "Inc.", "Ltd.", "Jr.", "Sr.", "Dr.")


def without_abbreviations(text: str) -> str:
    for abbr in ABBREVIATIONS:
        bare = abbr.replace(".", "")
        text = re.sub(rf"(?<!\w){re.escape(abbr)}(?=\s*$)", bare + ".", text, flags=re.I)   # a text's last word: its end stays
        text = re.sub(rf"(?<!\w){re.escape(abbr)}", bare, text, flags=re.I)
    return text


def summary_sentences(summary: list[dict]) -> int:
    """The summary's sentences, counted by their ends across its texts, never by its entries: one entry may hold four
    (the check of c680a21); abbreviations set aside first (the check of 5aaa69d)."""
    return sum(len(SENTENCE_END.findall(without_abbreviations(s["text"].strip()))) or bool(s["text"].strip()) for s in summary)


# The summary as approved (Robin, Nov 12, 19:57): with policy.rewrites false the tailor writes no summary. Every tailored
# page, a plan page or a variant page, prints the summary of the version it routes to, word for word, put there by code.
# Robin changes a summary only through Revise, in his own words: a change naming the summary has the call write one,
# checked as a written summary is, and the page keeps it (`summary_change`, his words) through later Revises.
SUMMARY_ASK = re.compile(r"\bsummar(?:y|ies)\b", re.I)
SUMMARY_CHANGE = "summary_change"                    # on a reply: his words, when his change wrote its summary


def version_summary(corpus: Corpus, variant: str) -> list[dict]:
    """Version `variant`'s summary as its exemplar prints it, one entry per sentence, each tagged with every page project,
    as an approved line is (eval_cases tags a page's summary the same way)."""
    every = [p["id"] for p in corpus.page_projects()]
    return [{"text": s, "projects": list(every)} for s in clarity.summary_sentences(corpus.exemplars[variant]["summary"])]


def is_version_summary(corpus: Corpus, reply: dict) -> bool:
    """Does the reply print its version's summary word for word? Approved text, which the summary's writing rules and its
    judge never read, as a bank bullet's text isn't rewritten (Robin, Nov 12)."""
    variant = reply.get("variant")
    if variant not in corpus.exemplars or SUMMARY_CHANGE in reply:
        return False
    return [" ".join(s["text"].split()) for s in reply.get("summary") or []] == [s["text"] for s in version_summary(corpus, variant)]


def summary_asked(change: str | None) -> bool:
    """Does Robin's change, in his own words, mention the summary? Then the plan call's reply says whether it asks for a
    different one (`summary_asked`, yes or no), and only a yes prints the summary it wrote (fix round 1 of #47)."""
    return bool(change and SUMMARY_ASK.search(change))


def settle_summary(run: "Run", reply: dict) -> list[dict]:
    """With rewrites off, what the page's summary is, set on `reply` in code (Robin, Nov 12): the tailor's own when his
    change asks for one (marked with his words); the one an earlier change of his wrote, on a Revise starting from that
    page; else the version's, word for word. With rewrites on, the tailor's, as before. What code changed, as `applied`:
    at most one line, naming the summary that printed, his written one or the version's, and none when it is the one the
    page already had. A Revise's first pass compares with the page it started from (`run.start_summary`), never the
    call's reply, so the line says what changed on the page (fix round 5 of #79); a later pass, with the reply's."""
    corpus = run.corpus
    rewrites = run.rewrites if run.rewrites is not None else rewrites_enabled()
    if rewrites or reply.get("variant") not in corpus.exemplars:
        return []
    started = getattr(run, "start_summary", None)
    before = started if started is not None and not run.history else reply.get("summary") or []
    flat = lambda summary: [" ".join(s["text"].split()) for s in summary or []]
    his = {"what": "printed the summary your change wrote", "why": "your change asked for a different summary"}
    if summary_asked(run.change) and reply.get("summary_asked") == "yes":   # it mentions the summary and asks to change it
        reply[SUMMARY_CHANGE] = run.change
        return [] if flat(reply["summary"]) == flat(before) else [his]
    if run.own_summary:
        summary, words = run.own_summary
        reply["summary"], reply[SUMMARY_CHANGE] = json.loads(json.dumps(summary)), words
        return []                                    # the summary the page started from: nothing new printed (fix round 6)
    reply.pop(SUMMARY_CHANGE, None)
    fixed = version_summary(corpus, reply["variant"])
    reply["summary"] = fixed
    if not before:                                   # the reply leaves it to code (policy.plan_spares): nothing changed
        return []
    return [] if flat(fixed) == flat(before) else [{"what": f"printed version {reply['variant']}'s summary word for word",
                                                    "why": "with rewrites off, a page prints the summary Robin approved for its version"}]


def plan_clarity(found: list[dict]) -> list[dict]:
    """Layer 3 with the plan: the variant's pins and its publications pairing are the order's to decide (the five-papers
    line by plan_failures), so those two findings go (§2.6, The plan)."""
    return [f for f in found if not (f.get("pinned") and "is pinned to variant" in f["message"])
            and not re.search(r"is a version of pubsAll", f["message"])]


# ---------------------------------------------------------------- compiling


def tectonic() -> str:
    """Tectonic's path. launchd's PATH lacks the build guide's install, so it is
    looked for there too; missing raises before anything is paid for (§2.6)."""
    found = shutil.which("tectonic") or (str(TECTONIC_INSTALLED) if TECTONIC_INSTALLED.is_file() else None)
    if found is None:
        raise RuntimeError(f"tectonic not found on PATH or at {TECTONIC_INSTALLED}; the tailor compiles with it (§2.6)")
    return found


@contextmanager
def out_lock(name: str, *, shared: bool = False):
    """An flock on out/<name>.lock: what the page jobs of several workers write outside their own folders is written by
    one at a time (§2.1, Lanes, What page jobs share; issue 2084). Let go when the block ends or the process dies."""
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / f"{name}.lock", "a") as handle:
        fcntl.flock(handle, fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
        yield


def run_tectonic(tex_path: Path, cached: bool) -> subprocess.CompletedProcess:
    """One Tectonic compile, tried once more on a timeout, which then raises (compile_latex)."""
    command = [tectonic(), "--untrusted", "--keep-logs", "--chatter", "minimal", *(["--only-cached"] if cached else []),
               tex_path.name]
    for attempt in (1, 2):
        try:
            return subprocess.run(command, cwd=tex_path.parent, capture_output=True, text=True,
                                  timeout=COMPILE_TIMEOUT, errors="replace")
        except subprocess.TimeoutExpired as e:
            if attempt == 2:
                e.add_note(f"Tectonic ran past {COMPILE_TIMEOUT}s twice on {tex_path}: "
                           + ("a cache-only compile that never finished" if cached else
                              "it waits on the network when it fetches a package or checks its bundle"))
                raise


def compile_latex(tex_path: Path, *, only_cached: bool = False) -> Compiled:
    """Tectonic on a .tex in its own working directory, beside the two files it
    reads. From its cache first, as many at once as there are pages; only a compile that fails there runs again with the
    network, alone, so no two ever fetch into the cache together and none reads it meanwhile (issue 2084). A timeout is
    the machine's, not the text's: tried once more in-process, since a job retry would repay every model call, and then
    it raises (§2.6). A non-zero exit or a `!` line in the log is the text's, returned as errors. A job you
    cancelled stops before it (§2.1, Cancelling)."""
    jobs.stop_point()
    if only_cached or ONLY_CACHED:                   # never fetches, so it takes no lock
        done = run_tectonic(tex_path, True)
    else:
        with out_lock("tectonic", shared=True):
            done = run_tectonic(tex_path, True)
        if done.returncode != 0:                     # a file the cache lacks, or the text's own error: the network says which
            with out_lock("tectonic"):
                jobs.stop_point()                    # it may have waited for the others' compiles
                done = run_tectonic(tex_path, False)
    pdf_path, log = tex_path.with_suffix(".pdf"), tex_path.with_suffix(".log")
    lines = log.read_text(errors="ignore").splitlines() if log.is_file() else []
    errors = [line for line in lines if line.startswith("!")]
    if done.returncode != 0 and not errors:
        errors = (done.stderr or done.stdout or f"tectonic exited {done.returncode}").strip().splitlines()[-10:]
    return Compiled(pdf_path, log, errors)


def line_counts_hash(corpus: Corpus) -> str:
    """What the counts were measured from: bullets.tex, the layout and the exemplars (§2.6)."""
    digest = hashlib.sha256()
    for name in ("bullets.tex", "resume-common.sty", *(f"{VARIANTS[v]}.tex" for v in sorted(corpus.exemplars))):
        digest.update((corpus.latex / name).read_bytes())
    return digest.hexdigest()


def compiled_pdf(tex_path: Path) -> Path:
    compiled = compile_latex(tex_path)
    if compiled.errors:
        raise RuntimeError(f"measuring {tex_path.name}: {compiled.errors[0]}")
    return compiled.pdf


def measure_lines(corpus: Corpus) -> dict:
    """Compile the bank and the exemplars, and read their printed lines (§2.6): {bullets, variants}.
    A bullet never splits across a page, so the bank's pages measure each one whole."""
    folder = OUT / "work" / "measure"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    for name in ("resume-common.sty", "bullets.tex"):
        shutil.copyfile(corpus.latex / name, folder / name)
    ids = offered_bullets(corpus)                      # every bullet a prompt may offer, L21 too (§2.6)
    letter = sorted(corpus.exemplars)[0]
    preamble = corpus.exemplars[letter]["src"].split("\\begin{document}", 1)[0]
    items = "\n".join(f"  \\cvitem{{\\{corpus.bank[bid][0]}}}" for bid in ids)
    bank = folder / "bank.tex"
    bank.write_text(preamble + "\\begin{document}\n\\begin{cvbullets}\n" + items + "\n\\end{cvbullets}\n\\end{document}\n", encoding="utf-8")
    bullets = pdf.bullet_lines(compiled_pdf(bank))[:len(ids)]
    variants = {}
    for v in sorted(corpus.exemplars):
        tex = folder / f"{VARIANTS[v]}.tex"
        shutil.copyfile(corpus.latex / tex.name, tex)
        variants[v] = pdf.line_count(compiled_pdf(tex))
    shutil.rmtree(folder, ignore_errors=True)
    return {"bullets": dict(zip(ids, bullets)), "variants": variants}


def line_counts(corpus: Corpus) -> dict:
    """measure_lines' result, kept beside its hash so a change to what it read re-measures (§2.6). Measured once however
    many pages ask at once: the first measures under a lock, the rest wait and read what it kept (issue 2084)."""
    stored, current = OUT / "line-counts.json", line_counts_hash(corpus)

    def kept() -> dict | None:
        found = json.loads(stored.read_text(encoding="utf-8")) if stored.is_file() else {}
        return found if found.get("hash") == current else None
    if (found := kept()) is not None:
        return found
    with out_lock("line-counts"):
        if (found := kept()) is not None:            # another worker measured it while this one waited
            return found
        measured = {"hash": current, **measure_lines(corpus)}
        partial = stored.with_suffix(".json.partial")
        partial.write_text(json.dumps(measured, indent=2) + "\n", encoding="utf-8")
        os.replace(partial, stored)                  # whole or not at all: a reader takes no lock
    return measured


def shorter_versions(corpus: Corpus, tex: str, pdf_path: Path) -> list[tuple[str, str, int]]:
    """(the bank bullet, the printed one, lines saved), most saved first: for each
    printed bullet the shortest unprinted bullet with the same projects, leaving a
    paired bullet its partner (§2.6)."""
    counts = line_counts(corpus)["bullets"]
    items = review_inputs.page_items(tex)
    measured = pdf.bullet_lines(pdf_path)
    printed = {bid: lines for (bid, _, _), lines in zip(items, measured)} if len(items) == len(measured) \
        else {bid: counts[bid] for bid, _, _ in items if bid in counts}
    needed = {bid: partners for bid, partners in corpus.pairs.items() if bid in printed}
    swaps, taken = [], set()
    for bid, lines in printed.items():
        same = {p["id"] for p in corpus.backers.get(bid, [])}
        keep_with = next((partners for partners in needed.values() if bid in partners), None)
        options = [c for c in offered_bullets(corpus)
                   if c not in printed and c not in corpus.pairs and {p["id"] for p in corpus.backers[c]} == same
                   and counts[c] < lines and (keep_with is None or c in keep_with)]
        if options:
            shortest = min(options, key=lambda c: counts[c])
            swaps.append((shortest, bid, lines - counts[shortest]))
    swaps.sort(key=lambda s: -s[2])
    chosen = []
    for swap in swaps:
        if swap[0] not in taken:
            taken.add(swap[0])
            chosen.append(swap)
    return chosen


def overflow_message(corpus: Corpus, compiled: Compiled, variant: str) -> tuple[str, int, list[dict]]:
    """How far over the page went, and the swaps on the page that would close it: the message, the lines
    over, and each shorter version it names as {use, for, saves} (§2.6)."""
    counts = line_counts(corpus)
    over = pdf.overflow_lines(compiled.pdf, PAGES)
    tex = compiled.pdf.with_suffix(".tex").read_text(encoding="utf-8")
    named, saved = [], 0
    for shorter, printed_id, lines in shorter_versions(corpus, tex, compiled.pdf):
        if saved >= over:
            break
        named.append({"use": shorter, "for": printed_id, "saves": lines})
        saved += lines
    text = f"over by about {over} line{'s' if over != 1 else ''}, the lines printed past page {PAGES}."
    if named:
        versions = ", ".join(f"{n['use']} for {n['for']} (saves {n['saves']})" for n in named)
        text += f" Shorter bank versions: {versions}."
    if saved < over:
        text += f" Those save {saved} of {over}: cut a bullet, or shorten the summary or a skills row, for the rest."
    return text, over, named


def validate_pdf(compiled: Compiled, *, variant: str, phrases: list[str], corpus: Corpus | None = None,
                 allowed: tuple = ()) -> list[tuple[str, str, str]]:
    """pdf.validate with the page count, the claimed phrases as keywords and, given the corpus, the
    two-page layout read against the .tex that compiled; `allowed` the printed founding bullets,
    lifted from the omit list's founding rules (§2.6)."""
    layout = None
    tex = compiled.pdf.with_suffix(".tex")
    if corpus is not None and tex.is_file():
        layout = {**review_inputs.layout_targets(tex.read_text(encoding="utf-8"), corpus.bank_src, corpus.bank, variant, skills=True),
                  "skills_split": False}         # the model's skills rows: no lone item; a split one is make check's alone (§2.6)
    return pdf.validate(str(compiled.pdf), pages=PAGES, keywords=[" ".join(p.split()) for p in phrases], layout=layout,
                        **({"allowed": allowed} if allowed else {}))   # only a page printing a founding bullet passes any


def check_page(compiled: Compiled, variant: str, phrases: list[str], corpus: Corpus | None = None,
               allowed: tuple = ()) -> list[dict]:
    """Compile errors, then every FAIL line, a page count saying how far over it went
    when the corpus is given, or that a page ending on page 1 is too short. A skip counts as a
    failure: --keep-logs always writes the log."""
    if compiled.errors:
        return [fail("compile", "latex", line) for line in compiled.errors]
    failures = []
    for status, label, detail in validate_pdf(compiled, variant=variant, phrases=phrases, corpus=corpus,
                                                  **({"allowed": allowed} if allowed else {})):
        if status == "pass":
            continue
        message, data = f"{label}{f' ({detail})' if detail else ''}", {}
        if corpus is not None and label.startswith("page count") and pdf.page_count(compiled.pdf) > PAGES:
            text, over, shorter = overflow_message(corpus, compiled, variant)
            message, data = f"{message}: {text}", {"over": over, "shorter": shorter}
        elif label.startswith("page count") and (got := re.search(r"got (\d+)", detail or "")) and int(got[1]) < PAGES:
            message, data = f"{message}: too short, it ends on page 1; add length", {"short": True}   # §2.6
        failures.append(fail("pdf", label, message, **data))
    return failures


# ---------------------------------------------------------------- the model layers


EARLIER_ROLE = "an earlier role: counts toward his industry years; never printed"   # what a summary's judge reads (Robin, Nov 9)


def earlier_roles(corpus: Corpus) -> list[str]:
    """Each `kind: work` role that never prints, as a fact a summary's judge reads: its title and dates, never its employer's
    name, which stays out of every prompt and page; it counts toward the industry years a summary states (Robin, Nov 9; §2.6)."""
    return [f"{role.get('title') or role.get('page_title') or 'Employment'}, {role.get('period')} ({EARLIER_ROLE})."
            for role in corpus.ledger.get("roles") or []
            if role.get("kind") == "work" and role.get("audience", "page") != "page" and role.get("period")]


def role_lines(corpus: Corpus, projects: list[dict], *, summary: bool = False) -> list[str]:
    """Page title, employer and dates of each role at these projects' employers,
    or for a summary of every page role, once each: never a held title or an
    off-page role (§2.6). A summary's also hold each earlier work role that never prints, its title and dates
    without its employer (earlier_roles; Robin, Nov 9)."""
    employers = {p.get("employer") for p in projects}
    lines = []
    for role in corpus.ledger.get("roles") or []:
        employer = role.get("employer")
        tagged = summary or employer in employers or ledger.employer_short(corpus.ledger).get(employer) in employers
        if not tagged or role.get("audience", "page") != "page":
            continue
        lines.append(f"{role.get('page_title') or 'Employment'}, {employer}, {role.get('period')}.")
        lines += [f"{r['title']}, {employer}, {r['period']}." for r in role.get("page_roles") or []]
    return lines + (earlier_roles(corpus) if summary else [])


def facts_block(corpus: Corpus, projects: list[dict], *, summary: bool = False) -> str:
    """Each employer's role periods, every page role's for a summary whatever its
    tags, then each project's employer, period, paper, role and page facts: never
    a held or interview fact (§2.6)."""
    parts = []
    if roles := role_lines(corpus, projects, summary=summary):
        parts.append("Employment dates:\n" + "\n".join(roles))
    for p in projects:
        lines = [f"Project {p['id']}, {p.get('employer', '')}, {p.get('period', '')}."]
        if p.get("paper"):
            lines.append(f"Paper: {p['paper']}")
        lines.append(f"Role: {p.get('role', '')}")
        lines += [f"- {f['id']}: {f.get('text', '')}" for f in p.get("facts", []) if ledger.page_fact(f, p)]
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


class Readers:
    """The judges, each verdict remembered for this run, so a later pass pays only for what changed (§2.6)."""

    def __init__(self, conn: sqlite3.Connection, job_id: int):
        self.conn, self.job_id = conn, job_id
        self.memo: dict[tuple, dict] = {}
        self.models: dict[str, dict] = {}

    def _stamp(self, prompt: str, reply: llm.Reply) -> dict:
        self.models[prompt] = {"model": reply.model, "prompt_hash": reply.prompt_hash}
        return reply.fields

    def rewrite_judge(self, rewrites: str) -> dict:
        """One call per pass, on every rewrite left; the same rewrites again pay nothing (§2.6)."""
        key = ("rewrite_judge", rewrites)
        if key not in self.memo:
            self.memo[key] = self._stamp("rewrite_judge", llm.call("rewrite_judge", conn=self.conn, job_id=self.job_id,
                                                                   reply=RewriteJudgeReply, rewrites=rewrites))
        return self.memo[key]

    def entailment_judge(self, *, project_facts: str, text: str, restatement: str) -> dict:
        key = ("judge", project_facts, text, restatement)
        if key not in self.memo:
            self.memo[key] = self._stamp("entailment_judge", llm.call(
                "entailment_judge", conn=self.conn, job_id=self.job_id, reply=JudgeReply,
                project_facts=project_facts, text=text, restatement=restatement))
        return self.memo[key]


def judge_facts(corpus: Corpus, targets: dict) -> str:
    """The facts of every project on the page, with every page role's period: a reader combines lines,
    so a takeaway is held to all of them, not to the line it points to (§2.6)."""
    wanted = list(dict.fromkeys(p for target in targets.values() for p in target["projects"]))
    return facts_block(corpus, [corpus.projects[p] for p in wanted], summary=True)


def page_targets(corpus: Corpus, reply: dict, labels: dict) -> dict:
    """{line label: {kind, where, new, projects}} for page_read: what each line is, whether the model wrote
    it, and the projects behind it: a rewrite's or a summary sentence's tags, the projects that back a bank
    bullet, for a heading the projects printing under it, and none for a skills row or an education line,
    which come from the exemplar and the closed set and aren't sentences it wrote (§2.6)."""
    by_id, under = {b["id"]: b for b in reply["bullets"]}, blocks(corpus, reply)
    targets = {}
    for label, line in labels.items():
        if line["kind"] == "summary":
            n = line["sentence"]
            targets[label] = {"kind": "summary", "where": f"summary[{n}]", "new": not is_version_summary(corpus, reply),
                              "projects": reply["summary"][n - 1]["projects"]}
        elif line["kind"] == "bullet":
            b, bid = by_id[line["bullet"]], line["bullet"]
            changed = rewritten(corpus, b)
            targets[label] = {"kind": "bullet", "where": bid, "new": changed, "projects": b["projects"] if changed else [p["id"] for p in corpus.backers[bid]]}
        elif line["kind"] == "heading":
            projects = [p["id"] for b in under.get(line["header"], []) for p in corpus.backers[b["id"]]]
            targets[label] = {"kind": "heading", "where": line["text"], "new": False, "projects": list(dict.fromkeys(projects))}
        else:
            targets[label] = {"kind": line["kind"], "where": line["text"], "new": False, "projects": []}
    return targets


def rule_failure(corpus: Corpus, bullet: dict, domain: str, reader: ledger.Reading | None = None) -> tuple[str, str] | None:
    """Why a rewrite can't stand, by the existing rule checks, or None: (check, why). The held values,
    inventory terms, names, numbers, durations and never_say of check_generated, then the tells and
    clarity, and that it cites page facts of the projects it tags (§2.6)."""
    bid, text = bullet["id"], bullet["rewrite"]
    if not text.strip():
        return "structure", "a blank rewrite"
    if bid in corpus.selections:
        return "selection", "a selection is never rewritten"
    backers = [corpus.projects[p] for p in bullet["projects"]]
    known = {f["id"] for p in backers for f in p.get("facts", []) if ledger.page_fact(f, p)}
    strays = [f for f in bullet.get("facts") or [] if f not in known]
    if not bullet.get("facts") or strays:
        return "facts", f"cites {strays} outside its projects' page facts" if strays else "cites no fact"
    if found := ledger.check_generated(bid, text, cited_only(backers, bullet["facts"]), ledger=corpus.ledger, inventory=corpus.inventory,
                                       waivable=corpus.waivable, reader=reader):
        return "claims", "; ".join(found)
    report = ai_tells.check_ai_tells([{"where": bid, "text": text, "kind": "bullet"}])
    if report["hard"]:
        return "ai_tells", "; ".join(f"{h['rule']} '{h['token']}'" for h in report["hard"])
    tech, plain_terms, domain_of = corpus.vocabulary
    if issues := clarity.bullet_issues(text, tech=tech, plain=plain_terms, domain_of=domain_of, domain=domain,
                                         standards=corpus.standards):
        return "clarity", "; ".join(issues)
    if bid in corpus.bank and (lost := citation_lost(corpus.raw_macro(corpus.bank[bid][0]), text)):
        return "citation", lost
    return None


def citation_lost(raw: str, text: str) -> str | None:
    """Why a rewrite of a paper bullet drops what its closing citation links, or None: the venue and, where the paper's
    code is public, "code", each as the bank's citation words it, inside the rewrite's own closing citation (§2.6; the
    check of b2b8c83)."""
    linked = [words for words, _, where in spans(raw) if where == "cite" and words]
    if not linked:
        return None
    cite = CITATION.search(text)
    missing = [w for w in linked if not cite or not re.search(rf"(?<!\w){re.escape(w)}(?!\w)", cite[1])]
    if not missing:
        return None
    return (f"its closing citation keeps {', '.join(repr(w) for w in missing)} as the bank has it, the paper's venue link"
            + (" and its code link" if "code" in missing else ""))


def cited_only(backers: list[dict], facts: list[str]) -> list[dict]:
    """The tagged projects with only the facts a rewrite cites: rule 5 reads those and the projects' role lines, never a
    project's other facts (the check of b2b8c83)."""
    return [{**p, "facts": [f for f in p.get("facts", []) if f.get("id") in facts]} for p in backers]


def never_rewritten(corpus: Corpus) -> set[str]:
    """The pinned lines: J7 and the other entry pins, and every variant's pinned bullets, the five-papers line (G10)."""
    return set(corpus.entry_pins) | {bid for pins in corpus.pinned.values() for bid in pins}


def fall_back(reply: dict, bid: str, check: str, why: str) -> dict:
    """left out of the public code: the working candidate's own material"""
    bullet = next(b for b in reply["bullets"] if b["id"] == bid)
    bullet.update(rewrite=None, facts=[])
    return {"id": bid, "check": check, "why": why}


def rewrites_block(corpus: Corpus, bullets: list[dict]) -> str:
    """The judge's field: each rewrite's before, after, role and cited facts (§2.6)."""
    parts = []
    for b in bullets:
        projects = [corpus.projects[p] for p in b["projects"]]
        facts = [f"- {f['id']}: {f.get('text', '')}" for p in projects for f in p.get("facts", []) if f["id"] in b["facts"] and ledger.page_fact(f, p)]
        parts.append("\n".join([f"## {b['id']}", f"Before: {corpus.bank[b['id']][1]}", f"After: {b['rewrite']}",
                                 *(f"Role: {p.get('role', '')}" for p in projects), "Facts:", *facts]))
    return "\n\n".join(parts)


def judged_fallbacks(corpus: Corpus, reply: dict, readers: Readers) -> list[dict]:
    """One judge call on every rewrite left: anything an After claims that its Before and facts don't,
    or a rewrite the reply leaves out, falls back. The review never decides this (§2.6)."""
    left = [b for b in reply["bullets"] if rewritten(corpus, b)]
    if not left:
        return []
    verdict = {}
    for v in readers.rewrite_judge(rewrites_block(corpus, left))["rewrites"]:   # two verdicts for one ID: any listed claim wins (§2.6)
        verdict.setdefault(v["id"], []).extend(v["unsupported"])
    fallen = []
    for b in left:
        if b["id"] not in verdict:
            fallen.append(fall_back(reply, b["id"], "rewrite_judge", "the judge gave no verdict on it"))
        elif verdict[b["id"]]:
            fallen.append(fall_back(reply, b["id"], "rewrite_judge", "; ".join(c["claim"] for c in verdict[b["id"]])))
    return fallen


def outsider_failures(where: str, read: dict) -> list[str]:
    """The pass rule in the outsider_read prompt's notes, applied in Python."""
    out = []
    if read["what"].strip().lower() == "unclear":
        out.append(f"{where}: outsider read: what it did is unclear")
    out += [f"{where}: outsider read: unclear term '{t}'" for t in read["unclear_terms"]]
    out += [f"{where}: outsider read: two readings of '{a['phrase']}': {' / '.join(a['readings'])}"
            for a in read["ambiguous"] if a["kind"] == "parse"]
    out += [f"{where}: outsider read: what {n['value']} measures is unclear" for n in read["numbers"]
            if n["measures"].strip().lower() == "unclear"]
    return out


def check_readers(corpus: Corpus, reply: dict, readers: Readers) -> tuple[list[dict], list[dict], list[str]]:
    """Layer 4 on the summary, once, and on a sentence that used the waiver: (failures, interview
    prep, warnings). A rewrite is the before-and-after judge's (§2.6). A version's summary, word for word, is approved
    text and makes no call (Robin, Nov 12)."""
    failures, prep, warnings = [], [], []
    if is_version_summary(corpus, reply):
        return failures, prep, warnings
    tags = list(dict.fromkeys(p for s in reply["summary"] for p in s["projects"]))
    verdict = readers.entailment_judge(project_facts=facts_block(corpus, [corpus.projects[p] for p in tags], summary=True),
                                       text=" ".join(s["text"] for s in reply["summary"]), restatement="none")
    failures += judge_failures("summary", verdict)
    for i, s in enumerate(reply["summary"], 1):      # the waiver's attribution: this sentence, its own tags (§2.6)
        backers = [corpus.projects[p] for p in s["projects"]]
        if ledger.used_waiver(s["text"], backers, corpus.waivable):
            verdict = readers.entailment_judge(project_facts=facts_block(corpus, backers, summary=True), text=s["text"], restatement="none")
            failures += judge_failures(f"summary[{i}]", verdict)
    return failures, prep, warnings


def judge_failures(where: str, verdict: dict) -> list[dict]:
    """Any entry fails. One from the restatement is a misread: a reader took
    the text to claim something the facts don't (§2.6)."""
    return [fail("entailment_judge", where,
                 f"{where}: {'misread: a reader took it to say' if u['source'] == 'restatement' else 'not entailed:'}"
                 f" {u['assertion']} ({u['kind']})") for u in verdict["unsupported"]]


def recruiter_review_hook(compiled: Compiled, *, posting: dict, variant: str, corpus: Corpus,
                          conn: sqlite3.Connection, job_id: int, plan: bool = False) -> review.Review:
    """The recruiter review, in-process, as the loop's last evaluator (§2.1, §2.6). `plan`: the page is a plan page,
    so the review is given its entry pins only (`Corpus.pins_of`, issue #26)."""
    return review.review_page(posting_id=posting["id"], letter=variant, tex_path=compiled.pdf.with_suffix(".tex"), pdf_path=compiled.pdf,
                              jd=posting["jd_text"] or "", latex=corpus.latex, conn=conn, job_id=job_id, plan=plan)


# ---------------------------------------------------------------- the prompt's fields


def shown_never_say(corpus: Corpus, phrases: list[str]) -> list[str]:
    """The never_say phrases the prompt may show: none a `forbidden` pattern
    matches or on `prompt_hidden`. Python still enforces every one (§2.6)."""
    return [n for n in phrases if n not in corpus.checks["prompt_hidden"]
            and not any(re.search(rule["pattern"], n, re.I | re.M) for rule in corpus.checks["forbidden"])]


def ledger_field(corpus: Corpus, only: set[str] | None = None) -> str:
    """Page projects and their page facts, as YAML, each with its `name` where it has one (#142). Nothing held and no
    roles[] (§2.6). `only`, the edit pass's slice: those projects alone (issue 351)."""
    keep = ("id", "name", "employer", "period", "paper", "role", "tech", "never_say", "domain", "plain_terms", "page_role")
    projects = []
    for p in corpus.page_projects():
        if only is not None and p["id"] not in only:
            continue
        row = {k: p[k] for k in keep if p.get(k)}
        if shown := shown_never_say(corpus, p.get("never_say") or []):
            row["never_say"] = shown
        else:
            row.pop("never_say", None)
        row["facts"] = [{k: f[k] for k in ("id", "kind", "text") if f.get(k)} for f in p.get("facts", []) if ledger.page_fact(f, p)]
        projects.append(row)
    out = yaml.safe_dump(projects, allow_unicode=True, sort_keys=False, width=1000)
    if skills := record.skills_block(corpus.ledger):   # his own years in a skill, which the summary may state (Robin, Nov 8)
        out += "\n# skills: his own years in each skill; a summary states a skill's years from here only\n" + yaml.safe_dump(
            {"skills": skills}, allow_unicode=True, sort_keys=False, width=1000)
    return out


def offered_bullets(corpus: Corpus) -> list[str]:
    """The IDs the prompt's bank holds: unheld, backed by a page project, L21 included since issue 76 (§2.6)."""
    return [bid for bid in corpus.bank
            if bid not in corpus.held and bid in corpus.backers and re.fullmatch(ledger.BULLET_ID, bid)
            and any(p.get("audience") == "page" for p in corpus.backers[bid])]


def founding_printed(corpus: Corpus, reply: dict) -> tuple:
    """The printed text of each founding bullet on the page, as the bank has it: what the omit list's founding rules
    are lifted for, on every page since issue 76 (§2.6). A rewrite of one fails layer 0 and is never lifted."""
    return tuple(corpus.bank[b["id"]][1] for b in reply["bullets"]
                 if b["id"] in corpus.founding and b["id"] in corpus.bank and not rewritten(corpus, b))


def bank_field(corpus: Corpus) -> str:
    """Every unheld bullet: ID, its projects, the role it prints under, its printed lines, its text; L21 under Software
    Engineer, where it prints first (issue 76, Robin, Nov 13)."""
    counts = line_counts(corpus)["bullets"]
    lines = []
    for bid in offered_bullets(corpus):
        tags = ", ".join(p["id"] for p in corpus.backers[bid])
        lines.append(f"{bid} [{tags}] [{role_of(corpus, bid)}] [{counts[bid]} lines]: {corpus.bank[bid][1]}")
    return "\n".join(lines)


def variants_field(corpus: Corpus) -> str:
    """Each exemplar: its pages and printed lines, summary, bullet IDs by role, skills rows."""
    counts = line_counts(corpus)["variants"]
    parts = []
    for v, e in sorted(corpus.exemplars.items()):
        lines = [f"Variant {v} ({PAGES} pages, {counts[v]} printed lines, {ANCHOR[v]} whole on page 1)",
                 f"Summary: {ledger.plain(e['summary'])}"]
        lines += [f"{header}: {' '.join(ids)}" for header, ids in e["roles"]]
        lines += [f"Skills row {label}: {', '.join(terms)}" for label, terms in e["skills"]]
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def versions_field(corpus: Corpus) -> str:
    """The version groups the prompt names, one '- IDs: what they state' line each, a page line beside its
    bullets; a group whose bullets are all held is left out, and a held bullet is never named (§2.6)."""
    lines = []
    for g in corpus.versions:
        live = [b for b in g["bullets"] if b not in corpus.held]
        if not live or len(live) + len(g["lines"]) < 2:
            continue
        showing = [v for v, e in sorted(corpus.exemplars.items()) if clarity.page_lines(e["src"], [g])]
        also = f", or the line on it that variant{'s' if len(showing) > 1 else ''} {plain.and_list(showing)} already print{'' if len(showing) > 1 else 's'}" if showing \
            else (f", or the page line {plain.and_list(g['lines'])}" if g["lines"] else "")
        allowed = [v for v in g.get("allowed_on", []) if v in showing]
        if allowed:
            also += f" (on {plain.and_list(allowed)} both print, meant together)"
        lines.append(f"- {', '.join(live)}{also}: {g['states']}")
    return "\n".join(lines) or "none"


def pinned_field(corpus: Corpus) -> str:
    """The pins as the prompt names them, "G10 on C and D", one clause per bullet; "none" without any (§2.6)."""
    on: dict[str, list[str]] = {}
    for v in sorted(corpus.pinned):
        for bid in corpus.pinned[v]:
            on.setdefault(bid, []).append(v)
    said = [f"{bid} on {plain.and_list(vs)}" for bid, vs in on.items()]
    said += [f"{bid} at place {at} in {header}, on every page that prints it" for bid, (header, at) in corpus.entry_pins.items()]
    return "; ".join(said) or "none"


def traits_field(corpus: Corpus) -> str:
    rules = (corpus.latex / "cv-rules.md").read_text(encoding="utf-8")
    return "\n\n".join(f"Variant {v}:\n{review_inputs.traits_for(v, rules)}" for v in sorted(corpus.exemplars))


def prompt_fields(corpus: Corpus) -> dict:
    """The tailor_resume prompt's fields above its cache mark, fixed for every posting."""
    return {"ledger": ledger_field(corpus), "bank": bank_field(corpus), "variants": variants_field(corpus),
            "traits": traits_field(corpus), "not_in_inventory": ", ".join(corpus.inventory),
            "working_familiarity": ", ".join(corpus.familiar), "skills_terms": ", ".join(corpus.skill_terms_listed()),
            "selections": ", ".join(sorted(corpus.selections - corpus.held)) or "none", "versions": versions_field(corpus),
            "pinned": pinned_field(corpus), "rewrites": "on" if rewrites_enabled() else "off"}


def revision_field(reply: dict, failures: list[dict]) -> str:
    """The last reply and the failing checks' output, verbatim (§2.6)."""
    shown = {k: v for k, v in reply.items() if k not in ("changes", SUMMARY_CHANGE, "summary_asked", *CODE_KEYS)}   # each pass answers anew   # its reasons are for you, not the next pass (§2.6)
    return "Your reply:\n" + db.to_json(shown) + "\n\nWhat failed:\n" + "\n".join(f"[{f['layer']}] {f['message']}" for f in failures)


def fix_lines(fixes: list[dict]) -> list[dict]:
    """The review's fixes as a revision lists them, verbatim with their bullet IDs (§2.6). `split`, which only
    pairs a swap's halves for the Scorecard, stays out, so the prompt reads as it did before it."""
    return [fail("recruiter_review", f.get("target_id") or "page", db.to_json({k: v for k, v in f.items() if k != "split"}))
            for f in fixes]


def review_revision(reply: dict, fixes: list[dict]) -> str:
    """The last reply and the review's fixes (§2.6)."""
    return revision_field(reply, fix_lines(fixes))


# ---------------------------------------------------------------- the job


def work_dir(job_id: int) -> Path:
    return OUT / "work" / f"job-{job_id}"


def remove_work_dir(job_id: int) -> None:
    """Delete a revise's work folder. A delete that fails is logged with the folder's path and the error, and the
    folder stays: nothing retries it and no row points at it (§2.6)."""
    folder = work_dir(job_id)
    if not folder.exists():
        return
    try:
        shutil.rmtree(folder)
    except OSError as e:
        print(f"work folder {relative(folder)} not deleted: {e}", flush=True)


def relative(path: Path) -> str:
    """A path as application.resume_path holds it: from the repository root when it can be."""
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def file_name() -> str:
    """A page's file name on disk without its extension, <First>_<Last>_Resume, from the profile (apply.named_file; issue
    2573): recruiters see file names, and a generic one reads better (cv-rules.md)."""
    from jobagent.agents import apply
    return apply.named_file("Resume")


def write_tex(corpus: Corpus, tex: str, job_id: int, n: int | str) -> Path:
    """The pass's working directory, with the two files the .tex reads copied in,
    so nothing in config/ is touched (§2.6)."""
    folder = work_dir(job_id) / f"pass-{n}"
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("resume-common.sty", "bullets.tex"):
        shutil.copyfile(corpus.latex / name, folder / name)
    path = folder / f"{file_name()}.tex"
    path.write_text(tex, encoding="utf-8")
    return path


def final_dir(posting_id: int, job_id: int) -> Path:
    """A landing's own folder: nothing already at a resume_path is written over, so until the
    transaction switches the path, the files and the review columns are still one page (§2.6)."""
    final = OUT / "resumes" / f"posting-{posting_id}" / f"job-{job_id}"
    final.mkdir(parents=True, exist_ok=True)
    return final


def retire_pages(posting_id: int, path: str) -> None:
    """After the commit, everything else under the posting's folder: the page this one replaced,
    and anything a stop left. A stop before this leaves only spare files (§2.6)."""
    keep = (ROOT / path).resolve().parent
    for entry in (OUT / "resumes" / f"posting-{posting_id}").iterdir():
        if entry.resolve() != keep:
            shutil.rmtree(entry, ignore_errors=True) if entry.is_dir() else entry.unlink(missing_ok=True)


def place_files(posting_id: int, job_id: int, pdf_path: Path) -> str:
    """Move the page's three files into its own folder; its resume_path (§2.6)."""
    name, final = file_name(), final_dir(posting_id, job_id)
    for suffix in PAGE_FILES:
        os.replace(pdf_path.with_suffix(suffix), final / f"{name}{suffix}")
    return relative(final / f"{name}.pdf")


def copy_files(posting_id: int, job_id: int, pdf_path: Path) -> str:
    """Copy the page's three files into its own folder, each whole, leaving the originals
    so a retry after a crash can copy again; its resume_path (§2.6, §5)."""
    name, final = file_name(), final_dir(posting_id, job_id)
    for suffix in PAGE_FILES:
        partial = final / f"{name}{suffix}.partial"
        shutil.copyfile(pdf_path.with_suffix(suffix), partial)
        os.replace(partial, final / f"{name}{suffix}")
    return relative(final / f"{name}.pdf")


def record_page(conn, posting: dict, path: str, *, model: str, prompt_hash: str, variant: str, columns: dict) -> int:
    """Inside the caller's transaction, update or write the posting's unsent
    application and move the posting. A page's review replaces any earlier one (§1, §2.6), and a new page waits for a
    new morning call: any call the row held is cleared (§1, #155)."""
    unsent = db.unsent_application(conn, posting["id"])
    application_id = unsent["id"] if unsent else db.insert(conn, "application", {"posting_id": posting["id"]})
    db.update(conn, "application", application_id, {"resume_path": path, "tailor_model": model, "tailor_prompt_hash": prompt_hash,
                                                    "morning_call": None, "drop_reason": None, "drop_note": None,
                                                    "morning_call_at": None, **columns})
    db.review_items_on(conn, application_id, columns.get("review"))   # the landed page's review rows name it (§1)
    fresh = db.get(conn, "posting", posting["id"])
    moved = {"state": "tailored"} if fresh["state"] == "queued" else {}   # it may have moved during the calls
    if fresh["variant"] is None:
        moved["variant"] = variant
    if moved:
        db.update(conn, "posting", posting["id"], moved)
    return application_id


def record_stop(history: list[dict], n: int, kept_pass: int, stop: Exception) -> None:
    """left out of the public code: the working candidate's own material"""
    why = getattr(stop, "reason", None) or f"{type(stop).__name__}: {stop}"
    failure = fail("revise_stopped", "page", f"pass {n} stopped, so pass {kept_pass}'s page lands: {why}"[:STOP_CHARS],
                   n=n, kept=kept_pass, why=why[:STOP_CHARS])
    failure["said"] = plain.failure(failure, plain.Names())
    if not history or history[-1]["pass"] != n:
        history.append({"pass": n, "failures": [], "warnings": []})
    history[-1]["failures"].append(failure)


def report_unexpected(history: list[dict], job_id: int, n: int, stop: Exception) -> str | None:
    """A stop that may be a bug goes to the worker's log, stderr under launchd (§8), with
    its traceback, and comes back as the warning its row shows. None for an expected one (§2.6)."""
    if isinstance(stop, EXPECTED_STOPS) or llm.is_api_error(stop):
        return None
    print(f"job {job_id}: pass {n} stopped unexpectedly; the kept page lands", file=sys.stderr)
    traceback.print_exception(stop, file=sys.stderr)
    warning = f"pass {n} stopped on an unexpected {type(stop).__name__}: {stop} (traceback in worker.log)"[:STOP_CHARS]
    history[-1]["warnings"].append(warning)
    history[-1].setdefault("warnings_said", []).append(plain.warning(warning, plain.Names()))
    return warning


def land(conn, posting: dict, job_id: int, compiled: Compiled, reply: llm.Reply, variant: str, columns: dict) -> tuple[int, str]:
    """Move the files into a new folder, then in one transaction switch the application to it,
    this page's review with it, and move the posting; the older page goes after the
    commit. (application id, resume_path). A job you cancelled lands nothing: the check
    runs again under the write lock, so a cancel comes either before the page or after it (§2.1, Cancelling)."""
    jobs.stop_point(conn, job_id)
    path = place_files(posting["id"], job_id, compiled.pdf)
    try:
        with db.transaction(conn):
            jobs.stop_point(conn, job_id)
            application_id = record_page(conn, posting, path, model=reply.model, prompt_hash=reply.prompt_hash,
                                         variant=variant, columns=columns)
    except jobs.Cancelled:
        shutil.rmtree((ROOT / path).parent, ignore_errors=True)
        raise
    retire_pages(posting["id"], path)
    return application_id, path


def accept_review_park(conn, job_id: int) -> dict:
    """Accept anyway: land a parked review's PDF as tailored with its verdict
    `park`, with no model call (§2.6, §5). All of it runs in one transaction, so
    Dismiss and Run again wait, and the work folder goes only after the commit, so
    a retry after a crash copies again. Anything but a parked review with its three
    files still there raises ValueError, and changes nothing."""
    with db.transaction(conn):
        job = db.get(conn, "job", job_id)
        result = job["result"] or {}
        if job["kind"] != "tailor_resume" or job["state"] != "needs_input" or result.get("reason") != REVIEW_PARK:
            raise ValueError("This job is not a parked recruiter review.")
        detail = result["detail"]
        posting = db.get(conn, "posting", job["payload"]["posting_id"])
        if db.sent_application(conn, posting["id"]):
            raise ValueError("This posting has a sent application; its resume can't change.")
        if posting["state"] != "queued":
            raise ValueError(f"This posting is {posting['state']}; it can't land a page.")
        pdf_path = db.file_under(detail["pdf"], OUT)
        if pdf_path is None or not all(pdf_path.with_suffix(suffix).is_file() for suffix in PAGE_FILES):
            raise ValueError(FILES_GONE)
        path = copy_files(posting["id"], job_id, pdf_path)
        application_id = record_page(conn, posting, path, model=detail["tailor_model"], prompt_hash=detail["tailor_prompt_hash"],
                                     variant=detail["variant"], columns=detail["columns"])
        done = {"posting_id": posting["id"], "application_id": application_id, "resume_path": path, "accepted": True,
                "tex_path": str(Path(path).with_suffix(".tex")), "variant": detail["variant"], "passes": len(detail["passes"]),
                "landed_pass": detail["pass"], "layers": detail["passes"], "review_score": detail["columns"]["review_score"],
                "review_verdict": detail["columns"]["review_verdict"],
                "interview_prep": detail.get("interview_prep", []), "models": detail.get("models", {}),
                **({"last_reply": detail["last_reply"]} if detail.get("last_reply") else {})}
        jobs.finish_parked(conn, job_id, done)
        for item in form_successor(conn, application_id):   # a landed page whose form isn't read yet (Robin, Nov 12)
            jobs.enqueue(conn, item["kind"], item["payload"], priority=jobs.CONSOLE_PRIORITY, parent_job_id=job_id)
    retire_pages(posting["id"], path)
    shutil.rmtree(work_dir(job_id), ignore_errors=True)
    return done


@dataclass(frozen=True)
class Page:
    """A pass whose page passed every layer, and what its review said, None when none ran (§2.6)."""
    n: int
    compiled: Compiled
    got: llm.Reply
    report: dict
    prep: list[dict]
    warnings: list[str]
    review: review.Review | None
    review_stopped: str | None = None                # the review's replies wouldn't join: no score, and the keys it named (§2.6)

    @property
    def score(self) -> float:
        return self.review.score


class Run:
    """What one job's passes share: the posting, the corpus, the readers' memo,
    every pass's failures, and the revision the next pass reads (§2.6)."""

    def __init__(self, conn: sqlite3.Connection, job_id: int, posting: dict):
        self.conn, self.job_id, self.posting = conn, job_id, posting
        self.corpus = Corpus()
        self.company = db.posting_company(conn, posting["id"])
        self.jd, self.variant = posting["jd_text"] or "", posting["variant"]
        self.domain = "travel" if TRAVEL.search(self.jd) else ""
        self.ai_asked = ai_asked(self.corpus, posting)   # rule R2: Jobigent on a plan page only for AI work (Robin, Nov 12)
        self.research: dict | None = None            # Jev's research read, asked once a run (page_research, issue 558)
        self.degree: dict | None = None              # Jev's degree read, asked once a run (page_degree, issue 627)
        self.own_summary: tuple | None = None        # a summary Robin's own change wrote on the page a Revise starts from
        self.start_summary: list | None = None       # a Revise's: the summary of the page it starts from (fix round 5 of #79)
        self.fixed = prompt_fields(self.corpus)
        self.planned = llm.tailor_select() == "plan"     # Robin, Nov 10: requirements first, the sections ordered
        self.readers = Readers(conn, job_id)
        self.names = names_reader(conn, job_id)       # the name reader's answers, kept across the job's passes (#72)
        self.history: list[dict] = []
        self.revision = "none"
        self.standing: list[dict] = []               # what every later revision repeats: a Revise's fixes (§2.6)
        self.last_reply: dict | None = None
        self.change: str | None = None               # a Revise's change in Robin's words, None for any other run (issue #37)
        self.rewrites: bool | None = None            # layer 0's rewrites: None reads policy.rewrites; a change runs with them off
        self.pre_applied: list[dict] = []            # what code did before the first pass: a plan page's ticked fixes
        self.restored: list[str] = []                # the bullets code put back to the bank's wording before the first pass
        self.from_triage = False                     # the plan's list is triage's rows (policy.plan_from, issue 2071)
        self.ticked: list[dict] = []                 # a plan page's ticked drops and swaps, which no pass may undo (fix round 1)


def core_texts(posting: dict) -> list[str] | None:
    """The texts the summary's tool rule reads, when the posting's list is the extractor's; else None, and the rule waits
    for one: its core items' while core is judged, else every required item's (review_typed.summary_rule_texts, Robin,
    Nov 9)."""
    if posting.get("requirement_list_source") != "extractor":
        return None
    return review_typed.summary_rule_texts(review.extract.reverify(posting.get("requirement_list") or []))


def unprinted_phrases(pdf_path: Path, phrases: list[str]) -> list[str]:
    """The claimed phrases the page doesn't print, read as pdf.validate's keyword check reads them: in any case, across
    line breaks (§2.6)."""
    flat = re.sub(r"\s+", " ", pdf.text(str(pdf_path), layout=True)).lower()
    return [x for x in phrases if " ".join(x.split()).lower() not in flat]


def plan_page(run: Run, n: int, reply: dict, allowed: tuple, applied: list | None) -> tuple[Compiled, list[dict]]:
    """A plan page compiled and checked (built_plan_page), and the Jobigent entry code put in left off when the page has
    no room for it: when the page with it fails a PDF check the page without it passes, the page without it is the
    pass's, `reply` changed in place and the drop recorded in `applied`, failing nothing (issue 556). With
    policy.plan_spares on, a page whose only failed PDF checks say it is too short keeps its entry and is built once:
    it has room, and the spares fill it (issue 2513)."""
    tried: list = []
    compiled, failures = built_plan_page(run, n, reply, allowed, tried)
    drop = jobagent_droppable(run.corpus, reply)
    if drop and not compiled.errors and any(f["layer"] == "pdf" and not (length_only([f]) and plan_spares()) for f in failures):
        without = json.loads(json.dumps(reply))
        without["bullets"] = [b for b in without["bullets"] if b["id"] not in drop]
        without["order"] = plan_order(run.corpus, without, getattr(run, "posting", None) or {})
        other: list = []
        compiled_without, failures_without = built_plan_page(run, f"{n}-room", without, allowed, other)
        pdf_labels = lambda found: {f["where"] for f in found if f["layer"] == "pdf"}
        if not compiled_without.errors and pdf_labels(failures) - pdf_labels(failures_without):
            reply.clear()
            reply.update(without)
            if applied is not None:
                applied.extend(other + [{"what": f"left off the Jobigent entry ({', '.join(drop)})",
                                         "why": "the page had no room for it (issue 556)", "said": JOBAGENT_ROOM_SAID}])
            return compiled_without, failures_without
    if applied is not None:
        applied.extend(tried)
    return compiled, failures


def built_plan_page(run: Run, n: int | str, reply: dict, allowed: tuple, applied: list | None) -> tuple[Compiled, list[dict]]:
    """A plan page compiled and checked: a skills row whose wrapped line holds one term is reordered
    (`tailor_facts.settle_skills`), each order compiled, the order that clears it kept and recorded in `applied`; every
    failure left says what to do (the check of 35b545d)."""
    from jobagent.agents import tailor_facts as tf
    corpus, built = run.corpus, {}

    def build(rows):
        key = repr(rows)
        if key not in built:
            view = plan_view(corpus, {**reply, "skills": rows})
            built[key] = compile_latex(write_tex(corpus, tf.render(corpus, view, reply["variant"]), run.job_id,
                                                 n if not built else f"{n}-skills{len(built)}"))
        return built[key]

    def drop_unprinted(found):                       # `phrases` is the tailor's own list: code drops what doesn't print (rf-final2)
        if found.errors or not found.pdf.is_file():
            return
        missing = unprinted_phrases(found.pdf, reply["phrases"])
        reply["phrases"] = [x for x in reply["phrases"] if x not in missing]
        if applied is not None:
            applied.extend({"what": f'dropped "{x}" from the claimed phrases', "why": "the page doesn't print it word for word"} for x in missing)

    compiled = build(reply["skills"])
    drop_unprinted(compiled)
    view = plan_view(corpus, reply)
    page = tf.check_page(corpus, compiled, view, allowed)
    if any(f["where"] == tf.SKILLS_LONE for f in page) and not compiled.errors:
        headings = tf.layout(corpus, view)["headings"]

        def lone_of(rows):
            found = build(rows)
            return tf.lone_rows(pdf.page_texts(str(found.pdf)), [r["label"] for r in rows], headings) if not found.errors else {}

        rows, still = tf.settle_skills(reply["skills"], lone_of)
        if rows != reply["skills"]:
            moved = [r["label"] for r, was in zip(rows, reply["skills"]) if r["terms"] != was["terms"]]
            reply["skills"] = rows
            compiled = built[repr(rows)]
            drop_unprinted(compiled)
            view = plan_view(corpus, reply)
            page = tf.check_page(corpus, compiled, view, allowed)
            if applied is not None:
                applied.append({"what": f"reordered the terms of the {', '.join(moved)} row{'s' if len(moved) > 1 else ''}",
                                "why": "a wrapped skills line held one term"})
        if still:
            page = [f for f in page if f["where"] != tf.SKILLS_LONE] + [tf.lone_failure(label, last) for label, last in still.items()]
    return compiled, plan_page_failures(corpus, compiled, view, page)


RENDERED = ("zero LaTeX errors", "nothing taller than a page", "ligatures extract intact", "contact extracts", "every link points",
            "contact link", "Google Scholar is a link", "Driftwood is a link", "every venue tag", "the publications list")


def plan_page_failures(corpus: Corpus, compiled: Compiled, view: dict, page: list[dict]) -> list[dict]:
    """Each compiled-page failure of a plan pass as what the next pass does (the check of 35b545d); its layer, place and
    data kept, so the console's sentences still read them."""
    from jobagent.agents import tailor_facts as tf
    counts = {}
    for e in view["entries"]:
        if e["bullets"] and tf.section_of(e["header"]) in view["order"]:
            counts[e["header"]] = counts.get(e["header"], 0) + len(e["bullets"])
    title = lambda h: review_inputs.role_title(corpus.roles[h]) if h in corpus.roles else h
    out = []
    for f in page:
        label, detail = f["where"], ""
        if f["message"].startswith(f"{label} (") and ")" in f["message"]:
            detail = f["message"][len(label) + 2:f["message"].rindex(")")]
        if f["layer"] == "compile":
            message = f"Write the summary, the rewrites and the skills rows in plain ASCII text, no LaTeX: the page didn't compile ({f['message']})."
        elif label.startswith("page count") and "over" in f:
            over = f["over"]
            shorter, saved = [], 0
            if compiled.pdf.with_suffix(".tex").is_file():
                for use, printed_id, lines in shorter_versions(corpus, compiled.pdf.with_suffix(".tex").read_text(encoding="utf-8"), compiled.pdf):
                    if saved >= over:
                        break
                    shorter.append({"use": use, "for": printed_id, "saves": lines})
                    saved += lines
            longest = max(counts, key=counts.get) if counts else None
            message = (f"Cut about {over} line{'s' if over != 1 else ''} so the page ends on page {PAGES}: drop the weakest bullet of "
                       f"{title(longest)} ({counts[longest]} bullets), or take a shorter version" if longest else
                       f"Cut about {over} line{'s' if over != 1 else ''} so the page ends on page {PAGES}: drop a bullet, or take a shorter version")
            message += (": " + ", ".join(f"{x['use']} for {x['for']} (saves {x['saves']})" for x in shorter) + "." if shorter else ".")
            f = {**f, "shorter": shorter}
        elif label.startswith("page count") and f.get("short"):
            message = (f"Add length so the page reaches page {PAGES}: name a bullet the posting asks for under its requirement in the plan, "
                       f"in a role under {clarity.MAX_PER_ROLE}, or take a longer version.")
        elif label.startswith(f"page {PAGES} holds at least"):
            got = int(m[0]) if (m := re.search(r"\d+", detail)) else 0
            floor = int(m[1]) if (m := re.search(r"holds at least (\d+)", label)) else pdf.MIN_LAST_PAGE_LINES   # 9 without the list (#558, #627)
            message = (f"Add about {floor - got} lines to page {PAGES} (it holds {got}): name another bullet the posting "
                       f"asks for under its requirement in the plan, or take a longer version.")
        elif label == "no page ends on a heading":
            message = (f"Keep a heading off the end of a page ({detail}): add a line above it so it moves to the next page with its "
                       f"bullets, or cut one so its first bullet moves up.")
        elif label == pdf.WHOLE:
            message = (f"Print each section and role whole on one page ({detail}): shorten the one that runs across the break, or cut "
                       f"a line above it so it fits whole on the page before.")
        elif label.endswith("prints whole on page 1"):
            role = label[:-len(" prints whole on page 1")]
            message = (f"Fit {role} whole on page 1 ({detail}): shorten the summary, take a shorter version of one of its bullets, or "
                       f"drop its weakest bullet.")
        elif label == tf.SKILLS_LONE:
            row, last = f.get("row"), f.get("last", detail)
            message = (f"Move a term from the {row} row to another row, or add one to it: no order of its terms keeps its last line "
                       f"(\"{last}\") to two terms or more." if row else
                       f"Give every skills line two terms or more ({detail}): move a term between rows.")
        elif label.startswith("omitted: "):
            message = f"Drop what prints {label[len('omitted: '):]}{f' ({detail})' if detail else ''}: the omit list keeps it off every page."
        elif label.startswith("corrected: "):
            message = f"Write {label[len('corrected: '):]} as the corrections list has it{f' ({detail})' if detail else ''}."
        elif label == "no banned vocabulary":
            message = f"Replace {detail}: banned words never print."
        elif label.startswith("keyword: "):
            message = f"Print {label[len('keyword: '):]} word for word in a bullet or a skills row, or drop it from `phrases`."
        elif label.startswith(RENDERED):
            message = f"Change nothing in the reply for this: {label} is the renderer's check, not the reply's{f' ({detail})' if detail else ''}."
        else:
            message = f["message"]
        out.append({**f, "message": message})
    return out


def rule_layers(corpus: Corpus, reply: dict, *, domain: str, posting: dict,
                reader: ledger.Reading | None = None) -> tuple[list[dict], list[str], dict]:
    """left out of the public code: the working candidate's own material"""
    planned = "plan" in reply
    failures = check_claims(corpus, reply, reader)
    tells, report = check_tells(corpus, reply)
    found = check_clarity(corpus, reply, domain=domain, core=core_texts(posting), themes=PLATFORM_THEMES if planned else ())
    failures += tells + (plan_clarity(found) if planned else found)
    warnings = [f"{w['where']}: {w['rule']}" + (f" '{w['token']}'" if w["token"] else "") for w in report["warn"]]
    warnings += [f"{b['id']}: {w}" for b in reply["bullets"] for w in clarity.bullet_warnings(printed(corpus, b))]   # rule R7
    if len(reply["phrases"]) < MIN_PHRASES and not planned:
        warnings.append(f"phrases: only {len(reply['phrases'])} claimed from the posting, fewer than {MIN_PHRASES}")
    return failures, warnings, report


def checked_page(run: Run, n: int, reply: dict, applied: list | None = None) -> tuple[list[dict], list[str], dict, Compiled]:
    """The posting's skills added to the rows (issue 364), then the rule layers on the reply and its page built and
    checked: (failures, warnings, the tells' report, the compile) (§2.6). While the page overflows two pages, or a wrapped
    skills line holds one term, the last added term goes and the page is built again. `applied` takes what code changed
    (the additions; on a plan page, its skills rows reordered)."""
    added = tailor_skills.add(run.corpus, reply, getattr(run, "posting", None) or {})
    while True:
        did = [] if applied is not None else None    # what code changed on this build only: a dropped build's is no history
        found = page_checked(run, n, reply, did)
        if not added or not skills_overflow(found[0], found[3]):
            break
        tailor_skills.drop_last(reply, added)
    if applied is not None:
        applied.extend(tailor_skills.applied(added) + did)
    return found


def skills_overflow(failures: list[dict], compiled: Compiled) -> bool:
    """Does the page fail what an added skills term can cause: more than two pages, or a wrapped skills line holding one
    term after its orders were tried (issue 364)?"""
    from jobagent.agents import tailor_facts as tf
    for f in failures:
        if f["where"] == tf.SKILLS_LONE:
            return True
        if f["where"].startswith("page count") and not compiled.errors and compiled.pdf.is_file() \
                and pdf.page_count(compiled.pdf) > PAGES:
            return True
    return False


def page_checked(run: Run, n: int, reply: dict, applied: list | None = None) -> tuple[list[dict], list[str], dict, Compiled]:
    """The rule layers on a reply, then its page built and checked (checked_page's one build)."""
    corpus = run.corpus
    planned = "plan" in reply                        # policy.tailor_select plan (Robin, Nov 10)
    failures, warnings, report = rule_layers(corpus, reply, domain=run.domain, posting=getattr(run, "posting", None) or {},
                                             reader=run_names(run))
    allowed = founding_printed(corpus, reply)        # L21's own words, on every page that prints them (issue 76)
    if planned:                                      # the order's page, from the shared blocks (tailor_facts.render)
        compiled, page = plan_page(run, n, reply, allowed, applied)
        if len(reply["phrases"]) < MIN_PHRASES:      # what's left once code dropped the unprinted ones (rf-final2)
            warnings.append(f"phrases: only {len(reply['phrases'])} claimed from the posting, fewer than {MIN_PHRASES}")
        return failures + page, warnings, report, compiled
    tex = render(corpus, reply)
    built = getattr(run, "compile_page", None)       # a run with no job compiles in its own folder (bench-select version, issue 383)
    compiled = built(tex) if built is not None else compile_latex(write_tex(corpus, tex, run.job_id, n))
    return failures + check_page(compiled, reply["variant"], reply["phrases"], corpus, **({"allowed": allowed} if allowed else {})), \
        warnings, report, compiled


def read_pass(run: Run, reply: dict) -> None:
    """One name reader call for the pass (#72, fix round 4): every written sentence its rule checks will read, the
    rewrites' and the summary's, gathered by running them once collecting; sentences read on an earlier pass of the job
    are not read again."""
    gather = run_names(run).collect()
    for bullet in [b for b in reply["bullets"] if rewritten(run.corpus, b)]:
        rule_failure(run.corpus, bullet, run.domain, gather)
    check_claims(run.corpus, reply, gather)
    run.names.read(gather.asked)


def run_names(run) -> ledger.Reading:
    """The run's name reader, made on first use for a run built without one (#72)."""
    if getattr(run, "names", None) is None:
        run.names = names_reader(run.conn, run.job_id) if getattr(run, "conn", None) is not None else ledger.Reading()
    return run.names


def run_pass(run: Run, n: int, *, reviewed: bool, fill: bool = False) -> Page | None:
    """One pass, up to its review when `reviewed`: the Page, or None when a layer failed (§2.6). With `fill`, the
    tailor's own passes, a page that passed its layers has page 1 filled in code before the paid layers and the review
    read it (issue 952). A job you cancelled starts no pass (§2.1, Cancelling)."""
    jobs.stop_point(run.conn, run.job_id)
    corpus, jd, fixed = run.corpus, run.jd, run.fixed
    planned = getattr(run, "planned", False)
    research = page_research(run)                    # Jev's read before the paid call: a missing price or key costs nothing (issue 558)
    degree = page_degree(run)                        # and its degree read, the same way: Education first or not (issue 627)
    if planned:                                      # its own prompt, so tailor_resume.md stays as live runs it (the check of c680a21)
        spares = plan_spares()                       # off: today's request, byte for byte (issue 2023)
        got = llm.call(PLAN_PROMPT, conn=run.conn, job_id=run.job_id, reply=SparePlanReply if spares else PlanReply,
                       lean=spares, ledger=fixed["ledger"], bank=fixed["bank"],
                       variants=fixed["variants"], traits=fixed["traits"], not_in_inventory=fixed["not_in_inventory"],
                       working_familiarity=fixed["working_familiarity"], skills_terms=fixed["skills_terms"], selections=fixed["selections"],
                       versions=fixed["versions"], pinned=fixed["pinned"], rewrites=fixed["rewrites"], company=run.company or "",
                       title=run.posting["title"] or "", jd=jd, variant=run.variant or "none given: choose one by the routing table",
                       requirements=requirements_field(run.posting, corpus), revision=run.revision,
                       change=run.change or "none")
    else:
        got = llm.call("tailor_resume", conn=run.conn, job_id=run.job_id, reply=TailorReply, ledger=fixed["ledger"], bank=fixed["bank"],
                       variants=fixed["variants"], traits=fixed["traits"], not_in_inventory=fixed["not_in_inventory"],
                       working_familiarity=fixed["working_familiarity"], skills_terms=fixed["skills_terms"], selections=fixed["selections"], versions=fixed["versions"], pinned=fixed["pinned"], rewrites=fixed["rewrites"], company=run.company or "",
                       title=run.posting["title"] or "", jd=jd, variant=run.variant or "none given: choose one by the routing table",
                       revision=run.revision)
    reply = run.last_reply = got.fields
    own = json.loads(json.dumps(reply))               # the pass's own reply, before code touches it (the check of 35b545d)
    said = {"change": run.change} if run.change else {}   # his words, on each pass they reached (issue #37)
    if not run.history and run.restored:             # put back to the bank's wording before the first pass (fix round 1)
        said["restored"] = run.restored
    if planned and run.change and (refused := (reply.get("change_refused") or "").strip()):   # the tailor can't follow it: no page lands
        run.history.append({"pass": n, "failures": [], "warnings": [], **said, "change_refused": refused, "reply": own})
        raise ChangeRefused(refused)
    if getattr(run, "from_triage", False):
        cite_words(reply, run.posting)
    reply["research"] = research                     # Jev's read, once a run: Publications or the one line (issue 558)
    applied = education_rule(reply, degree)          # the degree read on the reply, before the order is set (issue 627)
    applied += apply_plan_rules(corpus, reply, run.posting) if planned else []   # what a rule decides, code does (rf-final)
    applied += settle_summary(run, reply)            # with rewrites off, the version's summary word for word (Robin, Nov 12)
    applied += publications_rule(corpus, reply, reply["research"])   # after the summary: it picks G10 or G10b (issue 558)
    failures = check_structure(corpus, reply, variant=run.variant, jd=jd, shaped=not planned, rewrites=run.rewrites)
    if planned:
        failures += plan_failures(corpus, reply, run.posting, run.company) + undone_fixes(corpus, reply, run.ticked)
    elif run.ticked:                                 # a variant page's moves applied in code: no pass undoes them (issue #96)
        failures += undone_fixes(corpus, reply, run.ticked)
    compiled = report = None
    prep, warnings, fallbacks = [], [], []
    if not failures:                                 # nothing below can read a reply that failed its structure
        read_pass(run, reply)                         # the pass's written sentences, read for names in one call (#72)
        for bullet in [b for b in reply["bullets"] if rewritten(corpus, b)]:   # a rewrite that fails falls back in this pass (§2.6)
            if failed := rule_failure(corpus, bullet, run.domain, run_names(run)):
                fallbacks.append(fall_back(reply, bullet["id"], *failed))
        failures, warnings, report, compiled = checked_page(run, n, reply, applied)
    judged = not failures
    if not failures and (fallen := judged_fallbacks(corpus, reply, run.readers)):   # the page changed: every rule check again, as on a first build (§2.6)
        fallbacks += fallen
        failures, warnings, report, compiled = checked_page(run, n, reply, applied)
    spared = None
    if fill and planned and length_only(failures) and plan_spares():   # a short page filled from Opus's spares (issue 2023)
        spared = spared_page(run, n, reply, compiled, rewrites=run.rewrites)
        if spared.filled:
            reply.clear()
            reply.update(spared.reply)
            failures, warnings, report, compiled = spared.payload
            applied += spared.applied
            if not judged and (fallen := judged_fallbacks(corpus, reply, run.readers)):   # a short page's rewrites weren't judged yet
                fallbacks += fallen
                failures, warnings, report, compiled = checked_page(run, n, reply, applied)
    if not failures and fill:                        # page 1 filled in code, before anything reads the page (issue 952)
        filled = filled_page(run, n, reply, compiled, rewrites=run.rewrites)
        if filled.changed:
            reply.clear()
            reply.update(filled.reply)
            failures, warnings, report, compiled = filled.payload
        applied += filled.applied
        warnings = [*warnings, *filled.warnings]
    if not failures:                                 # the paid layers run only on a page that could be sent
        failures, prep, more = check_readers(corpus, reply, run.readers)
        warnings += more
    entry = {"pass": n, "failures": failures, "warnings": warnings, **({"fallbacks": fallbacks} if fallbacks else {}),
             **({"applied": applied} if (applied := [*(run.pre_applied if len(run.history) == 0 else []), *applied]) else {}), **said,
             "placed": placed(corpus, reply), "changes": reply.get("changes") or [], "reply": own,
             **({"spares": spared.record} if spared else {})}
    run.history.append(entry)
    plain.annotate(entry, view_names(corpus, reply))   # each line's sentence, stored beside it (§2.6)
    if failures:
        run.revision = revision_field(reply, failures + run.standing)
        return None
    read, stopped = review_pass(run, compiled, reply) if reviewed else (None, None)
    return Page(n, compiled, got, report, prep, warnings, read, stopped)


def review_pass(run: Run, compiled: Compiled, reply: dict) -> tuple[review.Review | None, str | None]:
    """The review of the page `reply` built, once it passed every layer, written onto the pass's `layers` entry: (the
    review, None), or (None, why no score landed) (§2.6)."""
    read = stopped = None
    try:
        read = recruiter_review_hook(compiled, posting=run.posting, variant=reply["variant"], corpus=run.corpus, conn=run.conn,
                                     job_id=run.job_id, plan="plan" in reply)
        run.history[-1]["review"] = read.stored
    except review.Unjoined as stop:               # asked again already: no score lands, and no paid pass runs again (§2.6)
        stopped = (getattr(stop, "reason", None) or str(stop))[:STOP_CHARS]
        run.history[-1]["review_stopped"] = stopped
        run.history[-1]["review_stopped_said"] = f"The review's replies didn't read every bullet once ({stopped}), so this page has no score."
    except jobs.NeedsInput as stop:               # rule 8's exception: a page that passed every layer lands with no score (build 7.3)
        if stop.reason != review.REVIEW_CAP:
            raise
        stopped = review.REVIEW_CAP
        run.history[-1]["review_stopped"] = stopped
        run.history[-1]["review_stopped_said"] = (f"The review reached its cap of {stop.detail['cap']} calls, so this page, "
                                                  "which passed every layer, has no score.")
    return read, stopped


def page_models(run: Run, page: Page) -> dict:
    tailor_prompt = PLAN_PROMPT if "plan" in page.got.fields else "tailor_resume"
    models = {tailor_prompt: {"model": page.got.model, "prompt_hash": page.got.prompt_hash}} if page.got.model else {}
    models.update(run.readers.models)                # a version page: no call wrote it, so no tailor model (issue 383)
    if page.review is not None:
        models["recruiter_review"] = {"model": page.review.columns["review_model"], "prompt_hash": page.review.columns["review_prompt_hash"]}
    return models


def page_columns(page: Page) -> dict:
    """The application's review columns for a landed page: its review, or none,
    so an earlier page's scorecard never stays on a new page (§1, §2.6)."""
    return page.review.columns if page.review is not None else review.NO_REVIEW


def landing_parts(run: Run, page: Page, application_id: int) -> dict:
    """What a page's result holds wherever its files end up: a waiting page's are still to be placed (§2.6)."""
    reply = page.got.fields
    return {"posting_id": run.posting["id"], "application_id": application_id, "variant": reply["variant"], "passes": len(run.history),
            "landed_pass": page.n, "review_score": page.review.score if page.review else None,
            "review_verdict": page.review.verdict if page.review else None,
            "bullets": [{"id": b["id"], "rewritten": rewritten(run.corpus, b), "projects": b["projects"]} for b in reply["bullets"]],
            "summary": reply["summary"], "skills": reply["skills"], "phrases": reply["phrases"],
            "warnings": list(page.warnings), "warnings_said": [plain.warning(w, view_names(run.corpus, reply)) for w in page.warnings],
            "interview_prep": page.prep,
            "contraction_rate": page.report["contraction_rate"],
            "models": page_models(run, page)}


def landed_result(run: Run, page: Page, application_id: int, path: str) -> dict:
    """The job's result for a page that landed (§2.6). `last_reply` is what a later Revise starts from."""
    return {**landing_parts(run, page, application_id), "resume_path": path, "tex_path": str(Path(path).with_suffix(".tex")),
            "last_reply": page.got.fields, "layers": run.history}


def rewrites_enabled() -> bool:
    """policy.rewrites: may the tailor rewrite a bank bullet? Off, today's bank-only rule (§2.6, §7)."""
    return llm.policy()["rewrites"]


def review_in_tailor() -> bool:
    """policy.review_in_tailor: does the loop review each page itself? (§2.6, §7)"""
    return llm.policy()["review_in_tailor"]


def tailor_resume(payload: dict, *, conn: sqlite3.Connection, job_id: int) -> dict:
    """The loop (§2.6), and for a chain job its review after it, where one follows (review_follows: by default only a
    page the version route built, issue 2019): a landed page, or on a re-run a tailored posting whose unsent page has no
    review and none pending (db.chain_review), enqueues review_resume, from state. Nothing enqueues a revise (§2.1, The
    chain)."""
    result = tailor_loop(payload, conn=conn, job_id=job_id)
    enqueue = []
    if payload.get(db.CHAIN) is True and (found := db.chain_review(conn, result.get("posting_id"))):
        page = db.unsent_application(conn, found["posting_id"])
        # This job isn't done yet, so no done job says it built a version page: its result does, or, on a re-run after a
        # crash, the page in this job's own folder that no model wrote.
        mine = result.get("built") == VERSION or (page["tailor_model"] is None and Path(page["resume_path"]).parent.name == f"job-{job_id}")
        if mine or review_follows(conn, found["posting_id"], page["resume_path"]):
            enqueue.append({"kind": "review_resume", "payload": found})
    if result.get("skipped") in (None, "tailored"):   # a landed page whose form isn't read yet, chain or not (Robin, Nov 12)
        enqueue += form_successor(conn, result.get("application_id"))
    return {**result, "enqueue": enqueue} if enqueue else result


def knockout_check(conn: sqlite3.Connection, posting: dict, job_id: int, payload: dict) -> list[dict]:
    """The must-have knockouts (§2.6, The review, typed: Knockouts; build 7.6), with the typed engine only, before anything
    else is paid for: the posting's list extracted first where policy asks, then checked in code against the record
    (verify/knockouts.py). A posting the check passes has its old knockout cleared; "Tailor anyway" (`skip_knockout`)
    skips the check and keeps the flag. Returns the knockouts, empty when there are none or the check is off."""
    if payload.get("skip_knockout") or llm.review_engine() != "typed":
        return []
    items = review.posting_list(conn, posting["id"], posting["jd_text"], job_id)
    found = knockouts.knockouts(items, profile=record.profile_record(llm.PROFILE_PATH),
                                claims=llm.load_yaml((CONFIG / "claims.yaml").read_text(encoding="utf-8")))
    if found:
        back = "triaged" if posting.get("triage_verdict") else "discovered"   # never triaged: back untriaged (22e8b23)
        db.update(conn, "posting", posting["id"], {"knockout": {"items": found, "at": db.now(conn), "skipped": None}, "state": back})
    elif (posting.get("knockout") or {}).get("items"):
        db.update(conn, "posting", posting["id"], {"knockout": {}})
    return found


def tailor_loop(payload: dict, *, conn: sqlite3.Connection, job_id: int) -> dict:
    """The loop (§2.6). A re-run repeats nothing that landed (P3): a posting
    already tailored returns what it has, and one that moved on is left alone."""
    posting = db.get(conn, "posting", payload["posting_id"])
    posting_id = posting["id"]
    if db.sent_application(conn, posting_id):        # a résumé already sent never changes (§1)
        return {"posting_id": posting_id, "skipped": "sent_application"}
    if posting["state"] == "tailored":
        unsent = db.unsent_application(conn, posting_id)
        return {"posting_id": posting_id, "skipped": "tailored",
                **({"application_id": unsent["id"], "resume_path": unsent["resume_path"]} if unsent else {})}
    if posting["state"] != "queued":
        return {"posting_id": posting_id, "skipped": posting["state"]}
    if not (posting["jd_text"] or "").strip():       # the review could never read it, so nothing is paid for (§2.6)
        return {"posting_id": posting_id, "skipped": "no_posting_text"}
    file_name()                                      # a profile with no name stops here, before anything is paid for (issue 2573)
    from_triage = plans_from_triage(posting)         # no extraction call, so no must-have check (issue 2071)
    if not from_triage and (found := knockout_check(conn, posting, job_id, payload)):   # a flag, never a rejection: back to triaged (rule 1)
        return {"posting_id": posting_id, "skipped": "knockout", "knockout": found}
    posting = db.get(conn, "posting", posting_id)    # as the check left it: a list it extracted is the one every pass reads (issue #65)
    if from_triage:
        posting = with_triage_list(conn, posting, job_id)
    listed_by = {"plan_from": "triage", "must_have_check": MUST_HAVE_SKIPPED} if from_triage else {}   # on the job's record
    tectonic()                                       # before anything is paid for
    passes = llm.policy()["tailor_passes"]
    reviewed = review_in_tailor()
    shutil.rmtree(work_dir(job_id), ignore_errors=True)
    run = Run(conn, job_id, posting)
    run.from_triage = from_triage
    history = run.history
    unexpected: str | None = None                    # a stop that may be a bug, for the row's warning (§2.6)
    kept: Page | None = None                         # the page a revise was spent on; one per run (§2.6)
    version_failed: dict | None = None               # the version page's failed check, before the plan route (issue 383)

    def finish(page: Page) -> dict:
        application_id, path = land(conn, posting, job_id, page.compiled, page.got, page.got.fields["variant"], page_columns(page))
        shutil.rmtree(work_dir(job_id), ignore_errors=True)
        result = {**landed_result(run, page, application_id, path), **listed_by}
        if version_failed:
            result["version_failed"] = version_failed
        if page.review_stopped:                      # no score landed; the keys it named stay on the result (§2.6)
            result["review_stopped"] = page.review_stopped
        if unexpected:
            result["warnings"].append(unexpected)
            result.setdefault("warnings_said", []).append(plain.warning(unexpected, plain.Names()))
            result["unexpected_stop"] = unexpected
        return result

    def settle(page: Page) -> dict:
        """Land the page, or park with its scorecard when its review is under 60 (§2.6)."""
        if page.review.verdict != "park":
            return finish(page)
        raise jobs.NeedsInput(REVIEW_PARK, detail={
            "columns": page.review.columns, "pdf": relative(page.compiled.pdf), "pass": page.n, "variant": page.got.fields["variant"],
            "tailor_model": page.got.model, "tailor_prompt_hash": page.got.prompt_hash, "last_reply": page.got.fields,
            "interview_prep": page.prep, "models": page_models(run, page)})

    try:
        first = 1
        if llm.tailor_select() == VERSION:           # the posting's version as it stands: no model call (issue 383)
            jobs.stop_point(conn, job_id)
            if (page := version_pass(run)) is not None:
                return {**finish(page), "built": VERSION}
            version_failed = version_failure(run)    # today's plan route instead, saying which check failed
            run.planned, first = True, len(history) + 1
        for n in range(first, first + passes):
            jobs.write_progress(conn, job_id, **{"pass": n - first + 1, "passes": passes})   # "Pass 2 of 3" (issue 457)
            try:
                page = run_pass(run, n, reviewed=reviewed, fill=True)
            except Exception as stop:                    # NeedsInput and Defer included: a kept page lands as revise (§2.6)
                if kept is None:
                    raise
                record_stop(history, n, kept.n, stop)
                unexpected = report_unexpected(history, job_id, n, stop)
                return settle(kept)
            if page is None:
                continue
            if page.review is None and kept is not None:   # the revise pass's review wouldn't join: the reviewed page it set out from (§2.6)
                return settle(kept)
            if page.review is None:                      # the review is off, or its replies wouldn't join: it lands with no score (§2.6)
                return finish(page)
            if kept:                                     # the revise is spent: the better page, whatever it says (§2.6)
                return settle(review.after_revise(kept, page))
            fixes = review.usable_fixes(page.review, [(b["id"], printed(run.corpus, b)) for b in page.got.fields["bullets"]], run.corpus.selections, printed_role(run.corpus), run.corpus.versions,
                                       run.corpus.pins_of(page.got.fields), run.corpus.exclusive, fixed=frozenset(run.corpus.entry_pins)) \
                if page.review.verdict == "revise" and n < first + passes - 1 else []
            if not fixes:
                return settle(page)
            kept = page
            run.revision = review_revision(page.got.fields, fixes)
        if kept:                                         # the revise pass never passed: the page it set out from (§2.6)
            return settle(kept)
        raise jobs.NeedsInput("tailor_passes", detail={"last_reply": run.last_reply})
    except jobs.NeedsInput as parked:                # for any reason: it keeps every pass, the last reply and the working folder (§2.6)
        parked.detail = {"last_reply": run.last_reply, **(parked.detail or {}), "passes": history, "work_dir": relative(work_dir(job_id)), **listed_by,
                         **({"version_failed": version_failed} if version_failed else {})}
        raise
    except jobs.Cancelled:                           # you cancelled it: no page, and no folder kept for one (§2.1, Cancelling)
        shutil.rmtree(work_dir(job_id), ignore_errors=True)
        raise


# ---------------------------------------------------------------- page 1 filled, in code (issue 952)

FILL_LIMIT = pdf.PAGE_ONE_EMPTY                      # body lines page 1 may leave empty at its foot (Robin, Dec 5)
SENIOR_HEADER, ENGINEER_HEADER = "northwindSeniorHeader", "northwindEngHeader"
SENIOR_FLOOR = 4                                     # Senior Software Engineer's bullets on every page (Robin, Dec 5)
FILL_BUILDS = 24                                     # compiles one page's fill may spend, a hard cap (rule 8's spirit)
FILLED = "filled"                                    # the reply's key: the bullets the fill added, code's, in no plan item
LENGTHENED = "lengthened"                            # the reply's key: each [printed, longer] the fill swapped (issue 1018)
FILL_WHY = "page 1 left {n} lines empty at its foot, over the limit of {limit} (issue 952)"
SENIOR_WHY = "Senior Software Engineer printed {n} bullets, under {floor} (issue 952)"
FILL_SHORT = "page 1 leaves {n} lines empty at its foot, over the limit of {limit}: {why}"
NO_ROOM = "no other bank bullet of its roles fits there"
NO_BULLET = "its roles have no other bank bullet the page's rules allow"
RESEARCH_HEADER = "graHeader"                        # Graduate Research Assistant, the research role
TRIM_FLOOR = 4                                       # the research role's bullets the trim tries first, at the least (Robin, Dec 5)
TRIM_FALLBACK = 2                                    # where 4 can't fit, 3, then 2, never fewer (issue 1018, Robin, Dec 6)
TRIM_SHORT = ("Graduate Research Assistant prints on page 1 with its {n} strongest bullet{s}: {floor} did not fit "
              "(issue 1018, Robin, Dec 6)")             # the page-check line for a fallback count
LONGER_WHAT = "swapped {out} for {new}, its longer version, in {role}"
LONGER_WHY = "page 1 left {n} lines empty at its foot, over the limit of {limit}: a longer version fills it (issue 1018)"
TRIM_WHY = ("the posting cares about no research: Graduate Research Assistant prints whole on page 1 with its {n} strongest "
            "bullet{s} for this posting, and the full publications list on page 2 (issue 952, Robin, Dec 5)")
SENIOR_SHORT = ("Senior Software Engineer prints {n} bullets, under {floor}: no other bank bullet of the role fits without "
                "pushing a pinned entry or Education off page 1 or breaking a check")
TRIM_RESEARCH_WHY = ("page 1 left lines empty: Graduate Research Assistant prints whole on page 1 with its {n} strongest "
                     "bullet{s} for this posting (issue 994, Robin, Dec 6)")   # a research page: its list prints as before
TRIM_MOVED = "moved Graduate Research Assistant to page 1 with {n} bullet{s}"   # the record's line, and the dry run's (issue 994)
RAISE_ORDER = ("Projects", "Skills")                 # what moves up to page 1's foot, whole, in this order (Robin, Dec 6)
RAISE_WHAT = "moved {section} up to page 1's foot"
RAISE_WHY = ("page 1 left {n} lines empty at its foot, over the limit of {limit}: the next whole section on page 2 that "
             "fits prints there, ahead of {before} (issue 994, Robin, Dec 6)")
NO_RAISE = "no section on page 2 fits whole at its foot"
LEFT_EMPTY = "page 1 leaves {n} line{s} empty at its foot"   # the dry run's line for a page within the limit (issue 994)


@dataclass
class Fill:
    """What filling a page did (issue 952): the reply and compile it ends with, its `applied` lines, its warnings (the
    page-check lines), page 1's empty lines before and after, the bullets added, and the last kept build's own result."""
    reply: dict
    compiled: "Compiled"
    applied: list
    warnings: list
    before: int | None = None
    after: int | None = None
    added: list = field(default_factory=list)
    payload: object = None
    trimmed: list = None                             # the research role's bullets dropped so it prints on page 1 (step 5)
    raised: list = None                              # the sections moved up to page 1's foot, {section, before} (issue 994)
    lengthened: list = field(default_factory=list)   # the longer versions swapped in, each (printed, longer) (issue 1018)

    @property
    def changed(self) -> bool:
        """Did the fill change the page: a bullet added, the research role trimmed onto page 1 (#955's review), a
        section moved up (issue 994), or a bullet swapped for its longer version (issue 1018)?"""
        return bool(self.added or self.trimmed or self.raised or self.lengthened)

    @property
    def warnings_short(self) -> bool:
        """Does a warning say page 1 is over the limit (FILL_SHORT), so its empty lines are named already (issue 994)?"""
        return any(w.startswith("page 1 leaves ") for w in self.warnings)


def role_ids(corpus: Corpus, reply: dict, header: str) -> list[str]:
    """The IDs the page prints under `header`, in order."""
    return [b["id"] for b in reply["bullets"] if b["id"] in corpus.backers and role_of(corpus, b["id"]) == header]


def fill_candidates(corpus: Corpus, reply: dict, header: str) -> list[str]:
    """The bullets a fill tries under `header`, in its order (issue 952): first those the page's plan ranked for a
    requirement and left out, then the variant's for the role in their order, then the rest of the role's bank in bank
    order; never one the page prints, a held one or one no page project backs."""
    shown = {b["id"] for b in reply["bullets"]}
    planned = [bid for item in reply.get("plan") or [] for bid in item.get("bullets") or []]
    roles = (corpus.exemplars.get(reply.get("variant")) or {}).get("roles") or []
    variant = [bid for h, ids in roles if h == header for bid in ids]
    out: list[str] = []
    for bid in [*planned, *variant, *corpus.bank]:
        if bid in shown or bid in out or bid in corpus.held or bid not in corpus.backers or bid not in corpus.bank:
            continue
        if role_of(corpus, bid) == header and any(p.get("audience") == "page" for p in corpus.backers[bid]):
            out.append(bid)
    return out


def page_one_roles(corpus: Corpus, reply: dict, first: str) -> list[str]:
    """The roles and entries page 1 prints (`first`, its text), Senior Software Engineer first, then Software Engineer,

left out of the public code: the working candidate's own material
"""
    flat = pdf.squeezed(first)
    shown = blocks(corpus, {"bullets": [b for b in reply["bullets"] if b["id"] in corpus.backers]})
    on = [h for h, bs in shown.items() if pdf.squeezed(printed(corpus, bs[0]))[-40:] in flat]
    return sorted(on, key=lambda h: (h != SENIOR_HEADER, h != ENGINEER_HEADER, on.index(h)))


def protected_texts(corpus: Corpus, reply: dict, tex: str) -> list[str]:
    """What the Senior Software Engineer fill may never push off page 1 (issue 952): Education (its heading and first
    school, as the layout check reads it), each pin the page prints (L21, J7, the publications line) and the Jobigent
    entry's bullets."""
    out = [education[1]] if (education := review_inputs.education_target(tex, corpus.bank_src)) else []
    pins = corpus.pins_of(reply) | corpus.founding | set(corpus.entry_pins)
    for b in reply["bullets"]:
        if b["id"] in corpus.backers and (b["id"] in pins or role_of(corpus, b["id"]) == JOBAGENT_HEADER):
            out.append(printed(corpus, b))
    return out


def page_one(built: "Compiled | None") -> tuple[str, int] | None:
    """A try's page 1, (its text, its empty lines at the foot), or None when the try built no PDF a reader can read:
    a failed try, never a failed pass (issue 952)."""
    if built is None or built.errors or not built.pdf.is_file():
        return None
    try:
        return (pdf.page_texts(str(built.pdf)) or [""])[0], pdf.page_one_empty(str(built.pdf))
    except PdfError:
        return None


def research_strength(corpus: Corpus, reply: dict) -> list[str]:
    """The research role's printed bullets, strongest for this posting first (issue 952, Robin, Dec 5): the plan's order
    where the page has a plan, else the variant's, then the rest in print order."""
    ids = role_ids(corpus, reply, RESEARCH_HEADER)
    if reply.get("plan"):
        ranked = [bid for item in reply["plan"] for bid in item.get("bullets") or []]
    else:
        roles = (corpus.exemplars.get(reply.get("variant")) or {}).get("roles") or []
        ranked = [bid for h, bs in roles if h == RESEARCH_HEADER for bid in bs]
    first = [bid for bid in dict.fromkeys(ranked) if bid in ids]
    return first + [bid for bid in ids if bid not in first]


def longer_versions(corpus: Corpus, reply: dict, header: str) -> list[tuple[str, str]]:
    """The swaps that lengthen `header`'s printed bullets (issue 1018): for each, in print order, every bullet of a
    version group it is in (claims.yaml `versions`) whose bank text is longer, longest first, as (printed, longer); never
    a pin, a publications line, a held or unbacked bullet, or one the page prints."""
    shown = {b["id"] for b in reply["bullets"]}
    pins = corpus.pins_of(reply) | corpus.founding | set(corpus.entry_pins) | set(PAPERS_LINES)
    size = lambda bid: len(pdf.squeezed(corpus.bank[bid][1]))
    out: list[tuple[str, str]] = []
    for bid in role_ids(corpus, reply, header):
        if bid in pins or bid not in corpus.bank:
            continue
        group = dict.fromkeys(x for g in corpus.versions if bid in g["bullets"] for x in g["bullets"])
        longer = [x for x in group if x not in shown and x not in pins and x in corpus.bank and x not in corpus.held
                  and x in corpus.backers and any(p.get("audience") == "page" for p in corpus.backers[x])
                  and role_of(corpus, x) == header and size(x) > size(bid)]
        out += [(bid, x) for x in sorted(longer, key=lambda x: (-size(x), list(group).index(x)))]
    return out


def fill_page(corpus: Corpus, posting: dict, reply: dict, compiled: "Compiled",
              build: Callable[[dict], tuple[list, "Compiled", object]], *, reader: ledger.Reading | None = None,
              rewrites: bool | None = None) -> Fill:
    """Page 1 filled in code, with no model call (issue 952, Robin, Dec 5), on a page that passed every check. First
    Senior Software Engineer is brought to SENIOR_FLOOR bullets, each add kept only when Education, the pins and the
    Jobigent entry stay on page 1; then, while page 1 leaves more than FILL_LIMIT lines empty at its foot, a bullet is
    added to a role page 1 prints, Senior Software Engineer first, then Software Engineer, then the rest, never past a
    role's MAX_PER_ROLE, each kept only when everything page 1 printed stays there, and then a bullet page 1 prints is
    swapped for a longer version of it (`longer_versions`, issue 1018), one at a time, each kept only when page 1's empty
    space shrinks and nothing else page 1 printed leaves it. Each add is Revise's add
    (`plan_revision`: last under its heading, ahead of a selection), checked by every rule layer, then built and checked
    by `build(reply)`, which returns (its failures, its compile, its own result); a failure the page didn't have takes
    it back, and the next bullet is tried. At most FILL_BUILDS builds. Then, on every page whose page 1 is still over the
    limit with Graduate Research Assistant past it (issue 994, Robin, Dec 6; #955 did it only where Jev reads no research),
    that role moves whole to page 1 with only its strongest bullets for the posting (`research_strength`), TRIM_FLOOR
    or more first, in both rooms below, and only where that can't fit 3, then TRIM_FALLBACK (issue 1018); on a page with the publications line (`line_page`) the line is dropped first and the full list printed on
    page 2 instead (PUBLICATIONS_MOVED), and a research page, which prints the list already, keeps it as it is. The role
    is fitted in what the fill left, else in what page 1 had after Senior Software Engineer's adds, the rest then filled
    again; at each count the strongest set every rule allows (a plan page's Brackwater beside Marlpit among them), and
    fewer than TRIM_FALLBACK never, the role then staying whole on page 2 (Robin, Dec 5 and 6); a count under TRIM_FLOOR
    is named in `warnings` (TRIM_SHORT). Each drop is Revise's drop, held
    to the same rules and checks. Then, while page 1 is still over the limit, a whole section page 2 prints after the one
    it starts with moves up to page 1's foot, directly before that one (issue 994): Projects first, then Skills
    (RAISE_ORDER), kept on the reply as RAISED, which every renderer applies (`raised_tex`); each kept only when it
    prints whole on page 1, everything page 1 printed stays there, page 1's empty space shrinks and every check passes,
    the rest then filled again; where none fits in what the fill left, into the room page 1 had before the fill's adds.
    A page still short says so in `warnings`."""
    from jobagent.agents import tailor_facts as tf
    fill = Fill(reply, compiled, [], [])
    if compiled is None or compiled.errors or not compiled.pdf.is_file():
        return fill
    tex_of = lambda c: (t.read_text(encoding="utf-8") if (t := c.pdf.with_suffix(".tex")).is_file() else "")
    try:
        state = {"reply": reply, "first": (pdf.page_texts(str(compiled.pdf)) or [""])[0], "tex": tex_of(compiled),
                 "empty": pdf.page_one_empty(str(compiled.pdf))}
    except PdfError:                                  # a PDF no reader can measure: nothing to fill against
        return fill
    fill.before = fill.after = state["empty"]
    base = {f["message"] for f in plan_revision(corpus, reply, posting, [], rewrites=rewrites, reader=reader)[1]}
    tried: set[str] = set()
    builds, spilled = 0, False                       # spilled: a step 3 try built, and page 1 had no room for it
    title = lambda h: review_inputs.role_title(corpus.roles.get(h, h))

    def attempt(bid: str, keep: list[str], why: str, fills: bool) -> bool:
        nonlocal builds, spilled
        if bid in tried or builds >= FILL_BUILDS:
            return False
        tried.add(bid)
        cand = json.loads(json.dumps(state["reply"]))
        cand[FILLED] = [*(cand.get(FILLED) or []), bid]
        revised, broke = plan_revision(corpus, cand, posting, [{"action": "add", "with": bid}], rewrites=rewrites, reader=reader)
        if any(f["layer"] == "revise" or f["message"] not in base for f in broke):
            return False
        builds += 1
        failures, built, own = build(revised)
        if failures or (read := page_one(built)) is None:
            spilled |= fills
            return False
        first, empty = read
        flat = pdf.squeezed(first)
        if any(k and k not in flat for k in keep) or (fills and empty >= state["empty"]):
            spilled |= fills
            return False
        state.update(reply=revised, first=first, tex=tex_of(built), empty=empty)
        fill.reply, fill.compiled, fill.payload, fill.after = revised, built, own, empty
        fill.added.append(bid)
        fill.applied.append({"what": f"added {bid} to {title(role_of(corpus, bid))}", "why": why})
        return True

    senior = role_ids(corpus, reply, SENIOR_HEADER)
    if senior and len(senior) < SENIOR_FLOOR:        # step 2: Senior Software Engineer first, to 4 (Robin, Dec 5)
        why = SENIOR_WHY.format(n=len(senior), floor=SENIOR_FLOOR)
        for bid in fill_candidates(corpus, reply, SENIOR_HEADER):
            if len(role_ids(corpus, state["reply"], SENIOR_HEADER)) >= SENIOR_FLOOR:
                break
            keep = [pdf.squeezed(t)[-40:] for t in protected_texts(corpus, state["reply"], state["tex"])
                    if pdf.squeezed(t)[-40:] in pdf.squeezed(state["first"])]
            attempt(bid, keep, why, fills=False)
        if (n := len(role_ids(corpus, state["reply"], SENIOR_HEADER))) < SENIOR_FLOOR:
            fill.warnings.append(SENIOR_SHORT.format(n=n, floor=SENIOR_FLOOR))
    def lengthen(out: str, new: str) -> bool:        # a printed bullet swapped for its longer version (issue 1018)
        nonlocal builds
        if (out, new) in tried or new in tried_out or builds >= FILL_BUILDS:
            return False
        tried.add((out, new))
        cand = json.loads(json.dumps(state["reply"]))
        cand[LENGTHENED] = [*(cand.get(LENGTHENED) or []), [out, new]]
        if out in (cand.get(FILLED) or []):          # a bullet the fill added: its longer version is code's add too
            cand[FILLED] = [new if bid == out else bid for bid in cand[FILLED]]
        revised, broke = plan_revision(corpus, cand, posting,
                                       [{"action": "swap", "target_id": out, "target": out, "with": new}],
                                       rewrites=rewrites, reader=reader)
        if any(f["layer"] == "revise" or f["message"] not in base for f in broke):
            return False
        builds += 1
        failures, built, own = build(revised)
        if failures or (read := page_one(built)) is None:
            return False
        first, empty = read
        flat, gone = pdf.squeezed(first), pdf.squeezed(corpus.bank[out][1])
        keep = [x for line in state["first"].splitlines() if (x := pdf.squeezed(line)) and x not in gone]
        if any(x not in flat for x in keep) or pdf.squeezed(corpus.bank[new][1])[-40:] not in flat or empty >= state["empty"]:
            return False
        why = LONGER_WHY.format(n=state["empty"], limit=FILL_LIMIT)
        state.update(reply=revised, first=first, tex=tex_of(built), empty=empty)
        fill.reply, fill.compiled, fill.payload, fill.after = revised, built, own, empty
        fill.lengthened = [*fill.lengthened, (out, new)]
        fill.applied.append({"what": LONGER_WHAT.format(out=out, new=new, role=title(role_of(corpus, new))), "why": why})
        return True

    def fill_rest() -> None:                         # step 3: page 1 to the limit
        while state["empty"] > FILL_LIMIT and builds < FILL_BUILDS:
            why = FILL_WHY.format(n=state["empty"], limit=FILL_LIMIT)
            keep = [x for line in state["first"].splitlines() if (x := pdf.squeezed(line))]
            roles = [h for h in page_one_roles(corpus, state["reply"], state["first"])
                     if len(role_ids(corpus, state["reply"], h)) < clarity.MAX_PER_ROLE]
            if not any(attempt(bid, keep, why, fills=True) for h in roles for bid in fill_candidates(corpus, state["reply"], h)):
                break
        while state["empty"] > FILL_LIMIT and builds < FILL_BUILDS:   # then longer versions, one at a time (issue 1018)
            roles = page_one_roles(corpus, state["reply"], state["first"])
            if not any(lengthen(out, new) for h in roles for out, new in longer_versions(corpus, state["reply"], h)):
                break

    def research_off() -> bool:                      # the research role prints, and not on page 1
        return bool(role_ids(corpus, state["reply"], RESEARCH_HEADER)) \
            and RESEARCH_HEADER not in page_one_roles(corpus, state["reply"], state["first"])

    def trim_research(least: int, most: int | None = None) -> bool:   # step 5: the research role whole on page 1 (Robin,
        nonlocal builds                              # Dec 5; every page, Dec 6), at a count from `most` down to `least`
        if not (state["empty"] > FILL_LIMIT and research_off()):
            return False
        research = role_ids(corpus, state["reply"], RESEARCH_HEADER)
        line = line_page(state["reply"])             # a research page prints its list already, and keeps any line it prints
        lines = [bid for bid in research if bid in PAPERS_LINES] if line else []   # the first the trim drops
        pins = (corpus.pins_of(state["reply"]) | corpus.founding | set(corpus.entry_pins)) - set(PAPERS_LINES)
        papers = [bid for bid in research if bid not in PAPERS_LINES]
        pinned = [bid for bid in papers if bid in pins]
        free = [bid for bid in research_strength(corpus, state["reply"]) if bid in papers and bid not in pins]
        keep = [x for line_ in state["first"].splitlines() if (x := pdf.squeezed(line_))]
        moved = json.loads(json.dumps(state["reply"]))
        if line:
            moved["publications"] = PUBLICATIONS_MOVED
            if "plan" in moved:                      # Publications back in the order, before Skills
                moved["order"] = plan_order(corpus, moved, posting)
        for k in range(min(len(papers), most or len(papers)), max(len(pinned), least) - 1, -1):   # never under `least`
            for chosen in itertools.combinations(free, k - len(pinned)):   # strongest first: the first set the rules allow
                drops = lines + [bid for bid in papers if bid not in set(pinned) | set(chosen)]
                revised, broke = plan_revision(corpus, moved, posting,
                                               [{"action": "drop", "target_id": bid, "target": bid} for bid in drops],
                                               rewrites=rewrites, reader=reader)
                if not any(f["layer"] == "revise" or f["message"] not in base for f in broke):
                    break
            else:
                continue
            builds += 1
            failures, built, own = build(revised)
            if failures or (read := page_one(built)) is None:
                continue
            first, empty = read
            flat = pdf.squeezed(first)
            whole = all(pdf.squeezed(printed(corpus, b))[-40:] in flat for b in revised["bullets"]
                        if b["id"] in corpus.backers and role_of(corpus, b["id"]) == RESEARCH_HEADER)
            if not whole or any(x not in flat for x in keep) or empty >= state["empty"]:
                continue                             # too tall for what page 1 has left: fewer bullets next
            state.update(reply=revised, first=first, tex=tex_of(built), empty=empty)
            fill.reply, fill.compiled, fill.payload, fill.after = revised, built, own, empty
            fill.trimmed = drops
            tried.update([*drops, *PAPERS_LINES])    # nor a dropped bullet, nor a version of the line, beside the list on page 2
            tried_out.update([*drops, *PAPERS_LINES])
            shown = len(role_ids(corpus, revised, RESEARCH_HEADER))
            why = (TRIM_WHY if line else TRIM_RESEARCH_WHY).format(n=k, s="" if k == 1 else "s")
            fill.applied.append({"what": TRIM_MOVED.format(n=shown, s="" if shown == 1 else "s"), "why": why})
            fill.applied += [{"what": f"dropped {bid} from {title(RESEARCH_HEADER)}", "why": why} for bid in drops]
            if line:
                fill.applied.append({"what": "printed the full publications list on page 2", "why": why})
            return True
        return False

    def raise_one(section: str) -> bool:             # step 6: a whole section of page 2 moved up to page 1's foot (Dec 6)
        nonlocal builds, raise_tried
        names = [m[1] for m in SECTION_HEAD.finditer(state["tex"])]
        heads = {pdf.squeezed(line_) for line_ in state["first"].splitlines()}
        on = [pdf.squeezed(name) in heads for name in names]
        at = next((k for k, here in enumerate(on) if not here), None)
        if at is None or not any(on[:at]):           # page 1 prints no heading, or every one: no place to move a section to
            return False
        raise_tried, before = True, names[at]        # the section page 2 starts with
        if section not in names or names.index(section) <= at or builds >= FILL_BUILDS:
            return False                             # only a section page 2 prints after the one it starts with
        cand = json.loads(json.dumps(state["reply"]))
        cand[RAISED] = [*(cand.get(RAISED) or []), {"section": section, "before": before}]
        builds += 1
        failures, built, own = build(cand)
        if failures or (read := page_one(built)) is None:
            return False
        first, empty = read
        flat = pdf.squeezed(first)
        keep = [x for line_ in state["first"].splitlines() if (x := pdf.squeezed(line_))]
        lines_ = {pdf.squeezed(line_) for line_ in first.splitlines()}
        whole = pdf.squeezed(section) in lines_ and pdf.squeezed(before) not in lines_ and all(
            pdf.squeezed(printed(corpus, b))[-40:] in flat for b in cand["bullets"]
            if b["id"] in corpus.backers and tf.section_of(role_of(corpus, b["id"])) == section)
        if not whole or any(x not in flat for x in keep) or empty >= state["empty"]:
            return False
        why = RAISE_WHY.format(n=state["empty"], limit=FILL_LIMIT, before=before)
        state.update(reply=cand, first=first, tex=tex_of(built), empty=empty)
        fill.reply, fill.compiled, fill.payload, fill.after = cand, built, own, empty
        fill.raised = cand[RAISED]
        fill.applied.append({"what": RAISE_WHAT.format(section=section), "why": why})
        return True

    def raise_sections() -> bool:                    # Projects, then Skills, each then filled around (Robin, Dec 6)
        moved_any = False
        for section in RAISE_ORDER:
            if state["empty"] > FILL_LIMIT and raise_one(section):
                moved_any = True
                fill_rest()
        return moved_any

    def saved() -> tuple:
        return (dict(state), fill.reply, fill.compiled, fill.payload, fill.after, list(fill.added), list(fill.applied), fill.trimmed,
                set(tried), spilled, fill.raised, list(fill.lengthened), set(tried_out))

    def restore(snap: tuple) -> None:
        nonlocal tried, spilled, tried_out
        state.clear()
        state.update(snap[0])
        fill.reply, fill.compiled, fill.payload, fill.after, fill.added, fill.applied, fill.trimmed, tried, spilled, fill.raised = \
            snap[1], snap[2], snap[3], snap[4], list(snap[5]), list(snap[6]), snap[7], set(snap[8]), snap[9], snap[10]
        fill.lengthened, tried_out = list(snap[11]), set(snap[12])

    def move_research(least: int, most: int | None = None) -> bool:
        """The research role trimmed onto page 1 at a count from `most` down to `least`: in what the fill left, else in
        the room page 1 had after step 2, then what is left filled (Robin, Dec 5)."""
        nonlocal base_room
        if trim_research(least, most):               # the role fit in what the fill left: fill what's left after it
            base_room = saved()
            fill_rest()
            return True
        if not (state["empty"] > FILL_LIMIT and research_off()):
            return False
        filled_snap = saved()                        # the role didn't fit in what the fill left: trim it into the room
        restore(after_senior)                        # page 1 had after step 2, then fill what's left
        if trim_research(least, most):
            base_room = saved()
            fill_rest()
            return True
        restore(filled_snap)
        return False

    raise_tried = False
    tried_out: set[str] = set()                      # what a longer version may never bring back: the trim's drops (issue 1018)
    base_room = after_senior = saved()               # the room each later step falls back to, before the fill's adds
    fill_rest()
    if not move_research(TRIM_FLOOR):                # 4 or more first, in either room; only then 3, then 2 (issue 1018)
        any(move_research(k, k) for k in range(TRIM_FLOOR - 1, TRIM_FALLBACK - 1, -1))
    if state["empty"] > FILL_LIMIT and not raise_sections() and base_room[1] is not fill.reply:
        filled_snap = saved()                        # step 6: else into the room before the fill's adds, where it had any
        restore(base_room)
        if not raise_sections():
            restore(filled_snap)
    papers = [bid for bid in role_ids(corpus, state["reply"], RESEARCH_HEADER) if bid not in PAPERS_LINES]
    if fill.trimmed and len(papers) < TRIM_FLOOR:   # the page-check line for a fallback count (issue 1018)
        fill.warnings.append(TRIM_SHORT.format(n=len(papers), s="" if len(papers) == 1 else "s", floor=TRIM_FLOOR))
    if state["empty"] > FILL_LIMIT:                  # step 4: it lands as it is, and says so
        roles = page_one_roles(corpus, state["reply"], state["first"])
        full = roles and all(len(role_ids(corpus, state["reply"], h)) >= clarity.MAX_PER_ROLE for h in roles)
        said = (f"every role on page 1 prints {clarity.MAX_PER_ROLE} bullets" if full else
                f"the fill stopped at its {FILL_BUILDS} builds" if builds >= FILL_BUILDS else
                NO_ROOM if spilled else NO_BULLET)
        if raise_tried and not fill.raised:
            said = f"{said}; {NO_RAISE}"
        fill.warnings.append(FILL_SHORT.format(n=state["empty"], limit=FILL_LIMIT, why=said))
    return fill


def filled_page(run, n: int, reply: dict, compiled: "Compiled", rewrites: bool | None = None) -> Fill:
    """A tailor run's page filled (`fill_page`), each try built and checked as a pass's page is (`checked_page`), in
    its own files beside the pass's (issue 952)."""
    count = [0]

    def build(revised: dict):
        count[0] += 1
        found = checked_page(run, f"{n}-fill{count[0]}", revised, [])
        return found[0], found[3], found

    return fill_page(run.corpus, run.posting, reply, compiled, build, reader=run_names(run), rewrites=rewrites)


# ---------------------------------------------------------------- a short page filled from the plan's spares (issues 2023, 2455)

MAX_SPARES = 6                                       # the spares the prompt asks for; any past them are ignored
SPARE_BUILDS = 8                                     # the tries one short page may build, a hard cap (rule 8's spirit)
SPARE_WHY = "{short}: a spare bullet of the plan's fills it (issue 2455)"
UNDER_FLOOR = "page {page} held {n} lines, under its floor"
ENDED_ON_ONE = "the page ended on page 1"
NO_SPARES = "the plan named no spare bullet"          # why code left a page short, in its record
SPARES_OUT = "the spares ran out before page 2 reached its floor"
SPARES_CAPPED = f"the fill stopped at its {SPARE_BUILDS} builds"
SPARE_NOT_BANK = "it is not a bank bullet the page may print"      # why one spare was passed over
SPARE_NO_ROLE = "its role isn't on the page"
SPARE_ROLE_FULL = f"its role holds {clarity.MAX_PER_ROLE} bullets"
SPARE_NO_ASK = "it names no requirement of the posting"
SPARE_PUSHED_OFF = "a bullet the page printed would leave it"
SPARE_UNREAD = "its page couldn't be read"


def plan_spares() -> bool:
    """policy.plan_spares, absent being false: does the plan name spare bullets, which code adds to a short page (§2.6, §7)?"""
    return llm.policy().get("plan_spares") is True


def page_two_short(failures: list[dict]) -> bool:
    """Is page 2 under its floor the only thing wrong?"""
    return bool(failures) and all(f["layer"] == "pdf" and f["where"].startswith(f"page {PAGES} holds at least") for f in failures)


def length_only(failures: list[dict]) -> bool:
    """Did the page fail on being too short and nothing else: page 2 under its floor, or a page that ends on page 1? One
    that runs past page 2 is too long, which no added bullet mends (issue 2023)."""
    return bool(failures) and all(page_two_short([f]) or (f["layer"] == "pdf" and f["where"].startswith("page count")
                                                          and bool(f.get("short"))) for f in failures)


@dataclass
class Spared:
    """What filling a short page from the plan's spares did (issues 2023 and 2455): the reply and the last kept build's own
    result, its `applied` lines, whether page 2 reached its floor, the spares passed over, each with the check that refused
    it, and the builds and seconds it took."""
    reply: dict
    payload: object = None
    applied: list = field(default_factory=list)
    filled: bool = False
    added: list = field(default_factory=list)
    refused: list = field(default_factory=list)      # each (spare, the check that refused it)
    builds: int = 0
    seconds: float = 0.0
    why: str = ""                                    # why page 2 is still short; empty once filled

    @property
    def record(self) -> dict:
        """What the pass's `layers` entry keeps: tried and timed, whether or not it worked."""
        return {"filled": self.filled, "builds": self.builds, "seconds": round(self.seconds, 1), "added": self.added,
                "refused": [list(pair) for pair in self.refused], **({"why": self.why} if self.why else {})}


def with_spare(reply: dict, posting: dict, spare: dict) -> dict:
    """A copy of the reply whose plan names the spare under the requirement it answers, as a printed bullet's plan item
    does: the item already there, else one of its own, by the requirement's ID or the posting's quoted line."""
    out = json.loads(json.dumps(reply))
    asked = spare.get("requirement") or ""
    listed = next((it for it in posting.get("requirement_list") or [] if asked and it.get("id") == asked), None)
    mine = (lambda it: it.get("requirement") == asked) if listed else \
        (lambda it: not it.get("requirement") and normalized(it.get("text") or "") == normalized(asked))
    if (item := next((it for it in out["plan"] if mine(it)), None)) is not None:
        item["bullets"] = [*(item.get("bullets") or []), spare["id"]]
    else:
        out["plan"].append({"requirement": asked if listed else "", "text": review_score.item_text(listed) if listed else asked,
                            "bullets": [spare["id"]], "why": ""})
    return out


def spare_revision(corpus: Corpus, reply: dict, posting: dict, spare: dict, base: set[str], *,
                   reader: ledger.Reading | None = None, rewrites: bool | None = None) -> tuple[dict, str]:
    """The reply with one spare added as Revise's add does (`plan_revision`), and the rule that refuses it, "" when none
    does; `base` holds the messages the page had before. An add goes last in its role, but the publications line stays last
    in Research (`publications_rule`), and Marlpit, which may never be the last paper, takes the lowest place in the role
    its own rules allow."""
    def broken(found: list[dict]) -> str:
        return next((f["message"] for f in found if f["layer"] == "revise" or f["message"] not in base), "")

    bid = spare["id"]
    revised, found = plan_revision(corpus, with_spare(reply, posting, spare), posting, [{"action": "add", "with": bid}],
                                   rewrites=rewrites, reader=reader)
    no = broken(found)
    if any(f["layer"] == "revise" for f in found):   # it never came onto the page
        return revised, no
    bullets = revised["bullets"]
    at = next(i for i, b in enumerate(bullets) if b["id"] == bid)
    if role_of(corpus, bid) == RESEARCH_HEADER and at and bullets[at - 1]["id"] in PAPERS_LINES:
        bullets.insert(at - 1, bullets.pop(at))
        at -= 1
    if not no or MARLPIT not in {p["id"] for p in corpus.backers[bid]}:
        return revised, no
    for place in reversed([i for i in in_role(corpus, revised["bullets"], role_of(corpus, bid)) if i < at]):
        cand = json.loads(json.dumps(revised))
        cand["bullets"].insert(place, cand["bullets"].pop(at))
        moved, found = plan_revision(corpus, cand, posting, [], rewrites=rewrites, reader=reader)
        if not broken(found):
            return moved, ""
    return revised, no


def fill_spares(corpus: Corpus, posting: dict, reply: dict, compiled: "Compiled",
                build: Callable[[dict], tuple[list, "Compiled", object]], *, reader: ledger.Reading | None = None,
                rewrites: bool | None = None) -> Spared:
    """A plan page whose only failure is that it is too short, filled in code (issue 2023; issue 2455, Fable's design of
    Dec 30): the plan's `spare` bullets added in its order, each to its own role on whichever page the role prints, while
    the role holds under MAX_PER_ROLE bullets, until page 2 reaches its floor. Page 1 may change, and a later section may
    slide to page 2. A spare must name a requirement of the posting, and every rule on what prints under one is the
    page's own (Jobigent's bullets, rule R2; Gannet, Driftwood, the thesis). Each try is held to every rule layer
    (`spare_revision`), then built and checked by `build(reply)`, which returns (its failures, its compile, its own
    result), and kept when nothing fails but the page's length and no bullet the page printed left it. A spare a rule
    refuses costs no build and is looked at again once another lands (Marlpit needs a paper after it); one a build refuses
    is not. At most SPARE_BUILDS builds. Short of the floor, `filled` is false and the caller keeps the page and the
    failures it had, so the plan is asked again."""
    out, start = Spared(reply), time.monotonic()
    title = lambda h: review_inputs.role_title(corpus.roles.get(h, h))
    ids = lambda r: {b["id"] for b in r["bullets"]}

    def short_of(built) -> str | None:               # how the page is short, in words; None for one no reader can read
        if built is None or built.errors or not built.pdf.is_file():
            return None
        try:
            lines = pdf.baselines(str(built.pdf))
        except PdfError:
            return None
        return UNDER_FLOOR.format(page=PAGES, n=len(lines[1])) if len(lines) >= PAGES else ENDED_ON_ONE

    def refusal(spare: dict) -> tuple[dict | None, str]:   # (the reply with it, ""), or (None, the rule that refuses it)
        bid = spare["id"]
        if bid not in corpus.bank or bid not in corpus.backers or bid in corpus.held:
            return None, SPARE_NOT_BANK
        there = role_ids(corpus, out.reply, role_of(corpus, bid))
        if not there:
            return None, SPARE_NO_ROLE
        if len(there) >= clarity.MAX_PER_ROLE:
            return None, SPARE_ROLE_FULL
        asked = spare.get("requirement") or ""
        if cited_text({"requirement": asked, "text": asked}, posting) is None:
            return None, SPARE_NO_ASK
        revised, no = spare_revision(corpus, out.reply, posting, spare, base, reader=reader, rewrites=rewrites)
        return (None, no) if no else (revised, "")

    short = short_of(compiled) or ENDED_ON_ONE
    base = {f["message"] for f in plan_revision(corpus, reply, posting, [], rewrites=rewrites, reader=reader)[1]}
    left = list((reply.get("spare") or [])[:MAX_SPARES])
    whys: dict[str, str] = {}
    while left and not out.filled and out.builds < SPARE_BUILDS:
        for spare in left:                           # the first in the plan's order the rules allow on the page as it is now
            revised, whys[spare["id"]] = refusal(spare)
            if revised is not None:
                break
        else:
            break
        bid = spare["id"]
        left = [s for s in left if s["id"] != bid]
        out.builds += 1
        failures, built, own = build(revised)
        other, now = [f for f in failures if not length_only([f])], short_of(built)
        if other or now is None:
            whys[bid] = other[0]["where"] if other else SPARE_UNREAD
            continue
        if not ids(out.reply) | {bid} <= ids(revised):   # the build left Jobigent's entry off to make room (issue 556)
            whys[bid] = SPARE_PUSHED_OFF
            continue
        out.applied.append({"what": f"added {bid} to {title(role_of(corpus, bid))}", "why": SPARE_WHY.format(short=short)})
        out.reply, out.payload, out.filled, short = revised, own, not failures, now
        out.added.append(bid)
    out.refused = [(bid, why) for bid, why in whys.items() if why]
    if not out.filled:
        out.why = NO_SPARES if not reply.get("spare") else SPARES_CAPPED if out.builds >= SPARE_BUILDS else SPARES_OUT
    out.seconds = time.monotonic() - start
    return out


def spared_page(run, n: int, reply: dict, compiled: "Compiled", rewrites: bool | None = None) -> Spared:
    """A tailor run's short page filled from its spares (`fill_spares`), each try built and checked as a pass's page is
    (`checked_page`), in its own files beside the pass's (issue 2023)."""
    count = [0]

    def build(revised: dict):
        count[0] += 1
        found = checked_page(run, f"{n}-spare{count[0]}", revised, [])
        return found[0], found[3], found

    return fill_spares(run.corpus, run.posting, reply, compiled, build, reader=run_names(run), rewrites=rewrites)


# ---------------------------------------------------------------- Revise, on demand (§2.6, §5)


def page_reply(conn: sqlite3.Connection, posting_id: int, resume_path: str) -> dict | None:
    """The tailor's reply behind the landed page: the newest finished job that landed
    this path. A result from before `last_reply` is rebuilt from its parts, unless it
    held a rewrite, whose text it never kept. None when nothing kept it (§2.6)."""
    rows = conn.execute("""SELECT * FROM job WHERE kind IN ('tailor_resume', 'revise_resume') AND state = 'done'
                           AND json_extract(payload, '$.posting_id') = ? ORDER BY id DESC""", (posting_id,)).fetchall()
    for row in rows:
        result = db.decode("job", row)["result"]
        if result.get("resume_path") != resume_path or "skipped" in result:
            continue
        if result.get("last_reply"):
            return result["last_reply"]
        parts = ("variant", "bullets", "summary", "skills", "phrases")
        if not all(k in result for k in parts) or any(b.get("rewritten") for b in result["bullets"]):
            return None
        return {"variant": result["variant"], "summary": result["summary"], "skills": result["skills"], "phrases": result["phrases"],
                "bullets": [{"id": b["id"], "projects": b["projects"], "rewrite": None, "facts": []} for b in result["bullets"]]}
    return None


@dataclass(frozen=True)
class RevisePlan:
    """What a Revise starts from: the application, its page, its review (None on a page with none), the reply, the
    fixes and Robin's change in his words (§2.6)."""
    application: dict
    pdf_path: Path
    earlier: review.Review | None
    reply: dict
    fixes: list[dict]
    revised: dict | None = None                      # a plan page's reply with the fixes applied in code (Robin, Nov 12)
    change: str | None = None                        # his own change, in words (issue #37)
    start: dict | None = None                        # `reply` with the bank's wording put back where rewrites are off (fix round 1)
    restored: tuple = ()                             # the bullets that took the bank's wording back
    gone: tuple = ()                                 # the bullets taken out since the bank deleted them (Robin, Nov 12)
    moved: tuple = ()                                # what code moved before the fixes: L21 placed, a tag settled (issue 76)
    structural: bool = False                         # all moves, swaps, drops and adds, applied in code: no model call (issue #96)
    fallback: tuple = ()                             # why code couldn't land the fixes alone, in plain words: a model pass runs (#96)
    ticked: tuple = ()                               # a variant page's structural fixes applied in code before its model pass (#96)
    failed: tuple = ()                               # the failures behind `fallback`, which a plan page's model pass is told (#96)


def current_review(application: dict) -> dict | None:
    """The application's review when it has one a Revise can act on, else None: none, or one from before the review
    read every printed bullet (`review_outdated`), whose fixes are left out (§2.6, fix round 1)."""
    if application["review_score"] is None or review_outdated(application["review"]):
        return None
    return application["review"]


def ticks_refused(application: dict) -> str:
    """Why a page has nothing to tick when its review can't be acted on: none, or an outdated one (§2.6)."""
    return "no_review" if application["review_score"] is None else "review_outdated"


def bank_wording(reply: dict) -> tuple[dict, list[str]]:
    """`reply` with every rewritten bullet put back to the bank's current wording, in code and for free, and the bullets
    put back: a revise with rewrites off starts from it, so no page is locked by rewrites an earlier tailor made while
    they were on (Robin, Nov 12, fix round 1). A bank bullet's text is read at render time, so one the bank changed since
    prints its new wording anyway."""
    out = json.loads(json.dumps(reply))
    restored = [b["id"] for b in out["bullets"] if b.get("rewrite") is not None]
    for b in out["bullets"]:
        if b.get("rewrite") is not None:
            b["rewrite"], b["facts"] = None, []
    return out, restored


def without_deleted(corpus: Corpus, reply: dict) -> tuple[dict, list[str]]:
    """`reply` without the bullets no page may print now, in code and for free, from its bullets and its plan, and the
    IDs taken out: one the bank no longer holds or holds back. A page landed before a bullet was deleted (J3, L6, L8, G8
    and G9 in Robin's bullet review, Nov 12) or held (L13, the same day) still revises (§2.6). The fill's adds (FILLED)
    and its longer versions (LENGTHENED) lose them too, so no retired ID (J4, issue 984) reaches a role lookup (issue 1093)."""
    out = json.loads(json.dumps(reply))
    keep = lambda bid: bid in corpus.bank and bid not in corpus.held
    gone = list(dict.fromkeys(b["id"] for b in out.get("bullets") or [] if not keep(b["id"])))
    if gone:
        out["bullets"] = [b for b in out["bullets"] if keep(b["id"])]
        for item in out.get("plan") or []:
            item["bullets"] = [bid for bid in item.get("bullets") or [] if keep(bid)]
    if FILLED in out:
        out[FILLED] = [bid for bid in out[FILLED] or [] if keep(bid)]
    if LENGTHENED in out:
        out[LENGTHENED] = [pair for pair in out[LENGTHENED] or [] if all(keep(bid) for bid in pair)]
    return out, gone


JOBAGENT_OUT_SAID = "Took out the Jobigent entry: this posting asks for no AI work."   # left out of the public code: the working candidate's own material
                                                     # left out of the public code: the working candidate's own material


def deleted_applied(gone) -> list[dict]:
    """The bullets without_deleted took out, as a pass's `applied` lists them: one entry for all of them, their IDs in

left out of the public code: the working candidate's own material
"""
    return [{"what": f"dropped {', '.join(gone)}", "why": "the bank deleted or holds them since the page landed (Robin's bullet review, Nov 12)",
             "said": f"Took out {plain.count(len(gone), 'bullet')} the bank has deleted or holds back since this page landed."}
            ] if gone else []                         # left out of the public code: the working candidate's own material


def revise_start_point(conn: sqlite3.Connection, posting: dict, corpus: Corpus | None = None) -> tuple[str | None, tuple | None]:
    """(why no Revise can start from this posting's page, None), or (None, (the application,
    its PDF, its review, the reply behind it, the usable fixes, the rest)). A page with no review, or
    an outdated one, starts too, its review None and nothing to tick: only a change in words can
    revise it (issue #37, fix round 1). Costs no call. `corpus`, one the caller holds, else read here (issue 450)."""
    if refused := db.review_refusal(conn, posting):
        return refused, None
    application = db.unsent_application(conn, posting["id"])
    pdf_path = ROOT / application["resume_path"]
    if not pdf_path.is_file() or not pdf_path.with_suffix(".tex").is_file():
        return "page_missing", None
    reply = page_reply(conn, posting["id"], application["resume_path"])
    if reply is None:
        return "no_reply_kept", None
    if "entries" in reply:                           # a facts-mode page names no bank bullets for a fix to swap (Robin, Nov 9)
        return "facts_page", None
    if current_review(application) is None:          # no review, or an outdated one: his words alone (issue #37, fix round 1)
        return None, (application, pdf_path, None, reply, [], [])
    corpus = corpus or Corpus()
    bank = review_inputs.spares(pdf_path.with_suffix(".tex").read_text(encoding="utf-8"), CONFIG / "latex",
                                requirements=posting.get("requirement_list") or [])   # the review's own spares (§2.6)
    earlier = review.stored(application, bank)       # its one stored score: migration 21 rescored an older review (§1, §2.6)
    usable, rest = fixes_of(corpus, reply, earlier)
    if "plan" in reply:                              # a plan page takes its drops and swaps, in code (Robin, Nov 12)
        usable, later = plan_fixes(usable)
        rest = [*rest, *({**f, PLAN_PAGE: True} for f in later)]
    return None, (application, pdf_path, earlier, reply, usable, rest)


def fixes_of(corpus: Corpus, reply: dict, earlier: review.Review) -> tuple[list[dict], list[dict]]:
    """(the review's usable fixes on the page `reply` prints, the rest), filtered as in the loop: a bullet deleted since
    the page landed is no fix's target (issue #65). Revise reads them, and so does the version page's revise (issue 383)."""
    kept = without_deleted(corpus, reply)[0]
    return review.fix_sets(earlier, [(b["id"], printed(corpus, b)) for b in kept["bullets"]], corpus.selections, printed_role(corpus),
                           corpus.versions, corpus.pins_of(kept), corpus.exclusive, fixed=frozenset(corpus.entry_pins))


STRUCTURAL = ("move", "swap", "drop", "add")         # the fixes code applies with no tailor call, on any page (issue #96)
PLAN_ACTIONS = STRUCTURAL                            # what a Revise of a plan page does, in code (Robin, Nov 12; issue #96)
UNDOABLE = ("drop", "swap")                          # a ticked fix a later pass could undo by printing its bullet again
PLAN_PAGE = "plan_page"                              # a fix that waits for build 25: its mark and its Gaps-row reason


def plan_fixes(fixes: list[dict]) -> tuple[list[dict], list[dict]]:
    """(the fixes a Revise of a plan page acts on, the rest): its moves, swaps, drops and adds, a swap across roles as its
    two halves (issue #96). A rewrite and a trim wait for build 25, on the Gaps row as `plan_page` (Robin, Nov 12)."""
    ok = [f for f in fixes if f["action"] in PLAN_ACTIONS]
    return ok, [f for f in fixes if not any(f is o for o in ok)]


def structural(fixes: list[dict], change: str | None) -> bool:
    """Is this Revise all moves, swaps, drops and adds of bank bullets, with no change in words? Code then builds the page
    with no model call (issue #96)."""
    return bool(fixes) and not change and all(f["action"] in STRUCTURAL for f in fixes)


def in_role(corpus: Corpus, bullets: list[dict], header: str) -> list[int]:
    """The places in `bullets` of the bullets that print under `header`, in print order."""
    return [i for i, b in enumerate(bullets) if b["id"] in corpus.backers and role_of(corpus, b["id"]) == header]


def add_place(corpus: Corpus, bullets: list[dict], bid: str) -> int:
    """Where an add puts its bullet (issue #96): last under its heading, ahead of a selection that closes it, which stays
    last; at the end for a heading the page doesn't print yet, whose entry the page then adds."""
    at = in_role(corpus, bullets, role_of(corpus, bid))
    if not at:
        return len(bullets)
    last = at[-1]
    return last if bullets[last]["id"] in corpus.selections and bid not in corpus.selections else last + 1


def move_place(corpus: Corpus, bullets: list[dict], bid: str) -> int:
    """Where a move puts its bullet, `bullets` without it (issue #96): first under its heading, after any pin printed at
    its own place at the top (L21 first under Software Engineer), so pins stay in place."""
    at = in_role(corpus, bullets, role_of(corpus, bid))
    for k, i in enumerate(at, 1):
        if corpus.entry_pins.get(bullets[i]["id"], (None, 0))[1] != k:
            return i
    return at[-1] + 1 if at else len(bullets)


def plan_revision(corpus: Corpus, reply: dict, posting: dict, fixes: list[dict], moved: list | None = None,
                  rewrites: bool | None = None, reader: ledger.Reading | None = None) -> tuple[dict, list[dict]]:
    """A page's reply with the ticked moves, swaps, drops and adds applied in code, and why it can't land, [] when it can
    (Robin, Nov 12, for a plan page; issue #96, for every page). The order and every other bullet stay in place: a
    dropped bullet leaves the page (and a plan page's plan), a swapped-in bullet takes the dropped one's place in both, a
    moved bullet goes first under its heading, after a pin printed at its own place (`move_place`), and an added bullet
    last under its heading, ahead of a selection (`add_place`), on a plan page under the plan's items for the
    requirements its fix names. Before the fixes, code puts the résumé role's pin, L21, in
    place and tags a bank bullet with the project that backs it today, so a page landed before issue 76 still revises,
    each change added to `moved` as a pass's `applied` lists it; and with rewrites off it sets the summary the page will
    print, his own where his words wrote it, else the version's (fix rounds 1 and 2 of #79). `rewrites` is the Revise's own
    setting, policy.rewrites by default: a change in his words runs with them off, so it is checked on the summary it will
    print, never the written one it won't (fix round 4 of #79). Then the rule layers that
    need no compile run as on any page, structure (a plan page's plan checks too), the ledger, the tells and clarity (the role cap,
    the pins, versions, the founding rule), each failure a reason: a layer failure, its `message` the layer's line, a fix
    this code can't apply carrying its plain sentence in `said` (issue #26). The ledger's names are read by `reader`
    (#72): a deferring one on the route costs no call; the job's real one reads them."""
    from jobagent.agents import tailor_facts as tf
    revised, why = json.loads(json.dumps(reply)), []
    planned = "plan" in revised
    placed_now = role_pins_placed(corpus, revised) + bank_tags_settled(corpus, revised)   # as a plan pass's code does
    if moved is not None:
        moved += placed_now
    rewrites = rewrites_enabled() if rewrites is None else rewrites
    if not rewrites and revised.get("variant") in corpus.exemplars and SUMMARY_CHANGE not in revised:
        revised["summary"] = version_summary(corpus, revised["variant"])   # what the page will print (settle_summary)
    names = view_names(corpus, reply)
    named = lambda bid, other: names.bullet(bid) if bid in names.bullets else other
    bullets = revised["bullets"]
    ids = lambda: [b["id"] for b in bullets]
    listed = {it.get("id"): it for it in posting.get("requirement_list") or [] if it.get("id")}
    added_section = False

    def refused_in(new: str, out: str | None) -> dict | None:
        """Why `new` can't come onto the page, or None (a swap for `out`, or an add)."""
        what = f"swap {out} for {new}" if out else f"add {new}"
        where = out or new
        if new not in corpus.bank or new in corpus.held or new not in corpus.backers:
            return fail("revise", where, f"{what}: {new} is not a bank bullet the page may print",
                        said=f"{plain.capital(named(new, 'The bullet a fix brings in'))} is not one the page may print.")
        if planned and new == tf.PAPERS_LINE:
            return fail("revise", where, f"{what}: a requirement-first page never prints the five-papers line",
                        said="A requirement-first page never prints the five-papers line.")
        if new in ids():
            return fail("revise", where, f"{what}: the page already prints {new}", said=f"The page already prints {names.bullet(new)}.")
        if out and plan_role(corpus, new) != plan_role(corpus, out):
            return fail("revise", out, f"{what}: a swap stays within one role",
                        said=f"A swap stays under one heading, and {names.bullet(new)} prints under "
                             f"{heading_named(corpus, names, plan_role(corpus, new))}, not {heading_named(corpus, names, plan_role(corpus, out))}.")
        return None

    for fix in fixes:
        action = fix["action"]
        if action == "add":
            new = fix.get("with") or ""
            if (no := refused_in(new, None)) is not None:
                why.append(no)
                continue
            header = role_of(corpus, new)
            added_section |= not in_role(corpus, bullets, header)
            bullets.insert(add_place(corpus, bullets, new), {"id": new, "projects": [corpus.backers[new][0]["id"]], "rewrite": None, "facts": []})
            if planned:                              # under the plan's items for the requirements it proves (issue #96)
                wanted = [r for r in fix.get("requirements") or [] if r]
                items = [it for it in revised["plan"] if it.get("requirement") in wanted]
                for it in items:
                    it["bullets"].append(new)
                if not items and (rid := next((r for r in wanted if r in listed), None)):
                    revised["plan"].append({"requirement": rid, "text": review_score.item_text(listed[rid]), "bullets": [new],
                                            "why": fix.get("serves") or ""})
            continue
        out = fix.get("target_id")
        if out not in ids():
            why.append(fail("revise", "page", f"{action} {fix['target']!r}: it names no bullet on the page",
                            said=f"The page doesn't print {named(out, 'the bullet a fix names')}, so no fix can drop, swap or move it."))
            continue
        at = ids().index(out)
        if action == "drop":
            del bullets[at]
            for item in revised.get("plan") or []:
                item["bullets"] = [b for b in item["bullets"] if b != out]
        elif action == "move":
            kept = bullets.pop(at)
            bullets.insert(move_place(corpus, bullets, out), kept)
        elif action == "swap":
            new = fix["with"]
            if (no := refused_in(new, out)) is not None:
                why.append(no)
                continue
            bullets[at] = {"id": new, "projects": [corpus.backers[new][0]["id"]], "rewrite": None, "facts": []}
            for item in revised.get("plan") or []:
                item["bullets"] = [new if b == out else b for b in item["bullets"]]
        else:
            why.append(fail("revise", out, f"{action} {out}: only a model pass changes a bullet's words",
                            said=f"Code can't {action} {names.bullet(out)}: only the tailor changes a bullet's words."))
    if why:
        return revised, why
    if planned and added_section:                    # an add under a heading the page didn't print: its section joins the order
        revised["order"] = plan_order(corpus, revised, posting)
    elif planned:                                    # a page landed before issue 627: its Education moves to page 1
        revised["order"] = education_placed(revised["order"], education_first(revised) is not None)
    jd = posting.get("jd_text") or ""
    found = (check_structure(corpus, revised, variant=posting.get("variant"), jd=jd, shaped=False) if planned else
             check_structure(corpus, revised, variant=posting.get("variant"), jd=jd, rewrites=rewrites))
    if not found:                                    # nothing below can read a reply that failed its structure
        found = plan_failures(corpus, revised, posting, None) if planned else []
        found += rule_layers(corpus, revised, domain="travel" if TRAVEL.search(jd) else "", posting=posting, reader=reader)[0]
    return revised, list({f["message"]: f for f in found}.values())


# ---------------------------------------------------------------- a refused plan-page Revise, in plain words (issue #26)

FIX_REFUSED = "The ticked fixes would leave the page breaking a rule."   # a refusal's first sentence; its reasons follow


def heading_named(corpus: Corpus, names: plain.Names, header: str) -> str:
    """A role header in words: Research Experience for the research role, as the page heads it, else the role's own
    line, its title and employer (§6)."""
    from jobagent.agents import tailor_facts as tf
    if header == "graHeader":
        return tf.RESEARCH
    return names.role(corpus.roles[header]) if header in corpus.roles else "its heading"


def rule_said(corpus: Corpus, names: plain.Names, f: dict) -> str:
    """The rule a failure says a revised plan page breaks, as a sentence with no bullet ID, header key or code name:
    bullets by their first words, roles by their lines (§6, issue #26). A failure it has no words for says only where
    the page breaks a rule, never the layer's line."""
    from jobagent.agents import tailor_facts as tf
    if f.get("said"):
        return f["said"]
    b = lambda bid: names.bullet(bid) if bid in names.bullets else "a bullet the bank doesn't hold"   # never the ID itself
    h = lambda header: heading_named(corpus, names, header)
    pair = lambda x, y: names.pair(x, y) if x in names.bullets and y in names.bullets else (b(x), b(y))
    message = f["message"]
    for pattern, said in REFUSALS:
        if m := pattern.fullmatch(message):
            return said(m, b, h, pair)
    if f["layer"] == "clarity" and (m := re.fullmatch(r"(\S+): (.*)", message)) and m[1] in names.bullets:
        return f"{plain.capital(b(m[1]))} is hard to read: {plain.issue(m[2])}."
    if f["layer"] == "claims" and f["where"] in names.bullets:
        return f"{plain.capital(b(f['where']))} makes a claim its facts don't back."
    if f["layer"] == "ai_tells" and f["where"] in names.bullets:
        return f"{plain.capital(b(f['where']))} uses wording that reads as machine-written."
    where = f["where"]
    if where in names.bullets:
        place = b(where)
    elif where in corpus.roles:
        place = h(where)
    elif re.fullmatch(r"summary\[\d+\]", where) or where in ("summary", "skills") or where.startswith("skills "):
        place = names.where(where)
    elif where in tf.SECTIONS:
        place = where
    else:
        place = "the page"
    return f"{plain.capital(place)} breaks a rule of the page."


def ids_listed(text: str) -> list[str]:
    return [x.strip() for x in text.split(",") if x.strip()]


REFUSALS = [   # a plan page's rule layers' lines, as rule_said words them: (pattern, said(match, bullet, heading, pair)) (issue #26)
    (re.compile(re.escape("Put a Brackwater bullet (G5 or G5b) in Research Experience, directly before or after Marlpit.")),
     lambda m, b, h, n: "Research Experience has to keep the Brackwater bullet beside Marlpit."),
    (re.compile(re.escape(RESEARCH_FULL)),
     lambda m, b, h, n: f"Research Experience holds at most {clarity.MAX_PER_ROLE} papers, the Brackwater paper among them."),
    (re.compile(r"Put \S+ \(Marlpit\) directly after the Brackwater bullet or the AI-project 11's\."),
     lambda m, b, h, n: "In Research Experience, Marlpit has to follow the Brackwater paper or the AI-project 11's."),
    (re.compile(r"Move \S+ \(Marlpit\) up: .*"),
     lambda m, b, h, n: "Marlpit is never the last paper in Research Experience."),
    (re.compile(r"Drop (\S+) from Research Experience: it holds published papers only\."),
     lambda m, b, h, n: f"Research Experience holds published papers only, and {b(m[1])} is not one."),
    (re.compile(r"Drop (\S+), or name it under a requirement about mentoring or coaching: it prints beside (\S+) only for one\."),
     lambda m, b, h, n: f"{plain.capital(b(m[1]))} prints beside {b(m[2])} only for a requirement about mentoring or coaching."),
    (re.compile(r"Drop (\S+), or name it under a requirement about (.*?)… \(\S+ prints only for one\)\."),
     lambda m, b, h, n: f"{plain.capital(b(m[1]))} prints only for a requirement about {m[2]}, and the plan names it under none."),
    (re.compile(r"Drop (\S+) or (\S+): they describe the same thing\."),
     lambda m, b, h, n: "{} and {} describe the same thing, so the page prints one.".format(*map(plain.capital, n(m[1], m[2])))),
    (re.compile(r"Name (\S+) under the requirement it serves in the plan, or drop it: .*"),
     lambda m, b, h, n: f"Every bullet on the page serves one of the posting's requirements, and {b(m[1])} would serve none."),
    (re.compile(r"Give (.+) its bullets, or leave it out of the order\."),
     lambda m, b, h, n: f"{m[1]} would be left with no bullets."),
    (re.compile(r"Add (.+) to the order, or drop the bullets under (\S+)\."),
     lambda m, b, h, n: f"{h(m[2])} prints in {m[1]}, which the page leaves out."),
    (re.compile(r"Put Job(?:igent|Agent)'s entry first in Projects\."),   # JobAgent before #348
     lambda m, b, h, n: "Jobigent's entry comes first in Projects."),
    (re.compile(r"(.+) and (.+) never print on one page: keep one"),
     lambda m, b, h, n: f"{plain.capital(plain.and_list([b(x) for x in ids_listed(m[1])]))} and "
                        f"{plain.and_list([b(x) for x in ids_listed(m[2])])} never print on one page."),
    (re.compile(r"(\S+) is a version of (\S+), which the page already prints"),
     lambda m, b, h, n: (f"{plain.capital(b(m[1]))} restates {plain.PAGE_LINES[m[2]]}, which the page already prints."
                         if m[2] in plain.PAGE_LINES else
                         "{} and {} are two versions of the same work, so the page prints one.".format(*map(plain.capital, n(m[1], m[2]))))),
    (re.compile(r"(\S+) prints at place (\d+) in (\S+) whenever that entry prints"),
     lambda m, b, h, n: f"{plain.capital(b(m[1]))} always prints {plain.ORDINALS.get(int(m[2]), m[2] + 'th')} under {h(m[3])}."),
    (re.compile(r"(\S+) prints (\d+) bullets, over the (\d+) a role may print"),
     lambda m, b, h, n: f"{h(m[1])} would print {m[2]} bullets, over the {m[3]} a heading may print."),
    (re.compile(r"(\S+) must sit directly after (\S+), follows .*"),
     lambda m, b, h, n: f"{plain.capital(b(m[1]))} prints directly after {b(m[2])}."),
    (re.compile(r"(\S+) is a selection and must be the last bullet in its role; .*"),
     lambda m, b, h, n: f"{plain.capital(b(m[1]))} is the last bullet under its heading."),
    (re.compile(r"(\S+) is pinned to variant \S+ and the page leaves it out"),
     lambda m, b, h, n: f"{plain.capital(b(m[1]))} always prints on this page."),
    (re.compile(r"(\S+) is held and never prints"),
     lambda m, b, h, n: f"{plain.capital(b(m[1]))} is held back and never prints."),
    (re.compile(r"(\S+) is not a bullet in the bank"),
     lambda m, b, h, n: f"{plain.capital(b(m[1]))} is not a bullet the page may print."),
    (re.compile(r"(\S+) is listed twice"),
     lambda m, b, h, n: f"{plain.capital(b(m[1]))} would print twice."),
    (re.compile(r"(\S+) has a rewrite: bullets come from the bank as printed"),
     lambda m, b, h, n: f"{plain.capital(b(m[1]))} prints rewritten, and rewrites are off."),
]


def fix_named(names: plain.Names, fix: dict) -> str:
    """A ticked fix as the refusal names it: the drop of a bullet, or the swap of one for another, by first words; never
    by the review's own words for its target, which may be a key."""
    out, new = fix.get("target_id"), fix.get("with") or ""
    if out not in names.bullets:                     # the review's own words for it may be a key: never shown
        return f"the {fix['action']} fix that names no bullet on the page"
    if fix["action"] != "swap":
        return f"the {fix['action']} of {names.bullet(out)}"
    if new in names.bullets:
        one, other = names.pair(out, new)
        return f"the swap of {one} for {other}"
    return f"the swap of {names.bullet(out)} for a bullet the bank doesn't hold"


ALREADY_BROKEN = "The page already breaks this as it stands, so no untick mends it: tailor it again."   # (issue #26)
TAILOR_AGAIN = "tailor_again"                        # a refusal's way out: the console's Tailor again (Robin, Nov 14, issue #65)


def way_out(refused: str | None) -> str | None:
    """A Revise refusal's way out, when it is tailoring again: `facts_page`, or a plan page's refusal of a rule the landed
    page already breaks, whose sentence `plan_refusal` writes here. None for every other refusal (§2.6, §5, issue #65)."""
    return TAILOR_AGAIN if refused and (refused == "facts_page" or ALREADY_BROKEN in refused) else None


UNKNOWN_NAME = re.compile(r"names '[^']*', not found in ")   # layer 1's names line (#72)


def refusal_fix_sets(fixes: list[dict]) -> list[list[dict]]:
    """What plan_refusal checks: no fix, then each fix alone when several are ticked (issue #26)."""
    return [[], *([[fix] for fix in fixes] if len(fixes) > 1 else [])]


def plan_refusal(corpus: Corpus, reply: dict, posting: dict, fixes: list[dict], failures: list[dict],
                 rewrites: bool | None = None, reader: ledger.Reading | None = None) -> str:
    """Why a Revise of a plan page can't run, in plain words with no ID, key or code name (issue #26): each rule the
    ticked fixes would break, and what to untick. A fix named is one that breaks the rule alone; when only fixes
    together break it, one of them; a rule the landed page already breaks, with no fix ticked, says no untick mends it.
    Each fix is checked alone, in code (`plan_revision`, with the Revise's `rewrites`); on the route that costs no call,
    the names deferred to the job, and in the job its names are read once, in one call (#72, fix rounds 4 to 6)."""
    names = view_names(corpus, reply)
    said = lambda found: {rule_said(corpus, names, f) for f in found}

    def checks(r: ledger.Reading):                   # every sentence read in one call (#72, fix round 6)
        found = [plan_revision(corpus, reply, posting, some, rewrites=rewrites, reader=r)[1] for some in refusal_fix_sets(fixes)]
        return said(found[0]), ([said(f) for f in found[1:]] if len(fixes) > 1 else [None] * len(fixes))
    already, alone = ledger.batched(reader if reader is not None else ledger.Reading(), checks)
    advice: dict[str, list[str]] = {}                # what to do -> the rules it answers, one "Untick" for rules that share it
    for rule in dict.fromkeys(rule_said(corpus, names, f) for f in failures):
        breaking = [fix for fix, got in zip(fixes, alone) if got is None or rule in got]
        shown = [fix_named(names, fix) for fix in breaking or fixes]
        if rule in already:
            todo = ALREADY_BROKEN
        elif breaking:
            todo = f"Untick {plain.and_list(shown)}."
        else:
            todo = f"Untick one of {', '.join(shown[:-1])} or {shown[-1]}."
        advice.setdefault(todo, []).append(rule)
    lines = [" ".join([*rules, todo]) for todo, rules in advice.items()]
    return " ".join([FIX_REFUSED, *lines])


def review_outdated(stored: dict | None) -> bool:
    """A review from before the review read every printed bullet: its bullets carry no bullet_id, so its impact and
    clarity cover only the bullets it chose to list, and a revised page's review can't be compared with it (§2.6)."""
    bullets = review_score.model_reply(stored).get("bullets") or []   # a v2 or typed review's are in its corrected reply (build 7.3)
    return not bullets or any("bullet_id" not in b for b in bullets)


def revise_busy(conn: sqlite3.Connection, posting_id: int) -> str | None:
    """Why no Revise can start while another job of this posting is unfinished, as POST /api/revise's refusals
    stand: a tailor job, a parked revise, or a running one, whose ticks are already read (§5), one waiting for its batch
    included, since it is mid-run (§2.1, Batches, day and night; issue 2077). A queued revise is no refusal, since it takes
    your newer ticks, and nor is a page waiting, which a confirmed Revise replaces (§2.6)."""
    pending = db.pending_revise(conn, posting_id)
    if pending and db.revise_is_waiting(db.get(conn, "job", pending["id"])):
        pending = None
    if db.pending_tailor(conn, posting_id):
        return "tailor_pending"
    return {"needs_input": "revise_parked", "running": "revise_running", "waiting": "revise_running"}.get(pending["state"]) if pending else None


def shown_with(corpus: Corpus, reply: dict | None = None):
    """(names, role_of, find) for a view of a page: what IDs mean, the role a bullet prints under, and the
    one bullet a fix's target means, from the page's reply when there is one, else the bank (§6). A bullet the bank has
    deleted since reads by the rewrite the reply kept, else as one the bank no longer holds, and no target means it (issue 2319)."""
    names = view_names(corpus, reply)
    kept = (reply or {}).get("bullets") or []
    lost = {b["id"]: b.get("rewrite") for b in kept if b["id"] not in corpus.bank}
    names.bullets.update({bid: text for bid, text in lost.items() if text})
    names.gone = frozenset(bid for bid, text in lost.items() if not text)
    pool = [(b["id"], names.bullets[b["id"]]) for b in kept if b["id"] not in names.gone] if reply else list(names.bullets.items())
    return names, printed_role(corpus), lambda target: review.target_bullet(target, pool)


def application_card(application: dict, corpus: Corpus) -> dict | None:
    """An application's review as the Scorecard shows it, None with no review (§5, §6)."""
    if not (application.get("review") or {}).get("reply"):
        return None
    return scorecard.card(application["review"], *shown_with(corpus))


def job_shown(job: dict, corpus: Corpus, requirements: list[dict] | None = None) -> dict:
    """GET /api/jobs/:id's `shown` (§5, §6). `requirements`, the posting's one list, names R1 and so on
    where a job kept no review to name them, so no ID reaches the screen."""
    result = job.get("result") or {}
    reply = result.get("last_reply") or (result.get("detail") or {}).get("last_reply")
    names, role_of, find = shown_with(corpus, reply if reply and reply.get("bullets") else None)
    return scorecard.job_view(job, names.with_requirements(requirements or []), role_of, find, corpus.versions)


def fix_choices(conn: sqlite3.Connection, posting: dict, corpus: Corpus | None = None) -> dict:
    """What the Revise modal offers: the fixes to tick, the Gaps row, and why no Revise can run whenever
    it can't, in which case there is nothing to tick, and `revising`, a queued or running revise of the page (§5, §6). `words_refused` is why no change in words can be
    sent, None when the box takes one: a page with no review, or no fix to tick, still takes one (issue #37). `corpus`,
    one the caller already holds (GET /api/applications/:id's, read once a process, issue 450), else read here."""
    refused, start = (busy, None) if (busy := revise_busy(conn, posting["id"])) else revise_start_point(conn, posting, corpus)
    running = revise_running(conn, posting["id"])
    if refused:
        return {"fixes": [], "gaps": [], "refused": refused, "words_refused": refused, "revising": running,
                **({"way_out": TAILOR_AGAIN} if way_out(refused) else {})}
    application, pdf_path, earlier, reply, usable, rest = start
    remembered = remembered_revise(conn, posting["id"], application, usable)
    words = {"words_refused": None, "change": (remembered or {}).get("change") or "",
             "change_refused": (remembered or {}).get("refused")}   # the tailor's line on his last words, above the box (fix round 1)
    words |= asking_fixes(conn, posting["id"], application if earlier is not None else None)   # issue #153
    if earlier is None:                              # no review, or an outdated one: the box alone (issue #37, fix round 1)
        return {"fixes": [], "gaps": [], "refused": ticks_refused(application), "rows": [], "groups": [], "ticked": [], "remembered": remembered is not None,
                "waiting": waiting_page(conn, posting["id"]), "gap_lines": [], "revising": running, **words}
    corpus = corpus or Corpus()
    reply = without_deleted(corpus, reply)[0]        # as revise_start_point read it (issue #65)
    names, role_of = view_names(corpus, reply), printed_role(corpus)
    find = lambda target: review.target_bullet(target, [(b["id"], printed(corpus, b)) for b in reply["bullets"]])
    reasons = review.sorted_fixes(earlier, [(b["id"], printed(corpus, b)) for b in reply["bullets"]], corpus.selections, role_of, corpus.versions,
                                   corpus.pins_of(reply), corpus.exclusive, fixed=frozenset(corpus.entry_pins))[1]
    reasons += [(f, PLAN_PAGE) for f in rest if f.get(PLAN_PAGE)]   # tickable elsewhere, not yet on a plan page (Robin, Nov 12)
    rows, groups, ticked = scorecard.fix_table(usable, earlier.stored, names, role_of, find)
    projected = projected_rows(corpus, posting, reply, earlier, usable, groups)
    if projected is not None:                        # the best combination starts ticked, each row its real effect (build 7.7);
        # an unprojected rewrite or trim keeps its tick from before 7.7 (Robin, Nov 14)
        ticked = [i in projected["chosen"] or (projected["kept"][i] and ticked[i]) for i in range(len(groups))]
        for row, said in zip(rows, projected["effects"]):
            row["effect"] = said
    if remembered is not None:                       # your last ticks from this page and review (§2.6)
        ticked = [all(usable[j] in remembered["fixes"] for j in group) for group in groups]
    return {"fixes": usable, "gaps": rest, "refused": None if usable else "no_usable_fix",
            "rows": rows, "groups": groups, "ticked": ticked, "remembered": remembered is not None,
            "projection": None if projected is None else {k: projected[k] for k in ("now", "score", "chosen")},
            "projection_said": None if projected is None else scorecard.projection_line(projected),
            "waiting": waiting_page(conn, posting["id"]), "revising": running,
            "gap_lines": [scorecard.gap_line(f, reason, earlier.stored, names) for f, reason in reasons], **words}


def asking_fixes(conn: sqlite3.Connection, posting_id: int, application: dict | None) -> dict:
    """Revise's Ask for fixes (issue #153, §5): {fixes_unasked, review_verdict, asking_fixes}. `fixes_unasked` is true
    when the page's review skipped review_fixes, since they couldn't change its verdict or since policy.fixes_mode was
    ask (issue 300), so Revise offers to ask them; `review_verdict` is the page's, so a page not at send says so;
    `asking_fixes` is {job_id, state} while that ask (a review_resume job with `fixes_only`) is queued, running or
    waiting for its batch, else None."""
    pending = db.pending_review(conn, posting_id)
    job = db.get(conn, "job", pending["id"]) if pending and pending["state"] in ("queued", "running", "waiting") else None
    asking = job is not None and bool((job["payload"] or {}).get(review.FIXES_ONLY))
    return {"fixes_unasked": application is not None and review.fixes_unasked(application["review"]),
            "review_verdict": application["review_verdict"] if application is not None else None,
            "asking_fixes": {"job_id": job["id"], "state": job["state"]} if asking else None}


def candidates(corpus: Corpus, reply: dict, earlier: review.Review) -> dict[str, scorecard.Candidate]:
    """The bullets a page made from this review's fixes could print (build 7.7): the page's own, in print order, each
    with the review's key for it (B1..), then the spares the review was offered (§2.6, The projected score)."""
    role = printed_role(corpus)
    keys = {b.get("bullet_id"): b.get("id") for b in review_score.model_reply(earlier.stored).get("bullets") or [] if b.get("bullet_id")}
    keys.update({b.get("id"): b.get("key") for b in ((earlier.stored or {}).get("view") or {}).get("bullets") or [] if b.get("id")})
    out = {b["id"]: scorecard.Candidate(b["id"], printed(corpus, b), role(b["id"]), True, keys.get(b["id"])) for b in reply["bullets"]}
    for bid in sorted(earlier.spare):
        if bid in corpus.bank and bid not in out:
            out[bid] = scorecard.Candidate(bid, corpus.bank[bid][1], role(bid), False)
    return out


def page_rules(corpus: Corpus, posting: dict, reply: dict):
    """The rules a projected page keeps that Python can check (§2.6, The projected score): at most six bullets a role
    (a role the page already prints past six may only shrink), the pins (L21 among them: the founding gate is gone,
    issue 76), one version a group and the founding bullet's excluded pairs; the Jobigent entry may come in on any page
    since issue 556. Page length stays the Revise's check. Returns valid(page: list of bullet IDs) -> bool."""
    role = printed_role(corpus)
    on = [b["id"] for b in reply["bullets"]]
    pins = corpus.pins_of(reply) & set(on)
    now = Counter(role(b) for b in on)

    def valid(page: list[str]) -> bool:
        here = set(page)
        counts = Counter(role(b) for b in page)
        return (pins <= here
                and all(n <= max(clarity.MAX_PER_ROLE, now[r]) for r, n in counts.items())
                and all(len(here & set(g["bullets"])) <= 1 for g in corpus.versions)
                and not any(pair <= here for pair in corpus.exclusive))
    return valid


def projected_rows(corpus: Corpus, posting: dict, reply: dict, earlier: review.Review, usable: list[dict],
                   groups: list[list[int]]) -> dict | None:
    """The projection over the Scorecard's rows (build 7.7): {now, score, chosen, effects, kept}, the page's projection as
    it stands, the best combination's, the rows it ticks, each row's effect in words, and the rows that keep their tick
    from before 7.7 (an unprojected rewrite or trim, Robin, Nov 14); None for a review the
    projection can't read (one from before 7.7, or a v2 or typed review that kept no view)."""
    try:
        proj = scorecard.Projector(earlier.stored, candidates(corpus, reply, earlier))
    except scorecard.Unprojected:
        return None
    terms = scorecard.posting_terms(posting.get("requirement_list") or [], posting.get("jd_text") or "", corpus.vocabulary[0])
    fixes = [[usable[j] for j in group] for group in groups]
    got = scorecard.best_combination(proj, fixes, page_rules(corpus, posting, reply), terms)
    return {**got, "effects": [scorecard.projected_effect(proj, g, terms)["said"] for g in fixes],
            "kept": [scorecard.unprojected(proj, g, terms) for g in fixes]}


def projected_score(corpus: Corpus, posting: dict, reply: dict, earlier: review.Review | None, fixes: list[dict]) -> float | None:
    """The projection of the page the ticked fixes would make (build 7.7), what a Revise stores beside the score its
    review gives; None with no review, no fix, or a review the projection can't read. The reply loses the bullets the
    bank has deleted first, as fix_choices reads it, so every caller projects from the page the fixes were chosen on
    and no deleted bullet is looked up (issue #65)."""
    if earlier is None or not fixes:
        return None
    reply = without_deleted(corpus, reply)[0]
    try:
        proj = scorecard.Projector(earlier.stored, candidates(corpus, reply, earlier))
    except scorecard.Unprojected:
        return None
    page = proj.applied(proj.page, fixes)
    return None if page is None else round(proj.score(page), 1)


def revise_running(conn: sqlite3.Connection, posting_id: int) -> dict | None:
    """{job_id, state} of the posting's revise job while it is queued, running or waiting for its batch, else None: the Revise
    modal then says a revise for this page is running, with Cancel, never the review (§6, issue #65)."""
    pending = db.pending_revise(conn, posting_id)
    return {"job_id": pending["id"], "state": pending["state"]} if pending and pending["state"] in ("queued", "running", "waiting") else None


def remembered_revise(conn: sqlite3.Connection, posting_id: int, application: dict, usable: list[dict]) -> dict | None:
    """{fixes, change}: what you last sent from this page and its review, your ticks and your words, or None for the
    defaults and an empty box: the payload of the posting's newest revise_resume job, when it named its fixes or a
    change, each fix still a usable fix of this review, and either it is queued or it started from this review, as the
    `earlier_review` it kept once it ran says, none when the page had no review (§2.6, issue #37). A failed, dismissed,
    held or skipped job, or one that kept no `earlier_review`, supplies none. After Use revised, or a new review of the
    page, the review differs, so the defaults return."""
    last = db.latest_job(conn, "revise_resume", posting_id)
    if not last:
        return None
    job = db.get(conn, "job", last["id"])
    payload = job["payload"] or {}
    fixes, change = payload.get("fixes") or [], payload.get("change") or ""
    if not (fixes or change) or any(fix not in usable for fix in fixes):
        return None
    sent = {"fixes": fixes, "change": change, "refused": (job["result"] or {}).get("refused") if job["state"] == "done" else None}
    if job["state"] == "queued":
        return sent
    if job["state"] not in ("needs_input", "done"):
        return None
    result = job["result"] or {}
    kept = result if "earlier_review" in result else (result.get("detail") or {})
    if "earlier_review" not in kept:
        return None
    return sent if kept["earlier_review"] == current_review(application) else None


def waiting_page(conn: sqlite3.Connection, posting_id: int) -> dict | None:
    """{job_id, score} of the posting's revised page waiting beside the current one, else None (§5); a page code built
    has no review, so its score is its projection, with `projected` true (issue #96)."""
    pending = db.pending_revise(conn, posting_id)
    job = db.get(conn, "job", pending["id"]) if pending else None
    if not db.revise_is_waiting(job):
        return None
    detail = job["result"]["detail"]
    if detail.get("structural"):
        return {"job_id": job["id"], "score": detail.get("projected"), "projected": True}
    return {"job_id": job["id"], "score": detail.get("revised_score")}


WORDS_WHERE = re.compile(r"(?:summary|skills|phrases)\b")   # a failure in words no bank move mends: the summary, skills, phrases
FALLBACK_LEAD = "Code couldn't land your fixes alone, so the tailor revised the page:"   # the Revise's line, then each reason (#96)


def words_failure(f: dict) -> bool:
    """A failure only a model pass can mend, since no bank bullet moved, swapped, dropped or added does: one in the
    summary, the skills rows or the claimed phrases (issue #96)."""
    return bool(WORDS_WHERE.match(f.get("where") or ""))


def fallback_said(corpus: Corpus, reply: dict, failures: list[dict]) -> tuple:
    """Why a structural Revise falls back to the model pass, each reason in plain words, with no ID (issue #96)."""
    names = view_names(corpus, reply)
    return tuple(dict.fromkeys(rule_said(corpus, names, f) for f in failures))


def revise_plan(conn: sqlite3.Connection, posting: dict, chosen: list[dict] | None = None,
                change: str | None = None, *, reader: ledger.Reading | None = None,
                job_id: int | None = None, told: dict | None = None) -> tuple[str | None, RevisePlan | None]:
    """(why a Revise can't run on this posting, None), or (None, what it starts from).
    `chosen` is the fixes you ticked, each of which must still be a usable fix of this
    review; None takes them all, for a job queued before the ticks. `change` is Robin's own
    change in words, which may go alone, on a page with no review too (issue #37). The route
    and the job both ask, so every other refusal is the same one (§2.6, §5). The ticked moves, swaps, drops and
    adds are applied in code on every page (issue #96): with no change in words and no rewrite or trim, the Revise is
    structural and code builds the page; a fix the code can't apply, or one that would break a rule of the page, is
    refused in plain words as on a plan page (issue #26), and a failure only words mend (the summary, the skills rows),
    or on a variant page a rule the landed page already breaks, falls back to the model pass, `fallback` saying why.
    Written names are read by `reader`: the route passes one that defers them
    (`ledger.Deferred`), so the route costs no call, and the job reads them with the real
    reader, charged to `job_id`, and refuses there when a name is unknown, setting `told["names"]` (#72, fix rounds 4
    to 6). A refused Revise reads every sentence its refusal's checks read in the same one call."""
    refused, start = revise_start_point(conn, posting)
    if refused:
        return refused, None
    application, pdf_path, earlier, reply, usable, _ = start
    change = " ".join((change or "").split()) or None
    if earlier is None and not change:
        return ticks_refused(application), None
    if not usable and not change:
        return "no_usable_fix", None
    if chosen is not None and not chosen and not change:
        return "no_fix_ticked", None
    if chosen is not None and (again := next((fix for i, fix in enumerate(chosen) if fix in chosen[:i]), None)):
        return f"repeated_fix: {again['action']} {again['target']!r}", None
    if chosen is not None and any(fix not in usable for fix in chosen):
        return "fixes_changed", None
    if chosen is not None and half_swap(chosen):
        return "half_swap", None
    fixes = usable if chosen is None else chosen
    corpus = Corpus()
    planned = "plan" in reply
    built = structural(fixes, change)                # code builds the page: no model call (issue #96)
    begin, restored = bank_wording(reply) if (change and planned) or not rewrites_enabled() else (reply, [])   # (fix round 1)
    begin, gone = without_deleted(corpus, begin)     # a bullet deleted from the bank since the page landed (Robin, Nov 12)
    if change and (broken := change_refusal(corpus, begin, change)):   # a change code can read as breaking a pin or a cap (issue #37)
        return broken, None
    kept_parts = dict(start=begin, restored=tuple(restored), gone=tuple(gone))
    in_code = [f for f in fixes if f["action"] in STRUCTURAL]
    if planned or built or in_code:                  # applied and checked in code before anything is queued (Robin, Nov 12)
        rewrites = False if change and planned else rewrites_enabled()   # his words on a plan page run with rewrites off (#37)
        reader = reader or names_reader(conn, job_id)   # the job's real reader; the route defers (#72, fix round 5)
        kept: dict = {}

        def checks(r: ledger.Reading):
            moved_now: list[dict] = []               # each run its own list: batched runs it twice (#72, fix round 6)
            out = plan_revision(corpus, begin, posting, in_code, moved_now, rewrites=rewrites, reader=r)
            if r.collecting and (planned or built):  # plan_refusal's checks gathered too: one name call for all (fix round 6)
                for some in refusal_fix_sets(in_code):
                    plan_revision(corpus, begin, posting, some, rewrites=rewrites, reader=r)
            kept["moved"] = moved_now
            return out
        revised, why = ledger.batched(reader, checks)
        moved = kept["moved"]
        cant = [f for f in why if f["layer"] == "revise"]   # a fix the code can't apply: refused on every page (issue #26)
        if not (planned or built):                   # a variant page's model pass: its moves applied first (issue #96)
            if cant:
                return plan_refusal(corpus, begin, posting, in_code, cant, rewrites=rewrites, reader=reader), None
            return None, RevisePlan(application, pdf_path, earlier, reply, fixes, change=change,
                                    start=revised, restored=tuple(restored), gone=tuple(gone), moved=tuple(moved), ticked=tuple(in_code))
        words = [f for f in why if words_failure(f)] if not change else []
        rules = [f for f in why if f not in words]
        if rules and not planned and not cant:       # a rule the variant page already breaks: today's model pass mends it (#96)
            standing = plan_revision(corpus, begin, posting, [], rewrites=rewrites, reader=reader)[1]
            already = {f["message"] for f in standing}
            words += [f for f in rules if f["message"] in already]
            rules = [f for f in rules if f["message"] not in already]
        if rules:                                    # in plain words, with what to untick (issue #26)
            refused = plan_refusal(corpus, begin, posting, in_code, rules, rewrites=rewrites, reader=reader)
            if told is not None:                     # a name the ledger can't account for: the job says why (fix round 6)
                told["names"] = any(UNKNOWN_NAME.search(f.get("message") or "") for f in rules)
            return refused, None
        fallback = fallback_said(corpus, revised, words) if words else ()
        if fallback and not planned:                 # a variant page's model pass, as today, from the page as it landed
            return None, RevisePlan(application, pdf_path, earlier, reply, fixes, change=change, fallback=fallback, **kept_parts)
        return None, RevisePlan(application, pdf_path, earlier, reply, fixes, revised, change, begin, tuple(restored), tuple(gone),
                                tuple(moved), structural=built and not fallback, fallback=fallback, failed=tuple(words))
    return None, RevisePlan(application, pdf_path, earlier, reply, fixes, change=change, **kept_parts)


# ---------------------------------------------------------------- Robin's own change, in words (issue #37)

CHANGE_LEAD = "Your change would leave the page breaking a rule."   # a change refused in code: its first sentence
CHANGE_LAYER = "your_change"                         # his words as a revision lists them, beside the review's fixes
TAKES_OUT = re.compile(r"\b(?:drop|remove|cut|delete|take out|lose|swap|replace|instead of|in place of)\b", re.I)
CLAUSES = re.compile(r"[.;,]|\b(?:and|but)\b", re.I)   # a pin blocks a change only when the move is in its clause (fix round 1)
MOVES = re.compile(r"\b(?:drop|remove|cut|delete|take out|lose|swap|replace|move|reorder|rewrite|reword|shorten|trim)\b", re.I)
ADDS = re.compile(r"\b(?:add|include|insert|bring in|put in)\b", re.I)


def named_in(text: str, phrases: dict[str, list[str]]) -> list[str]:
    """The keys whose phrases `text` names, whole words in any case, a longer phrase claiming its words first, so
    "Senior Software Engineer" never also names "Software Engineer"."""
    flat, found = " ".join(text.split()), []
    for phrase, key in sorted(((p, k) for k, ps in phrases.items() for p in ps if p), key=lambda x: -len(x[0])):
        pattern = re.compile(rf"(?<![\w-]){re.escape(phrase)}(?![\w-])", re.I)
        if pattern.search(flat):
            flat = pattern.sub(lambda m: " " * len(m[0]), flat)
            found.append(key)
    return list(dict.fromkeys(found))


def change_refusal(corpus: Corpus, reply: dict, change: str) -> str | None:
    """Why Robin's change can't run, read in code before anything is queued, or None: a change that names a pinned
    bullet the page prints (by its ID or its first words) beside a word that takes it out, moves or rewords it, in the
    same clause (split at a period, semicolon or comma, and at "and" and "but"); or one
    that adds, with no word that takes a bullet out, to a heading already at the role cap, naming the heading or a bank
    bullet of it. In #29's plain words, with no ID; anything code can't read this way goes to the tailor, whose reply
    says when it can't follow it (issue #37). Costs no call."""
    names = view_names(corpus, reply)
    role = (lambda bid: plan_role(corpus, bid)) if "plan" in reply else (lambda bid: role_of(corpus, bid))
    ids = [b["id"] for b in reply["bullets"]]
    rules = []
    pins = {bid: [bid] + ([plain.opening(corpus.bank[bid][1]).removesuffix("...").rstrip(" ,;.")] if bid in corpus.bank else [])   # (fix round 2)
            for bid in corpus.pins_of(reply) if bid in ids}
    moved = [bid for clause in CLAUSES.split(change) if MOVES.search(clause) for bid in named_in(clause, pins)]   # the same clause only
    if moved:
        for bid in dict.fromkeys(moved):
            if bid in corpus.entry_pins:
                header, at = corpus.entry_pins[bid]
                rules.append(f"{plain.capital(names.bullet(bid))} always prints {plain.ORDINALS.get(at, f'{at}th')} under "
                             f"{heading_named(corpus, names, header)}.")
            else:
                rules.append(f"{plain.capital(names.bullet(bid))} always prints on this page.")
    if ADDS.search(change) and not TAKES_OUT.search(change):
        counts: dict[str, int] = {}
        for bid in ids:
            counts[role(bid)] = counts.get(role(bid), 0) + 1
        full = {h for h, n in counts.items() if n >= clarity.MAX_PER_ROLE}
        headings = {h: [review_inputs.role_title(corpus.roles[h])] + (["Research Experience"] if h == "graHeader" else [])
                    for h in full if h in corpus.roles}
        spare = {bid: [bid] for bid in corpus.bank if bid not in ids and role(bid) in full}
        for h in dict.fromkeys([*named_in(change, headings), *(role(b) for b in named_in(change, spare))]):
            rules.append(f"{heading_named(corpus, names, h)} would print {counts[h] + 1} bullets, over the "
                         f"{clarity.MAX_PER_ROLE} a heading may print.")
    if not rules:
        return None
    return " ".join([CHANGE_LEAD, *dict.fromkeys(rules), "Change your words and send it again."])


class ChangeRefused(Exception):
    """The plan call's reply says it can't follow Robin's change: the job ends done with the line, no page lands, and the
    Scorecard shows the line above his words (fix round 1)."""

    def __init__(self, line: str):
        super().__init__(line)
        self.line = line


def undone_fixes(corpus: Corpus, reply: dict, ticked: list[dict]) -> list[dict]:
    """A pass's failures for undoing what Robin ticked: a bullet he ticked to drop back on the page, the bullet a ticked
    swap took out put back or the one it brought in missing, a bullet a ticked add brought in missing (issue #96), or a
    bullet a ticked move placed no longer where the ticked moves, read in order, put it (`move_place`; issue #96): first
    under its heading after a pin in its place, or, when a later ticked move leads that heading, right after the bullet
    before it there, so two lines never ask for two firsts (fix round 2). Each fails the pass in code like any rule, and
    the next pass is told which (fix round 1)."""
    ids, out = [b["id"] for b in reply["bullets"]], []
    names = view_names(corpus)
    moved = [b for b in reply["bullets"]]
    for fix in ticked:                                # the page with the ticked moves made again: where each must stand
        if fix["action"] == "move" and (bid := fix.get("target_id")) in [b["id"] for b in moved]:
            kept = next(b for b in moved if b["id"] == bid)
            moved = [b for b in moved if b["id"] != bid]
            moved.insert(move_place(corpus, moved, bid), kept)
    heading = lambda bullets, bid: [b["id"] for b in bullets if b["id"] in corpus.backers and role_of(corpus, b["id"]) == role_of(corpus, bid)]

    def before(bid: str) -> str | None:
        """The bullet the ticked moves put directly before `bid` under its heading, None where it leads (after its pins)."""
        there = heading(moved, bid)
        at = there.index(bid)
        pins = next((k for k, x in enumerate(there) if corpus.entry_pins.get(x, (None, 0))[1] != k + 1), len(there))
        return None if at <= pins else there[at - 1]

    for fix in ticked:
        bid = fix.get("target_id")
        if fix["action"] in UNDOABLE and bid in ids:
            what = "drop" if fix["action"] == "drop" else f"swap for {fix['with']}"
            out.append(fail("revise", bid, f"Leave {bid} off the page: Robin ticked its {what}, and no pass undoes a fix he ticked.",
                            said=f"{plain.capital(names.bullet(bid))} is back on the page, and you ticked its "
                                 f"{'drop' if fix['action'] == 'drop' else 'swap'}."))
        if fix["action"] == "swap" and (new := fix.get("with")) and new in corpus.backers and new not in ids:
            out.append(fail("revise", new, f"Put {new} back on the page, in {bid}'s place: Robin ticked its swap, and no pass "
                                           "undoes a fix he ticked.",
                            said=f"{plain.capital(names.bullet(new))} is off the page, and you ticked its swap."))
        elif fix["action"] == "add" and (new := fix.get("with")) and new in corpus.backers and new not in ids:
            out.append(fail("revise", new, f"Put {new} back on the page, last under its heading: Robin ticked its add, and no pass "
                                           "undoes a fix he ticked.",
                            said=f"{plain.capital(names.bullet(new))} is off the page, and you ticked its add."))
        elif fix["action"] == "move" and bid in corpus.backers and bid not in ids:
            out.append(fail("revise", bid, f"Put {bid} back on the page, where its move put it: Robin ticked its move, and no pass "
                                           "undoes a fix he ticked.",
                            said=f"{plain.capital(names.bullet(bid))} is off the page, and you ticked its move."))
        elif fix["action"] == "move" and bid in corpus.backers and heading(reply["bullets"], bid).index(bid) != heading(moved, bid).index(bid):
            if (prev := before(bid)) is None:
                message, said = (f"Put {bid} first under its heading, after any pin in its place",
                                 f"{plain.capital(names.bullet(bid))} no longer leads its heading")
            else:
                message, said = (f"Put {bid} right after {prev} under its heading",
                                 f"{plain.capital(names.bullet(bid))} no longer prints right after {names.bullet(prev)}")
            out.append(fail("revise", bid, f"{message}: Robin ticked its move, and no pass undoes a fix he ticked.",
                            said=f"{said}, and you ticked its move."))
    return out


def change_line(change: str) -> dict:
    """Robin's change as one more line of a variant page's revision, beside the review's fixes (issue #37)."""
    return fail(CHANGE_LAYER, "page", f"Robin's change, in his words; follow it unless a rule of the page forbids it: {change}")


def change_revision(reply: dict) -> str:
    """A plan page's previous attempt for his change: the landed page, the ticked fixes applied, nothing failed (issue #37)."""
    shown = {k: v for k, v in reply.items() if k not in ("changes", "change_refused", SUMMARY_CHANGE, "summary_asked", *CODE_KEYS)}
    return "Your reply:\n" + db.to_json(shown) + "\n\nWhat failed:\nnothing: change only what Robin's change below asks"


def half_swap(chosen: list[dict]) -> bool:
    """Does `chosen` hold one half of a swap across roles without the other, paired by `split` (§2.6)?"""
    halves = {}
    for fix in chosen:
        if fix.get("split"):
            halves.setdefault(fix["split"], set()).add(fix["action"])
    return any(actions != {"drop", "add"} for actions in halves.values())


def revise_start(conn: sqlite3.Connection, posting: dict) -> tuple:
    """What a Revise must find unchanged to land: the posting's state and variant and its newest tailor job (§2.6)."""
    tailored = db.latest_tailor(conn, posting["id"])
    return posting["state"], posting["variant"], tailored["id"] if tailored else None


def page_changes(corpus: Corpus, earlier: dict, revised: dict, fixes=()) -> dict:
    """What a revised page changed, by role: bullets moved, swapped (one out and one in, paired by

left out of the public code: the working candidate's own material
"""
    earlier = {**earlier, "bullets": [b for b in earlier["bullets"] if b["id"] in corpus.bank]}
    before, after = blocks(corpus, earlier), blocks(corpus, revised)
    text = {b["id"]: printed(corpus, b) for reply in (earlier, revised) for b in reply["bullets"]}
    was = {b["id"]: printed(corpus, b) for b in earlier["bullets"]}
    changes = {"moved": [], "swapped": [], "added": [], "dropped": [], "rewritten": []}
    for header in [*before, *(h for h in after if h not in before)]:
        role = corpus.roles.get(header, header)
        old, new = [b["id"] for b in before.get(header, [])], [b["id"] for b in after.get(header, [])]
        pairs, out, came = scorecard.pair_ids([i for i in old if i not in new], [i for i in new if i not in old], fixes, corpus.versions)
        for gone, kept in pairs:
            changes["swapped"].append({"role": role, "out": gone, "out_text": text[gone], "in": kept, "in_text": text[kept]})
        changes["dropped"] += [{"role": role, "id": i, "text": text[i]} for i in out]
        changes["added"] += [{"role": role, "id": i, "text": text[i]} for i in came]
        stayed_old, stayed_new = [i for i in old if i in new], [i for i in new if i in old]
        changes["moved"] += [{"role": role, "id": i, "text": text[i], "from": stayed_old.index(i) + 1, "to": stayed_new.index(i) + 1}
                             for i in stayed_new if stayed_old.index(i) != stayed_new.index(i)]
        changes["rewritten"] += [{"role": role, "id": i, "before": was[i], "after": text[i]} for i in stayed_new if was[i] != text[i]]
    return {**changes, "summary_changed": [s["text"] for s in earlier["summary"]] != [s["text"] for s in revised["summary"]],
            "skills_changed": earlier["skills"] != revised["skills"]}


def revise_resume(payload: dict, *, conn: sqlite3.Connection, job_id: int) -> dict:
    """Revise (§2.6). A structural Revise, all moves, swaps, drops and adds with no change in words, is built in code
    (`structural_pass`): no tailor call and no review, the page compiled and checked by the code layers, then waiting
    beside the current one with its projected score (issue #96). A page that fails a check there, and a Revise with a
    rewrite, a trim or his words, runs the model pass: tailor passes with the fixes you ticked and your change in words,
    up to policy.tailor_passes while layers fail, the moves applied in code first; the first page that passes is reviewed
    where a review follows (`review_follows`, issue 2019), and waits beside the current one for Use revised or Keep current. On a plan page a change makes a plan
    call a pass (issue #37), and so does a fallback. A change the plan call refuses ends the job done with `refused`, its
    line. Any stop, and every pass failing, leaves the current page untouched."""
    posting = db.get(conn, "posting", payload["posting_id"])
    posting_id = posting["id"]
    if payload.get(AUTO):                            # a version page's revise, from its review's fixes, in code (issue 383)
        return auto_revise(conn, job_id, posting)
    told: dict = {}
    refused, plan = revise_plan(conn, posting, payload.get("fixes"), payload.get("change"), job_id=job_id, told=told)   # names read here
    if refused:                                      # refused on a name: its line and way out, for the job's card (#72, round 6)
        return {"posting_id": posting_id, "skipped": refused,
                **({"refused": refused, "way_out": way_out(refused)} if told.get("names") else {})}
    tectonic(), file_name()                          # before anything is paid for
    passes = llm.policy()["tailor_passes"]
    before = review.page_hash(plan.pdf_path)
    began_from = revise_start(conn, posting)
    remove_work_dir(job_id)
    run = Run(conn, job_id, posting)
    run.research = kept_read(plan.reply)             # the read behind the page it starts from: never asked twice (issue 558)
    run.degree = kept_read(plan.reply, "degree")     # and its degree read (issue 627)
    # What the fixes project (build 7.7), before any pass: it reads only the plan and the corpus, so one that fails costs
    # no call and loses no page; stored on the revised page's review once it has one, or beside a structural page.
    projected = projected_score(run.corpus, posting, plan.reply, plan.earlier, plan.fixes)
    run.planned = False                              # a variant page's passes; a plan page's fixes are applied in code
    run.change, run.restored = plan.change, list(plan.restored)
    run.pre_applied = deleted_applied(plan.gone)     # the deleted bullets code took out before the first pass (Robin, Nov 12)
    if plan.reply.get(SUMMARY_CHANGE):               # a summary his own change wrote stays through later Revises (Robin, Nov 12)
        run.own_summary = (plan.reply["summary"], plan.reply[SUMMARY_CHANGE])
    run.start_summary = (plan.start or plan.reply).get("summary") or []   # every Revise's first pass names a summary line
                                                     # against the page it started from, never the call's reply (issue #89)
    words = [f for f in plan.fixes if f not in plan.ticked]   # what the model pass reads: the moves are applied in code (#96)
    run.standing = fix_lines(words) + ([change_line(plan.change)] if plan.change else [])
    run.revision = revision_field(plan.start, run.standing)
    if plan.ticked:                                  # a variant page's moves, applied in code before its model pass (issue #96)
        run.ticked = list(plan.ticked)
        run.pre_applied += list(plan.moved) + fixes_applied(run.corpus, plan, plan.ticked)
    page = refused = None
    reviewed = review_follows(conn, posting_id, plan.application["resume_path"])   # else his Review reads it (issue 2019)
    fallback, failed = list(plan.fallback), list(plan.failed)
    try:
        if plan.structural:                          # code builds the page: no tailor call and no review (issue #96)
            page, failed = structural_pass(run, plan)
            if page is None:                         # a check of the built page failed: the model pass, saying why
                fallback = list(fallback_said(run.corpus, run.last_reply, failed))
        if page is None and plan.revised is not None and "plan" in plan.reply:   # a plan page and his words, or a fallback: a plan
                                                     # call a pass (issue #37); a variant page's fallback is today's pass (#96)
            run.planned = True
            if plan.change:
                run.rewrites = False
                run.fixed = {**run.fixed, "rewrites": "off"}
            run.revision = change_revision(plan.revised) if plan.change else revision_field(plan.revised, failed)
            if not run.history:
                run.pre_applied = (deleted_applied(plan.gone) + list(plan.moved)
                                   + fixes_applied(run.corpus, plan))   # applied in code before the call; the summary's line
                                                     # is settle_summary's, after it (fix round 5)
            run.ticked, run.standing = list(plan.fixes), []     # his words ride in {change}; no pass undoes a tick (fix round 1)
        if page is None:
            first = len(run.history) + 1             # after a structural pass that failed, the model's passes follow it
            for n in range(first, first + passes):
                jobs.write_progress(conn, job_id, **{"pass": n - first + 1, "passes": passes})   # "Pass 2 of 3" (issue 457)
                if (page := run_pass(run, n, reviewed=reviewed)) is not None:
                    break
    except ChangeRefused as said:                    # the tailor can't follow his words: back to the box, no page (fix round 1)
        refused = said.line
    except jobs.NeedsInput as parked:                # it keeps every pass, the last reply and the working folder, as the loop does (§2.6)
        parked.detail = {"last_reply": run.last_reply, **(parked.detail or {}), "passes": run.history, "work_dir": relative(work_dir(job_id))}
        raise
    except jobs.Cancelled:                           # you cancelled it: the current page stands, no revised one waits (§2.1, Cancelling)
        remove_work_dir(job_id)
        raise
    application_id = plan.application["id"]
    built = plan.structural and page is not None and page.review is None and len(run.history) == 1   # code's page, no model pass
    if built:                                        # the page code built prints exactly the bullets its projection scored (#96)
        projected = projected_of(run.corpus, posting, plan.reply, plan.earlier, [b["id"] for b in page.got.fields["bullets"]])
    if projected is not None and page is not None and page.review is not None:
        page.review.stored["projected"] = {"score": projected, "earlier": plan.earlier.score}   # shown beside its own score
    summary = {"posting_id": posting_id, "application_id": application_id, "earlier_score": plan.earlier.score if plan.earlier else None,
               "revised_score": page.score if page and page.review else None, "projected": projected, "fixes": plan.fixes,
               **({"change": plan.change} if plan.change else {}),
               **({"structural": True} if built else {}),
               **({"fallback": " ".join([FALLBACK_LEAD, *fallback])} if fallback and not built else {}),
               "earlier_review": plan.earlier.stored if plan.earlier else None,
               "revised_review": page.review.stored if page and page.review else None}
    if page is None or page.review_stopped:          # no pass passed, or its review wouldn't join: the earlier page stands (§2.6)
        remove_work_dir(job_id)
        return {**summary, "landed": "earlier", **({"refused": refused} if refused else {}), "passes": len(run.history), "layers": run.history,
                "revised_reply": run.last_reply, "models": dict(run.readers.models),
                **({"review_stopped": page.review_stopped} if page is not None else {})}
    got = page.got
    raise jobs.NeedsInput(db.REVISE_WAITING, detail={
        **summary, "pdf": relative(page.compiled.pdf), "columns": page.review.columns if page.review else dict(review.NO_REVIEW),
        "changes": page_changes(run.corpus, without_deleted(run.corpus, plan.reply)[0], got.fields, plan.fixes),   # deleted bullets: in `applied` (fix round 4 of #79)
        "tailor_model": got.model, "tailor_prompt_hash": got.prompt_hash,
        "resume_path": plan.application["resume_path"],
        "page_hash": before, "began_from": list(began_from), "landing": landing_parts(run, page, application_id), "last_reply": got.fields,
        "passes": run.history, "work_dir": relative(work_dir(job_id))})


def fixes_applied(corpus: Corpus, plan: RevisePlan, fixes: list[dict] | tuple | None = None) -> list[dict]:
    """The ticked moves, swaps, drops and adds code applied, as a pass's `applied` lists them: what code did, and the
    fix's why (§2.6, issue #96)."""
    names = view_names(corpus, plan.reply)
    did = {"drop": lambda f: f"dropped {f['target_id']}", "swap": lambda f: f"swapped in {f['with']} for {f['target_id']}",
           "move": lambda f: f"moved {f['target_id']} to the top of its heading", "add": lambda f: f"added {f['with']}"}
    return [{"what": did[f["action"]](f), "why": f"your fix: {names.replace(f.get('serves') or '').strip() or 'the review asked for it'}"}
            for f in (plan.fixes if fixes is None else fixes) if f["action"] in did]


def projected_of(corpus: Corpus, posting: dict, reply: dict, earlier: review.Review | None, ids: list[str]) -> float | None:
    """The projection of a page printing exactly `ids`, read by the review the Revise started from: what a structural
    Revise stores beside its page, since no review reads it (issue #96). None with no review, one the projection can't
    read, or a bullet that review never read."""
    if earlier is None:
        return None
    try:
        proj = scorecard.Projector(earlier.stored, candidates(corpus, without_deleted(corpus, reply)[0], earlier))
    except scorecard.Unprojected:
        return None
    return round(proj.score(list(ids)), 1) if all(b in proj.candidates for b in ids) else None


def structural_pass(run: Run, plan: RevisePlan) -> tuple[Page | None, list[dict]]:
    """A structural Revise's page (issue #96; on a plan page since Robin, Nov 12): the ticked moves, swaps, drops and adds
    applied in code (`plan_revision`), the page compiled and checked by the code layers (structure, the ledger, the
    tells, clarity, the PDF checks), and nothing else: no tailor call, no page read and no review. Its text is the landed
    page's, so its model and prompt hash stay that page's. One pass, recorded in `layers` as a pass is, each fix under
    `applied`, marked `code`. (the Page, []), or (None, the failures) when the page fails a check."""
    corpus, reply = run.corpus, json.loads(json.dumps(plan.revised))
    applied = (deleted_applied(plan.gone) + list(plan.moved) + fixes_applied(corpus, plan)
               + settle_summary(run, reply))   # the version's summary, or his, named against the page it started from
    failures, warnings, report, compiled = checked_page(run, 1, reply, applied)
    entry = {"pass": 1, "code": True, "failures": failures, "warnings": warnings, "applied": applied, "placed": placed(corpus, reply),
             **({"restored": list(plan.restored)} if plan.restored else {}),
             "changes": [], "reply": json.loads(json.dumps(plan.revised))}
    run.history.append(entry)
    run.last_reply = reply
    plain.annotate(entry, view_names(corpus, reply))
    if failures:
        return None, failures
    got = llm.Reply(reply, plan.application.get("tailor_model") or "", plan.application.get("tailor_prompt_hash") or "",
                    None)                            # no call: the landed page's call wrote the text
    return Page(1, compiled, got, report, [], warnings, None), []


def waiting_revise(conn: sqlite3.Connection, job_id: int) -> dict:
    """The revise job with a revised page waiting, or ValueError: what Use revised and Keep current start from (§2.6, §5)."""
    job = db.get(conn, "job", job_id)
    if not db.revise_is_waiting(job):
        raise ValueError("This job has no revised page waiting.")
    return job


def use_revised(conn: sqlite3.Connection, job_id: int) -> dict:
    """Use revised: land the waiting page with the landing's checks, in one transaction, with
    no model call. A refusal raises ValueError naming its check, and changes nothing, so the
    page stays beside the current one until Keep current. The older page and the work folder
    go only after the commit (§2.6, §5)."""
    with db.transaction(conn):
        job = waiting_revise(conn, job_id)
        detail = job["result"]["detail"]
        done = landed_revised(conn, job_id, job["payload"]["posting_id"], detail)
        if (detail.get("structural") and review_follows(conn, done["posting_id"], detail["resume_path"])
                and (night := overnight_review_start(conn)) is not None):   # its real review, overnight (#96; issue 2019)
            done["review_job_id"] = jobs.enqueue(conn, "review_resume", {"posting_id": done["posting_id"], REVIEW_FOR: done["resume_path"]},
                                                 priority=jobs.CONSOLE_PRIORITY, parent_job_id=job_id, overnight=True, run_after=night)
        jobs.finish_parked(conn, job_id, done)
    retire_pages(done["posting_id"], done["resume_path"])
    remove_work_dir(job_id)
    return done


def landed_revised(conn: sqlite3.Connection, job_id: int, posting_id: int, detail: dict) -> dict:
    """Use revised's checks and landing, inside the caller's transaction: nothing sent, the page unchanged since the
    revise started, the posting's state and variant and its newest tailor job the ones it started from; then the three
    files copied into the job's own folder and the application switched to them. The done result a landing holds,
    `landed: revised`; a refusal raises ValueError naming its check and changes nothing. Use revised calls it, and so
    does the version page's revise, which lands by itself (issue 383) (§2.6, §5)."""
    posting = db.get(conn, "posting", posting_id)
    fresh = db.get(conn, "application", detail["application_id"])
    current = ROOT / fresh["resume_path"] if fresh["resume_path"] else None
    refused = ("sent_application" if fresh["submitted_at"] is not None
               else "resume_changed" if fresh["resume_path"] != detail["resume_path"] or current is None or not current.is_file()
               or review.page_hash(current) != detail["page_hash"]
               else "superseded" if list(revise_start(conn, posting)) != detail["began_from"] else None)
    if refused:
        raise ValueError(plain.refusal("The revised page can't land", refused))
    pdf_path = db.file_under(detail["pdf"], OUT)
    if pdf_path is None or not all(pdf_path.with_suffix(suffix).is_file() for suffix in PAGE_FILES):
        raise ValueError(REVISED_GONE)
    path = copy_files(posting["id"], job_id, pdf_path)
    record_page(conn, posting, path, model=detail["tailor_model"], prompt_hash=detail["tailor_prompt_hash"],
                variant=detail["last_reply"]["variant"], columns=detail["columns"])
    return {**detail["landing"], "posting_id": posting["id"], "application_id": fresh["id"], "resume_path": path,
            "tex_path": str(Path(path).with_suffix(".tex")), "last_reply": detail["last_reply"], "layers": detail["passes"],
            "earlier_score": detail["earlier_score"], "revised_score": detail["revised_score"],
            "projected": detail.get("projected"), "fixes": detail["fixes"],
            "changes": detail["changes"], "landed": "revised",
            **{k: detail[k] for k in ("earlier_review", "revised_review", "change", "structural") if k in detail}}


REVIEW_FOR = "page"                                  # an overnight review's payload: the landed page it reviews, unless one ran first


def overnight_review_start(conn: sqlite3.Connection) -> str | None:
    """When a structurally revised page's own review may run, once Use revised lands it: from the night's start, as a
    Tonight add's, with Nightly on and a budget; None, and no review queued, otherwise (issue #96, §2.1 Overnight)."""
    n = llm.tonight(conn)
    return llm.tonight_start(n) if n["on"] and n["budget"] is not None else None


def kept_result(job: dict) -> dict:
    """A waiting revise's done result when its page is discarded: the earlier page stands (§2.6). A stored result
    that lacks what a done result keeps still settles: what's missing is recorded as absent (None), and the two
    reviews are left out when it kept none, as before UI 2 (§5)."""
    detail = (job["result"] or {}).get("detail") or {}
    passes = detail.get("passes")
    return {"posting_id": job["payload"]["posting_id"], "application_id": detail.get("application_id"), "landed": "earlier",
            "earlier_score": detail.get("earlier_score"), "revised_score": detail.get("revised_score"),
            "projected": detail.get("projected"), "fixes": detail.get("fixes"),
            "changes": detail.get("changes"), "passes": len(passes) if isinstance(passes, list) else None, "layers": passes,
            "revised_reply": detail.get("last_reply"), "models": (detail.get("landing") or {}).get("models"),
            **{k: detail[k] for k in ("earlier_review", "revised_review", "change", "structural") if k in detail}}


def keep_current(conn: sqlite3.Connection, job_id: int) -> dict:
    """Keep current: discard the waiting page and its work folder; the landed page and its review stay untouched (§2.6, §5)."""
    with db.transaction(conn):
        done = kept_result(waiting_revise(conn, job_id))
        jobs.finish_parked(conn, job_id, done)
    remove_work_dir(job_id)
    return done


def replace_waiting(conn: sqlite3.Connection, job_id: int, replaced_by: int) -> dict:
    """A confirmed Revise while a page waits: discard it as Keep current does, the job done with `replaced_by` the new
    revise, inside the caller's transaction. The caller removes the work folder after its commit (§2.6, §5)."""
    done = {**kept_result(waiting_revise(conn, job_id)), "replaced_by": replaced_by}
    jobs.finish_parked(conn, job_id, done)
    return done


# ---------------------------------------------------------------- the version route (issue 383)

VERSION = "version"                                  # policy.tailor_select version: the posting's version as it stands (§2.6, §7)
AUTO = "auto"                                        # a revise_resume's payload: a version page's revise, with no click (issue 383)
WORDS_ONLY = "only a model pass changes a bullet's words"   # why the version page's revise skips a rewrite or a trim


def version_reply(corpus: Corpus, variant: str) -> dict:
    """The posting's version as a reply: its bullets in print order, each tagged with its page projects, its summary word
    for word and its skills rows; no rewrite and no phrase (issue 343; the version route's page, issue 383)."""
    ex = corpus.exemplars[variant]
    pages = {p["id"] for p in corpus.page_projects()}
    return {"variant": variant, "summary": version_summary(corpus, variant), "phrases": [],
            "skills": [{"label": label, "terms": list(terms)} for label, terms in ex["skills"]],
            "bullets": [version_bullet(corpus, bid, pages) for _, ids in ex["roles"] for bid in ids]}


def version_bullet(corpus: Corpus, bid: str, pages: set | None = None) -> dict:
    """A bank bullet as a reply prints it: tagged with the page projects that back it, never rewritten."""
    pages = pages if pages is not None else {p["id"] for p in corpus.page_projects()}
    return {"id": bid, "projects": [p["id"] for p in corpus.backers.get(bid, []) if p["id"] in pages], "rewrite": None, "facts": []}


@dataclass
class Built:
    """A version page as code built it: the reply, what failed, the warnings, the tells' report, the compile and what
    code changed (the posting's skills added) (issue 383)."""
    reply: dict | None
    failures: list
    warnings: list
    report: dict | None
    compiled: Compiled | None
    applied: list


def build_version(run, n: int = 1) -> Built:
    """The posting's version as it stands (policy.tailor_select version, issue 383): the version triage chose or the one
    picked in Tailor, its bullets, its summary word for word and its skills rows, the posting's own skills added by
    Python (issue 364); layer 0's structure on a version's page, then every code layer and the compiled page's checks,
    as a tailor pass is checked (`checked_page`). No model call: its summary is approved text and it holds no rewrite.
    `run` is a tailor Run, or a CodeRun where no job runs (bench-select version)."""
    corpus, posting = run.corpus, run.posting
    variant = posting.get("variant")
    if variant not in corpus.exemplars:
        return Built(None, [fail("structure", "variant", f"no exemplar for variant {variant}")], [], None, None, [])
    reply = version_reply(corpus, variant)
    applied = publications_rule(corpus, reply, page_research(run))   # Publications or the one line (issue 558)
    applied += education_rule(reply, page_degree(run))   # Education on page 1, first where it leads (issue 627)
    failures = check_structure(corpus, reply, variant=variant, jd=posting.get("jd_text") or "", shaped=True, rewrites=False)
    warnings, report, compiled = [], None, None
    if not failures:                                 # nothing below can read a reply that failed its structure
        failures, warnings, report, compiled = checked_page(run, n, reply, applied)
    warnings = [w for w in warnings if not w.startswith("phrases: only")]   # a version page claims no phrases of its own
    return Built(reply, failures, warnings, report, compiled, applied)


def version_pass(run: Run) -> Page | None:
    """The version route's one pass, in code (issue 383): the page build_version builds, recorded in `layers` as a pass
    is, marked `code` and with its `version`. The Page to land, or None when a check failed. Its reply names no model and
    no prompt hash, since no call wrote it."""
    built = build_version(run)
    if not built.failures:                           # page 1 filled in code before it lands (issue 952)
        filled = filled_page(run, 1, built.reply, built.compiled, rewrites=False)
        if filled.changed:
            built.reply, (built.failures, built.warnings, built.report, built.compiled) = filled.reply, filled.payload
            built.warnings = [w for w in built.warnings if not w.startswith("phrases: only")]
        built.applied += filled.applied
        built.warnings = [*built.warnings, *filled.warnings]
    reply = built.reply
    entry = {"pass": 1, "code": True, "version": run.posting.get("variant"), "failures": built.failures, "warnings": built.warnings,
             **({"applied": built.applied} if built.applied else {}), "placed": placed(run.corpus, reply) if reply else {},
             "changes": [], "reply": json.loads(json.dumps(reply))}
    run.history.append(entry)
    run.last_reply = reply
    plain.annotate(entry, view_names(run.corpus, reply))
    if built.failures:
        return None
    return Page(1, built.compiled, llm.Reply(reply, None, None, None), built.report, [], built.warnings, None)


def version_failure(run: Run) -> dict:
    """What the job's result says when the version page failed and the plan route ran instead (issue 383): the version,
    the first check it failed, in its line and in plain words, and every failure's line."""
    entry = run.history[-1]
    first = entry["failures"][0]
    return {"version": entry["version"], "check": first["message"], "said": first.get("said"),
            "failures": [f["message"] for f in entry["failures"]]}


def version_built(conn: sqlite3.Connection, posting_id: int, resume_path: str | None) -> bool:
    """Did the version route build the page at `resume_path`: does the done tailor job that landed it say `built:
    version` (issue 383)? A page a Revise, a rebuild or another route landed is not a version page."""
    if not resume_path:
        return False
    rows = conn.execute("""SELECT * FROM job WHERE kind IN ('tailor_resume', 'revise_resume') AND state = 'done'
                           AND json_extract(payload, '$.posting_id') = ? ORDER BY id DESC""", (posting_id,)).fetchall()
    for row in rows:
        result = db.decode("job", row)["result"] or {}
        if result.get("resume_path") == resume_path and "skipped" not in result:
            return row["kind"] == "tailor_resume" and result.get("built") == VERSION
    return False


def review_follows(conn: sqlite3.Connection, posting_id: int, resume_path: str | None) -> bool:
    """Is the page at `resume_path`, or the page a Revise makes from it, reviewed with no click: under
    policy.review_on_land always, and for a page the version route built whatever the knob says, since its fixes and its
    revise in code read its review (§2.1, The chain; §2.6; issue 2019, Robin, Dec 28: "review only when I ask")."""
    return llm.review_on_land() == "always" or version_built(conn, posting_id, resume_path)


class CodeRun:
    """What a version page's code passes read where no job runs them (bench-select version, issue 383): the corpus, the
    posting, the clarity check's domain, a name reader with no call, and a compile into the caller's own folder."""

    def __init__(self, corpus: Corpus, posting: dict, compile_page: Callable[[str], Compiled]):
        self.corpus, self.posting, self.compile_page = corpus, posting, compile_page
        self.domain = "travel" if TRAVEL.search(posting.get("jd_text") or "") else ""
        self.conn = self.job_id = None
        self.names = ledger.Reading()
        self.history: list[dict] = []


def fix_groups(fixes: list[dict]) -> list[list[dict]]:
    """The fixes in the order Revise lists them, a swap across roles (its two halves, paired by `split`) one group."""
    groups, at = [], {}
    for f in fixes:
        if (key := f.get("split")) and key in at:
            groups[at[key]].append(f)
            continue
        if key:
            at[key] = len(groups)
        groups.append([f])
    return groups


def fix_said(fix: dict) -> dict:
    """A fix as the version page's revise lists it: its action, the bullet it names, the one it brings in, and why the
    review offered it."""
    return {"action": fix["action"], "target": fix.get("target_id") or fix.get("target"), "with": fix.get("with") or None,
            "serves": fix.get("serves") or ""}


def code_fixes(run, posting: dict, reply: dict, earlier: review.Review | None, fixes: list[dict]) -> dict:
    """The version page revised in code from its review's fixes (issue 383, as bench-select keeps a swap): each fix Revise
    would build in code (a move, a swap, a drop or an add, a swap across roles with both halves), in the order Revise
    lists them, applied to the page as it stands (`plan_revision`), then its page compiled and checked as a tailor pass
    is (`checked_page`); a fix is kept only when the page still passes every check the version page passed, and skipped
    otherwise with the first check it breaks. No model call. {reply, kept, skipped, projected, page, base}: the page's
    reply with every kept fix, each kept and skipped fix (`fix_said`, a skipped one with its `why`), the projection of the
    final page by the review (`projected_of`), the last kept page's (failures, warnings, report, compile), None with none
    kept, and what the version page itself failed, which no fix is blamed for."""
    corpus = run.corpus
    begin = without_deleted(corpus, reply)[0]
    reader = run_names(run)
    start, start_rules = plan_revision(corpus, begin, posting, [], reader=reader)
    n = 1
    base_page = checked_page(run, n, json.loads(json.dumps(start)), [])
    base = {f["message"] for f in start_rules + base_page[0]}
    current, kept, skipped, page = begin, [], [], None
    for group in fix_groups(fixes):
        said = [fix_said(f) for f in group]
        if half_swap(group):
            skipped += [{**x, "why": "half of a swap across roles, whose other half the review didn't offer"} for x in said]
            continue
        revised, why = plan_revision(corpus, current, posting, group, reader=reader)
        if broke := [f for f in why if f["layer"] == "revise" or f["message"] not in base]:
            skipped += [{**x, "why": broke[0].get("said") or broke[0]["message"]} for x in said]
            continue
        n += 1
        found = checked_page(run, n, revised, [])
        if broke := [f for f in found[0] if f["message"] not in base]:
            skipped += [{**x, "why": f"the compiled page: {broke[0]['message']}"} for x in said]
            continue
        current, page = revised, found
        kept += said
    projected = projected_of(corpus, posting, reply, earlier, [b["id"] for b in current["bullets"]]) if kept else None
    return {"reply": current, "kept": kept, "skipped": skipped, "projected": projected, "page": page, "base": sorted(base)}


def auto_revise(conn: sqlite3.Connection, job_id: int, posting: dict) -> dict:
    """A version page's revise, with no click (issue 383; Robin, Nov 22): its review's fixes that code builds applied one
    at a time (`code_fixes`), each kept only while the page passes every check the version page passed. No model call
    and no review. The revised page lands by itself, through Use revised's checks (`landed_revised`), when at least one
    fix was kept and its projected score is above the version page's review score; otherwise the version page stays.
    Either way the result says which fixes it kept, which it skipped and why, and both scores. A page that isn't a
    version page, has no review, reads send, or offers no fix code builds is left with no compile."""
    posting_id = posting["id"]
    refused, start = revise_start_point(conn, posting)
    if refused:
        return {"posting_id": posting_id, AUTO: True, "skipped": refused}
    application, pdf_path, earlier, reply, usable, _ = start
    if not version_built(conn, posting_id, application["resume_path"]):
        return {"posting_id": posting_id, AUTO: True, "skipped": "not_a_version_page"}
    if earlier is None:
        return {"posting_id": posting_id, AUTO: True, "skipped": ticks_refused(application)}
    if earlier.verdict == "send":
        return {"posting_id": posting_id, AUTO: True, "skipped": "send"}
    fixes = [f for f in usable if f["action"] in STRUCTURAL]
    words = [{**fix_said(f), "why": WORDS_ONLY} for f in usable if f["action"] not in STRUCTURAL]
    if not fixes:
        return {"posting_id": posting_id, AUTO: True, "skipped": "no_usable_fix", "fixes_skipped": words}
    tectonic(), file_name()                          # before anything is compiled
    before, began_from = review.page_hash(pdf_path), revise_start(conn, posting)
    remove_work_dir(job_id)
    run = Run(conn, job_id, posting)
    run.research = kept_read(reply)                  # the version page's read: never asked twice (issue 558)
    run.degree = kept_read(reply, "degree")          # and its degree read (issue 627)
    try:
        jobs.stop_point(conn, job_id)
        got = code_fixes(run, posting, reply, earlier, fixes)
    except jobs.Cancelled:                           # you cancelled it: the version page stands (§2.1, Cancelling)
        remove_work_dir(job_id)
        raise
    revised = got["reply"]
    summary = {"posting_id": posting_id, "application_id": application["id"], AUTO: True, "earlier_score": earlier.score,
               "revised_score": None, "projected": got["projected"], "fixes": fixes, "fixes_kept": got["kept"],
               "fixes_skipped": got["skipped"] + words, "version_failures": got["base"], "earlier_review": earlier.stored,
               "revised_review": None}
    if not got["kept"] or got["projected"] is None or got["projected"] <= earlier.score:
        remove_work_dir(job_id)
        why = ("no fix kept the page passing every check the version page passed" if not got["kept"]
               else "the review can't project the revised page" if got["projected"] is None
               else f"the revised page projects {got['projected']}, not above the version page's {earlier.score}")
        return {**summary, "landed": "earlier", "why": why, "revised_reply": revised}
    failures, warnings, report, compiled = got["page"]
    names = view_names(run.corpus, reply)
    did = {"drop": "dropped {target}", "swap": "swapped in {with} for {target}", "move": "moved {target} to the top of its heading",
           "add": "added {with}"}
    applied = [{"what": did[x["action"]].format(**x), "why": f"the review's fix: {names.replace(x['serves']).strip() or 'it offered it'}"}
               for x in got["kept"]]
    entry = {"pass": 1, "code": True, AUTO: True, "failures": failures, "warnings": warnings, "applied": applied,
             "placed": placed(run.corpus, revised), "changes": [], "reply": json.loads(json.dumps(revised))}
    run.history.append(entry)
    plain.annotate(entry, view_names(run.corpus, revised))
    page = Page(1, compiled, llm.Reply(revised, application["tailor_model"], application["tailor_prompt_hash"], None),
                report, [], warnings, None)
    detail = {**summary, "pdf": relative(compiled.pdf), "columns": dict(review.NO_REVIEW), "structural": True,
              "changes": page_changes(run.corpus, without_deleted(run.corpus, reply)[0], revised, fixes),
              "tailor_model": application["tailor_model"], "tailor_prompt_hash": application["tailor_prompt_hash"],
              "resume_path": application["resume_path"], "page_hash": before, "began_from": list(began_from),
              "landing": landing_parts(run, page, application["id"]), "last_reply": revised, "passes": run.history}
    try:
        with db.transaction(conn):
            jobs.stop_point(conn, job_id)            # a cancel comes before the page or after it (§2.1, Cancelling)
            done = landed_revised(conn, job_id, posting_id, detail)
    except ValueError as said:                       # sent, changed or superseded since it started: the version page stands
        remove_work_dir(job_id)
        return {**summary, "landed": "earlier", "why": str(said), "revised_reply": revised, "layers": run.history}
    except jobs.Cancelled:
        remove_work_dir(job_id)
        raise
    retire_pages(posting_id, done["resume_path"])
    remove_work_dir(job_id)
    return {**done, **{k: summary[k] for k in (AUTO, "fixes_kept", "fixes_skipped", "version_failures")}}


# ---------------------------------------------------------------- Form questions: read the form, then draft when due (Robin, Nov 12)

ANSWER_PROMPT = "tailor_answer"                      # every written answer and the cover letter of one form, in one call (§2.6, §3)
ANSWER_PASSES = 2                                    # the draft and one rewrite told its failures; never a third (rule 8)
DRAFT_MODES = ("due", "read", "again", "one")        # payload.draft: a landed page's, Read the form's, Draft again's and a
                                                     # paste's, and Redraft's: one question, `key`, with his `note` (#142),
                                                     # or his added questions, `keys`, with none (issue 741)
DRAFTED = ("written", "cover_letter")                # the groups a draft is written for (§2.7)
SKIPPED_LINE = "Not drafted: you write this company's answers yourself."
MISSING_LINE = "Not drafted: config/profile.yaml has no {missing}, which drafting the answers needs."
UNREAD_LINE = "Not drafted: Jev couldn't be reached, so the form's questions weren't sorted. Draft again to try once more."
NO_PAGE_LINE = "Not drafted: the application's PDF is missing, and the drafts are written from the page."
EARLIER_PAGE = "Written for an earlier page."
CHECKS_FAILED = "drafts_failed"                      # the park's reason: drafts that failed after the rewrite (rule 8)


NAME_PROMPT = "name_reader"                           # layer 1's names: a model reads, code decides (#72, fix round 4)


class NameLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sentence: int                                    # the sentence's number, from 1
    token: str
    label: Literal["name", "word"]


class OtherName(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sentence: int
    text: str                                        # its exact text in that sentence


class NameReply(BaseModel):
    """name_reader's reply: each listed token labelled as its sentence uses it, and every other name the sentences hold
    (§2.6, §3)."""
    model_config = ConfigDict(extra="forbid")
    labels: list[NameLabel]
    names: list[OtherName]


def name_sentences(keys: list[tuple]) -> str:
    """name_reader's {sentences}: each sentence numbered from 1, as a JSON string (quoted data), its tokens under it."""
    return "\n\n".join(f"{i}. {json.dumps(sentence, ensure_ascii=False)}\n   tokens: {json.dumps(list(tokens), ensure_ascii=False)}"
                        for i, (sentence, tokens) in enumerate(keys, 1))


def name_reader_call(conn: sqlite3.Connection, job_id: int | None, keys: list[tuple]) -> dict:
    """One name_reader call, through llm.call (its llm_call row names the job, or none outside one): its reply's fields."""
    return llm.call(NAME_PROMPT, conn=conn, job_id=job_id, reply=NameReply, sentences=name_sentences(keys)).fields


NAME_CALL = name_reader_call                          # tests answer it with the stand-in reader (tests/conftest.py)
NAME_CACHE: dict[str, dict] = {}                      # draft hash -> its answers, for the worker's life: never read twice (#72)


def name_answers(reply: dict, keys: list[tuple]) -> tuple[dict, dict] | None:
    """A reply's names per key and the tokens it left unlabelled, or None when it is malformed: a name whose text its
    sentence doesn't hold, or a sentence number outside the draft (#72)."""
    names: dict = {k: [] for k in keys}
    labelled: dict = {k: set() for k in keys}
    for label in reply.get("labels") or []:
        if not 1 <= label["sentence"] <= len(keys):
            return None
        key = keys[label["sentence"] - 1]
        if label["token"] in key[1]:
            labelled[key].add(label["token"])
            if label["label"] == "name":
                names[key].append(label["token"])
    for other in reply.get("names") or []:
        if not 1 <= other["sentence"] <= len(keys) or not other["text"] or other["text"] not in keys[other["sentence"] - 1][0]:
            return None
        names[keys[other["sentence"] - 1]].append(other["text"])
    missing = {k: [t for t in k[1] if t not in labelled[k]] for k in keys}
    return names, {k: v for k, v in missing.items() if v}


def read_names(conn: sqlite3.Connection, job_id: int | None, todo: dict) -> dict:
    """The names in each (sentence, tokens) key of one draft, read in one call (§2.6, #72 fix round 4): a token left
    unlabelled is asked once more, and still unlabelled counts as a name; a malformed reply fails closed, every token a
    name. A draft read before, by its hash, is never read again in this process."""
    keys = list(todo)
    draft = llm.input_hash(json.dumps([[sentence, list(tokens)] for sentence, tokens in keys], ensure_ascii=False))
    if draft in NAME_CACHE:
        return dict(NAME_CACHE[draft])
    got = name_answers(NAME_CALL(conn, job_id, keys), keys)
    if got is None:
        answers = {k: list(k[1]) for k in keys}
    else:
        answers, missing = got
        if missing:                                  # asked once more, only for what it left out
            again = [(k[0], tuple(v)) for k, v in missing.items()]
            second = name_answers(NAME_CALL(conn, job_id, again), again)
            for (k, left), key in zip(missing.items(), again):
                if second is None:
                    answers[k] += left
                else:
                    answers[k] += second[0][key] + second[1].get(key, [])
    NAME_CACHE[draft] = answers
    return dict(answers)


def names_reader(conn: sqlite3.Connection, job_id: int | None) -> ledger.Reading:
    """A Reading whose reads go to name_reader for this job, or for none (#72)."""
    return ledger.Reading(lambda todo: read_names(conn, job_id, todo))


class AnswerSentence(BaseModel):
    source: str                                      # story:<id>, reason:<id>, closing:<id> or free (issue 347)
    projects: list[str] = []                         # a free sentence's ledger projects; empty for one from the bank


class FormAnswer(BaseModel):
    key: str
    text: str                                        # the answer as plain paragraphs, a blank line between them
    sentences: list[AnswerSentence]                  # every sentence of `text`, in order, as stories.split splits it


class AnswerReply(BaseModel):
    """tailor_answer's reply (§3, issue 347): each asked question's answer, by its key, as plain text first, then each
    of its sentences' source, and a free sentence's projects."""
    answers: list[FormAnswer]


def company_of(conn: sqlite3.Connection, posting: dict) -> str:
    row = conn.execute("SELECT name FROM company WHERE id = ?", (posting.get("company_id"),)).fetchone()
    return row["name"] if row else ""


def form_successor(conn: sqlite3.Connection, application_id: int | None, priority: int | None = None) -> list[dict]:
    """The tailor_answer a landed page enqueues, from state (§2.1): only while its application is unsent, its form not yet
    read and no form job for it pending, so a re-tailor or a re-run never reads or drafts it a second time by itself. A
    company on policy.by_hand_companies gets it as any company does (issue 549; Robin, Nov 23, 6:00 PM). Under
    policy.draft_on_land read, absent included, the job only reads the form (`draft: "read"`) and nothing is drafted or
    researched until he asks; under draft it drafts too, the company's research ahead of it (issue 1125, Robin, Dec 9)."""
    if application_id is None:
        return []
    app = db.get(conn, "application", application_id)
    if app["submitted_at"] is not None or app["form"] or db.pending_form_job(conn, application_id):
        return []
    drafting = llm.draft_on_land() == "draft"
    item = {"kind": "tailor_answer", "payload": {"posting_id": app["posting_id"], "application_id": application_id,
                                                 "draft": "due" if drafting else "read"}}
    item = {**item, "priority": priority} if priority is not None else item
    if drafting and answer_writer() in ("topics", WHOLE):   # the company's research first, when it isn't fresh (issues
        #                                                 711 and 1167)
        from jobagent import research
        posting = db.get(conn, "posting", app["posting_id"])
        item = research.ahead(conn, posting.get("company_id"), item, app["posting_id"])
    return [item]


def answer_limit(field: dict) -> dict:
    """The length a draft must keep: the question's stated limit, else 150 words, and for a cover letter 250 to 300 (§2.7)."""
    from jobagent.agents import apply
    if field.get("limit"):
        return {**field["limit"], "stated": True}
    if field["group"] == "cover_letter":
        return {"min": apply.COVER_WORDS[0], "max": apply.COVER_WORDS[1], "unit": "words", "stated": False}
    return {"max": apply.ANSWER_WORDS, "unit": "words", "stated": False}


def limit_caps(limit: dict) -> dict:
    """Every cap a limit holds at once, by unit (#142): `sentences` {max, min?}, `words` {max, min?, derived?} and
    `characters` {max, min?}. A sentence limit caps the words at apply.WORDS_PER_SENTENCE times its count, `derived`,
    only where the question states no word limit: a stated one is held as stated (fix round 1); a form's `maxlength`
    beside a stated limit caps the characters too, the tighter of the two."""
    from jobagent.agents import apply
    caps: dict = {}
    if limit.get("unit") and limit.get("max"):
        caps[limit["unit"]] = {"max": limit["max"], **({"min": limit["min"]} if limit.get("min") else {})}
    if limit.get("sentences"):
        caps["sentences"] = dict(limit["sentences"])
        if "words" not in caps:                       # a stated word limit stands as stated (fix round 1)
            caps["words"] = {"max": apply.WORDS_PER_SENTENCE * limit["sentences"]["max"], "derived": limit["sentences"]["max"]}
    if limit.get("maxlength"):
        chars = caps.get("characters")
        if chars is None or limit["maxlength"] < chars["max"]:
            caps["characters"] = {"max": limit["maxlength"],
                                  **({"min": chars["min"]} if chars and chars.get("min") and chars["min"] < limit["maxlength"] else {})}
    return {unit: caps[unit] for unit in ("sentences", "words", "characters") if unit in caps}


def sentence_span(cap: dict) -> str:
    """A sentence limit the way the question said it: "1 to 2 sentences", "1 sentence", "3 sentences" (#142)."""
    if cap.get("min"):
        return f"{cap['min']} to {cap['max']} sentences"
    return f"{cap['max']} sentence{'' if cap['max'] == 1 else 's'}"


def limit_words(limit: dict) -> str:
    """A limit as the console and the prompt read it, every cap it holds: "at most 500 characters", "250 to 300 words",
    "1 to 2 sentences, at most 50 words" (#142)."""
    parts = []
    for unit, cap in limit_caps(limit).items():
        if unit == "sentences":
            parts.append(sentence_span(cap))
        else:
            parts.append(f"{cap['min']} to {cap['max']}" if cap.get("min") else f"at most {cap['max']}")
            parts[-1] += f" {unit}"
    return ", ".join(parts) + ("" if limit.get("stated") else " (none stated)")


def limit_line(limit: dict) -> str:
    """A limit as the form section shows it (§6): a stated one as limit_words reads it, else "no limit stated, drafted to
    at most 150 words" (#51, fix round 3). The prompt keeps limit_words."""
    if limit.get("stated"):
        return limit_words(limit)
    return f"no limit stated, drafted to {limit_words({**limit, 'stated': True})}"


def answer_questions(fields: list[dict]) -> str:
    """The questions a call answers, each with its key, kind, label, description and limit (§2.6); the label and the
    description as JSON strings, quoted data the prompt says never to follow (#72, §2.7)."""
    out = []
    for f in fields:
        kind = "the cover letter" if f["group"] == "cover_letter" else "a written question"
        lines = [f"key: {f['name']}", f"kind: {kind}, {'required' if f['required'] else 'optional'}"]
        if f["group"] != "cover_letter":              # the form's words as quoted data, never instructions (#72, §2.7)
            lines.append(f"label: {json.dumps(f['label'], ensure_ascii=False)}")
        if f.get("description"):
            lines.append(f"description: {json.dumps(f['description'][:1500], ensure_ascii=False)}")
        lines.append(f"length: {limit_words(answer_limit(f))}")
        out.append("\n".join(lines))
    return "\n\n".join(out)


def stories_field(corpus: Corpus) -> str:
    """config/stories.yaml in full for the prompt (issue 347): every story, reason and closing by its source name
    (`story:<id>`, `reason:<id>`, `closing:<id>`), a story with its name and projects, a reason with its question, each
    with its text as written; then each pair of near-duplicate sentences, never both, and which to keep where the bank
    says (issue 357)."""
    bank = corpus.story_bank()
    out = ["### Stories"]
    out += [f"story:{e['id']} ({e['name']}; projects: {', '.join(e['projects'])})\n{e['text'].strip()}" for e in bank["stories"]]
    out.append("### Reasons")
    out += [f"reason:{e['id']} (for: {json.dumps(e['question'], ensure_ascii=False)})\n{e['text'].strip()}" for e in bank["reasons"]]
    out.append("### Closings")
    out += [f"closing:{e['id']}\n{e['text'].strip()}" for e in bank["closings"]]
    if bank["pairs"]:                                # near-duplicates, never both, and which to keep (issue 357)
        out.append("### Pairs")
        out += ["left out of the public code: the working candidate's own material"
                f"first: {p.first}\nsecond: {p.second}" for i, p in enumerate(bank["pairs"], 1)]
    return "\n\n".join(out)


def answer_page(application: dict) -> str | None:
    """The page as printed for this posting: the application's PDF text, as the review reads it (§2.6); None when gone."""
    from jobagent.agents import apply
    path = apply.pdf_path(application)
    return pdf.marked_text(str(path), layout=True).strip() if application["resume_path"] and path.is_file() else None


PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\n")             # a blank line: an answer's paragraphs (issue 347)


def paragraphs(text: str) -> list[str]:
    """An answer's paragraphs, split at its blank lines, each with its whitespace made one (issue 347)."""
    return [stories.flat(p) for p in PARAGRAPH_BREAK.split(text or "") if p.strip()]


def draft_text(answer: dict) -> str:
    """An answer's text as stored: its paragraphs, a blank line between them."""
    return "\n\n".join(paragraphs(answer.get("text") or ""))


def answer_parts(answer: dict) -> tuple[list[dict], list[str]]:
    """The answer's sentences, its text split by stories.split paragraph by paragraph, matched in order to its
    `sentences` list (issue 347): each {text, source, projects, paragraph}; and the failures of the match, a sentence
    the list doesn't cover, or a list longer than the text."""
    said = [(n, x) for n, para in enumerate(paragraphs(answer.get("text") or "")) for x in stories.split(para)]
    listed = answer.get("sentences") or []
    parts, fails = [], []
    for i, (n, x) in enumerate(said):
        if i < len(listed):
            e = listed[i]
            parts.append({"text": x, "source": str(e.get("source") or "").strip(), "projects": list(e.get("projects") or []),
                          "paragraph": n})
        else:
            fails.append(f"sentence {i + 1} ('{x}') has no entry in sentences")
    if len(listed) > len(said):
        fails.append(f"sentences lists {len(listed)} entries for the text's {len(said)} sentences")
    return parts, fails


def length_of(text: str) -> dict:
    return {"words": len(text.split()), "characters": len(text), "sentences": sentence_count(text)}


ANSWER_END = re.compile(r"[.!?]+[\"'”’)\]]*(?=\s|$)")   # an answer's sentence end (#142); SENTENCE_END is layer 3's
NOT_AN_END = re.compile(r"(?:^|[\s(])(?:e\.g|i\.e|etc|vs|approx|Mr|Mrs|Ms|Dr|Inc|Ltd|Jr|Sr|St|No|[A-Za-z](?:\.[A-Za-z])*)$")
COUNT_NAMES = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")


def sentence_count(text: str) -> int:
    """A draft's sentences, counted by their ends (#142): a full stop, a question mark or an exclamation mark before a
    space or the end, never one closing an abbreviation or an initial (e.g., U.S.); a semicolon joining two clauses
    counts as one sentence, and text after the last end counts as one more."""
    ends, last = 0, 0
    for m in ANSWER_END.finditer(text):
        if m[0].startswith(".") and NOT_AN_END.search(text[:m.start()]):
            continue
        ends, last = ends + 1, m.end()
    return ends + (1 if re.search(r"\w", text[last:]) else 0)


def over_limit(size: dict, limit: dict) -> list[str]:
    """Each cap a draft goes over, in plain words, so the rewrite is told why (#142): "3 sentences, over the question's 2",
    "61 words, over the 50 that two sentences allow", "612 characters, over the limit of 500"."""
    fails = []
    for unit, cap in limit_caps(limit).items():
        n = size[unit]
        if n <= cap["max"]:
            continue
        if unit == "sentences":
            fails.append(f"{n} sentences, over the question's {cap['max']}")
        elif cap.get("derived"):
            count = cap["derived"]
            fails.append(f"{n} words, over the {cap['max']} that {COUNT_NAMES[count - 1]} "
                         f"{'sentence allows' if count == 1 else 'sentences allow'}")
        else:
            fails.append(f"{n} {unit}, over the limit of {cap['max']}")
    return fails


def unknown_names(text: str, known: str, reader: ledger.Reading | None = None) -> list[str]:
    """Each name in a sentence citing no project that the posting, the ledger and the page don't hold, singular and
    plural alike, a hyphenated name by its capitalized parts, as the name reader reads it (§2.6, the form questions;
    #72 fix round 4: sentence position never matters)."""
    return list(dict.fromkeys(ledger._unknown_names(text, f"{known} {SELF.lower()}", reader, capital_parts=True)))


ECHO_WORDS = 8                                       # a run this long copied from the posting fails a draft (Robin, Nov 12, part 6)
WORD = re.compile(r"[a-z0-9]+(?:['’][a-z]+)?")
SELF = "I me my myself"                              # the first person, never a name in his own answer


def echoed(text: str, posting: str) -> str | None:
    """The first run of ECHO_WORDS words or more that the draft copies from the posting's text, else None (part 6)."""
    seen = set(zip(*(WORD.findall(posting.lower())[i:] for i in range(ECHO_WORDS))))
    words = WORD.findall(text.lower())
    for i in range(len(words) - ECHO_WORDS + 1):
        if tuple(words[i:i + ECHO_WORDS]) in seen:
            return " ".join(words[i:i + ECHO_WORDS])
    return None


def check_answer(field: dict, answer: dict | None, *, corpus: Corpus, posting_text: str, known: str, masked: tuple,
                 full: str | None = None, read=None) -> list[str]:
    """answer_failures, its names read in one name_reader call for this answer or letter (`read`, read_names for the
    job; #72, fix round 4)."""
    check = {"corpus": corpus, "posting_text": posting_text, "known": known, "masked": masked, "full": full}
    return ledger.batched(ledger.Reading(read), lambda reader: answer_failures(field, answer, reader=reader, **check))


FREE = "free"                                        # a sentence of the model's own (issue 347)
SOURCE_KINDS = ("story", "reason", "closing")         # a sentence taken whole from config/stories.yaml
FREE_MAX = {"written": 2, "cover_letter": 4}           # the model's own sentences, at most, per answer and per letter (A2)
PROMPT_WORDS = voice.RULES["the prompt's own words"][2]   # "the page", "the posting": the prompt's words for its inputs (A6)


def bank_failures(field: dict, parts: list[dict], bank: dict) -> list[str]:
    """The checks on the sentences an answer takes from the story bank (issue 347): each is its source's sentence
    exactly, whitespace aside, and one story's sentences stay in its order; at most one reason; closing sentences only in
    the cover letter, from one closing; never both sentences of a listed pair. They need no ledger check: approved text."""
    letter = field["group"] == "cover_letter"
    fails, last, used = [], {}, {"reason": [], "closing": []}
    for p in parts:
        if p["source"] == FREE:
            continue
        kind = p["source"].partition(":")[0]
        pool = bank["sentences"].get(p["source"]) if kind in SOURCE_KINDS else None
        if pool is None:
            fails.append(f"'{p['text']}' names the source '{p['source']}', which is neither free nor a story, reason or "
                         "closing in the bank")
            continue
        at = [i for i, x in enumerate(pool) if x == stories.flat(p["text"])]
        if not at:
            fails.append(f"'{p['text']}' is not word for word a sentence of {p['source']}: use its sentences whole, unchanged")
            continue
        later = [i for i in at if i > last.get(p["source"], -1)]
        if not later:
            fails.append(f"'{p['text']}' breaks the order of {p['source']}: its sentences keep the order they have there, "
                         "each used once")
            continue
        last[p["source"]] = later[0]
        if kind in used and p["source"] not in used[kind]:
            used[kind].append(p["source"])
    if len(used["reason"]) > 1:
        fails.append(f"uses {len(used['reason'])} reasons ({', '.join(used['reason'])}): at most one reason in an answer")
    if used["closing"] and not letter:
        fails.append(f"uses {used['closing'][0]} in a short answer: closing sentences come only in the cover letter")
    elif len(used["closing"]) > 1:
        fails.append(f"uses {len(used['closing'])} closings ({', '.join(used['closing'])}): the close takes its sentences "
                     "from one closing")
    said = {stories.flat(p["text"]) for p in parts}
    fails += [f"uses both '{a}' and '{b}', which say nearly the same thing: keep one" for a, b, _ in bank["pairs"]
              if a in said and b in said]
    return fails


def free_failures(field: dict, free: list[dict], masked: tuple) -> list[str]:
    """The limits on the model's own sentences (issue 347): at most two in an answer and four in the letter; at most
    one with a number in a paragraph (A6); none in the prompt's own words for its inputs (verify/voice.py's list)."""
    letter = field["group"] == "cover_letter"
    fails = []
    cap = FREE_MAX["cover_letter" if letter else "written"]
    if len(free) > cap:
        fails.append(f"{len(free)} sentences of your own, over the {cap} {'the cover letter' if letter else 'an answer'} "
                     "allows: use his sentences whole")
    numbered: dict[int, list[str]] = {}
    for p in free:
        bare = p["text"]
        for name in masked:                          # the company's and the title's own words are no number of his
            if name:
                bare = re.sub(re.escape(name), " ", bare, flags=re.I)
        if ledger.NUM.search(bare):
            numbered.setdefault(p["paragraph"], []).append(p["text"])
        if m := PROMPT_WORDS.search(p["text"]):
            fails.append(f"says '{m[0]}' ('{p['text']}'): name the resume, the job description or the work itself")
    for said in numbered.values():
        if len(said) > 1:
            fails.append(f"{len(said)} sentences of your own with a number in one paragraph ('{said[1]}'): at most one")
    return fails


def answer_failures(field: dict, answer: dict | None, *, corpus: Corpus, posting_text: str, known: str, masked: tuple,
                    full: str | None = None, reader: ledger.Reading | None = None) -> list[str]:
    """Every check on one draft, deterministic and free (§2.6, the form questions): first, its text split and matched to
    its sentences' sources, a sentence the list doesn't cover failing (issue 347); the bank's sentences each word for
    word its source's, in its order, at most one reason, closings only in the letter, never both of a pair (bank_failures);
    the model's own, free, sentences at most two per answer and four per letter, one with a number per paragraph, none in
    the prompt's words for its inputs (free_failures). Then today's checks, on the free sentences, since a sentence of
    the bank is approved text: the tells (rule 4, an em dash fails) and the stock phrases (part 6), a standard
    compound keeping its hyphen (Robin, Nov 21, issue 341); each sentence citing projects held to their facts, `tech`
    and `never_say`, and its names to those projects', the company's and the title's (rule 5); a sentence citing none
    naming no number, no technology the posting doesn't name, and no name the posting, the ledger or the page doesn't
    hold; a run of eight words copied from the posting. Last the length, of the whole text, a cover letter under its
    minimum failing too. Its failures in plain words, empty when it passes. `full` the cover letter as stored and
    copied, which a stated limit counts (fix round 2), while the 250 to 350 word default counts the paragraphs."""
    if answer is None or not (answer.get("text") or "").strip():
        return ["No draft was written for it."]
    text = draft_text(answer)
    parts, fails = answer_parts(answer)
    bank = corpus.story_bank()
    fails += bank_failures(field, parts, bank)
    free = [p for p in parts if p["source"] == FREE]
    fails += free_failures(field, free, masked)
    taken = {p["text"] for p in parts if p["text"] in bank["sentences"].get(p["source"], ())}   # approved text, whole
    own = " ".join(x for para in paragraphs(text) for x in stories.split(para) if x not in taken)   # every other sentence
    if own:
        fails += [f"{h['rule']} ('{h['token']}')" for h in
                  ai_tells.check_ai_tells([{"where": field["name"], "text": own, "kind": "answer"}], kind="answer")["hard"]]
        fails += [f"stock phrase '{ph}'" for ph in ai_tells.stock_phrases(own, ai_tells.load_exempt())]
    pages = {p["id"]: p for p in corpus.page_projects()}
    every_tech = sorted({*ledger.all_tech(corpus.ledger["projects"]), *corpus.inventory}, key=len, reverse=True)
    uncited = []
    for p in free:
        sentence = p["text"]
        if unknown := [pid for pid in p["projects"] if pid not in pages]:
            fails.append(f"cites {', '.join(unknown)}, no project of the ledger's page projects")
        backers = [pages[pid] for pid in p["projects"] if pid in pages]
        if backers:                                  # rule 5: its own projects' names, the company's and the title's
            fails += [f.split(": ", 1)[-1] for f in ledger.check_generated(
                field["name"], sentence, backers, ledger=corpus.ledger, inventory=corpus.inventory, waivable=corpus.waivable,
                known_extra=" ".join([*masked, SELF]), reader=reader)]
        elif not unknown:
            uncited.append(sentence)
            bare = sentence
            for name in masked:                      # the company's and the title's own words are no number of his
                if name:
                    bare = re.sub(re.escape(name), " ", bare, flags=re.I)
            if numbers := ledger.NUM.findall(bare) + [m[0] for m in ledger.NUMBER_WORD.finditer(bare)]:
                fails.append(f"names the number {numbers[0]} in a sentence that cites no project")
            for term in every_tech:
                if ledger.tech_pattern(term).search(bare) and not ledger.tech_pattern(term).search(posting_text):
                    fails.append(f"names {term}, which the posting doesn't, in a sentence that cites no project")
                    bare = ledger.tech_pattern(term).sub(" ", bare)
    fails += [f"names {n}, which neither the posting, the ledger nor the page holds"
              for n in unknown_names(" ".join(uncited), known, reader)]
    if own and (copied := echoed(own, posting_text)):
        fails.append(f"copies {ECHO_WORDS} words in a row from the posting ('{copied}')")
    limit = answer_limit(field)
    size = {**length_of(full if full and limit["stated"] else text), "sentences": sentence_count(text)}   # never the greeting's
    fails += over_limit(size, limit)
    if field["group"] == "cover_letter":
        for unit, cap in limit_caps(limit).items():
            if unit != "sentences" and cap.get("min") and size[unit] < cap["min"]:
                fails.append(f"{size[unit]} {unit}, under the cover letter's {cap['min']}")
    return list(dict.fromkeys(fails))


def kept_lines(drafts: dict) -> list[str]:
    """Each passing draft as the prompt lists it, an answer already kept (§2.6)."""
    return [f"key: {k}: {d.get('body') or d.get('text')}" for k, d in drafts.items() if d.get("passed") and (d.get("body") or d.get("text"))]


def answer_revision(drafts: dict, failed: list[dict], others: dict | None = None) -> str:
    """What the rewrite is told: each failed draft as written and its failures, and the answers already kept, so the
    rewrite doesn't repeat them (§2.6); for a redraft, `others`, the form's other drafts that passed, kept too (#142)."""
    lines = []
    for f in failed:
        d = drafts.get(f["name"]) or {}
        lines.append(f"key: {f['name']}\nyour draft: {d.get('body') or '(none)'}\nwhy it failed: {'; '.join(d.get('failures') or [])}")
    kept = kept_lines(others or {}) + kept_lines(drafts)
    return ("These drafts failed the checks. Rewrite only them, keeping every rule:\n\n" + "\n\n".join(lines)
            + ("\n\nAnswers already kept, which the rewrite must not repeat:\n" + "\n".join(kept) if kept else ""))


def redraft_revision(others: dict) -> str:
    """A redraft's first pass (#142): it asks one question, and lists the form's other drafts that passed, which it must
    not repeat."""
    kept = kept_lines(others)
    return ("This redrafts one answer, the only question below." + (
        " Answers already kept, which this answer must not repeat:\n" + "\n".join(kept) if kept else ""))


NOTE_CHARS = 500                                     # his note on a redraft, at most (#142)


def note_field(note: str | None) -> str:
    """The prompt's {note}: his own instruction for a redraft's one answer, quoted, else "none" (#142)."""
    return json.dumps(note.strip(), ensure_ascii=False) if note and note.strip() else "none"


def answer_fields(corpus: Corpus, posting: dict, company: str, page: str, asked: list[dict], revision: str,
                  note: str | None = None) -> dict:
    """tailor_answer.md's fields, and nothing else (Robin, Nov 12): the ledger's page projects and facts, the story bank
    in full (issue 347), the page as printed, the posting, its company and title, the questions, and his note on a
    redraft (#142); never candidate.md, never a profile value."""
    return {"ledger": ledger_field(corpus), "stories": stories_field(corpus), "page": page, "company": company or "the company",
            "title": posting.get("title") or "", "posting": posting.get("jd_text") or "", "questions": answer_questions(asked),
            "revision": revision, "note": note_field(note)}


GREETING = "Dear Hiring Manager,"                    # a cover letter's first line, added in Python (Robin, Nov 12, part 6)
SIGN_OFF = "Best,"                                   # above his name, from identity.first_name and identity.last_name


def signed_name() -> tuple[str | None, list[str]]:
    """His name for a cover letter's last line, from the profile, never a default (rule 6): (name, the keys missing)."""
    from jobagent.agents import apply
    prof = apply.profile()
    got = {k: apply.value_of(prof, k) for k in apply.NAME_KEYS}
    missing = [k for k, v in got.items() if v is None or not str(v).strip()]
    return (None if missing else " ".join(str(got[k]).strip() for k in apply.NAME_KEYS)), missing


def letter(body: str, name: str) -> str:
    """The cover letter as stored and copied: the greeting, the model's paragraphs, the sign-off and his name."""
    return f"{GREETING}\n\n{body}\n\n{SIGN_OFF}\n{name}"


def draft_sources(answer: dict | None) -> list[dict]:
    """What the stored draft keeps of each sentence (issue 347): {text, source}, and a free sentence's projects."""
    parts = answer_parts(answer)[0] if answer else []
    return [{"text": p["text"], "source": p["source"], **({"projects": p["projects"]} if p["source"] == FREE else {})}
            for p in parts]


def draft_projects(answer: dict | None, corpus: Corpus) -> list[str]:
    """The ledger projects a draft draws on: its free sentences' and its stories' (issue 347)."""
    bank = corpus.story_bank()
    return sorted({pid for p in (answer_parts(answer)[0] if answer else [])
                   for pid in (p["projects"] if p["source"] == FREE else bank["projects"].get(p["source"], []))})


def voice_of(text: str, field: dict) -> dict:
    """The draft's voice check (§4, issue 347): its score and hits, recorded with it; it fails nothing yet."""
    got = voice.check(text, "cover_letter" if field["group"] == "cover_letter" else "answer")
    return {"score": round(got["score"], 2), "words": got["words"], "hits": got["hits"]}


def drafts_for(reply: dict, asked: list[dict], n: int, name: str | None = None, **check) -> dict:
    """Each asked field's draft from one reply, checked: its text, words, characters, projects, each sentence's source,
    its voice score, pass and failures (§1).
    A cover letter's text holds the greeting and the signed name around the model's paragraphs, `body`, which a rewrite
    is shown. A stated limit counts the signed letter, `text`, in the check and in the stored words and characters; the
    250 to 350 word default counts the paragraphs, `body` (fix round 2)."""
    by_key = {a["key"]: a for a in reply["answers"]}
    out = {}
    for f in asked:
        answer = by_key.get(f["name"])
        body = draft_text(answer) if answer else ""
        text = letter(body, name) if f["group"] == "cover_letter" and body and name else body
        failures = check_answer(f, answer, full=text, **check)
        counted = text if answer_limit(f)["stated"] else body   # a stated limit counts the letter as copied (fix round 2)
        out[f["name"]] = {"label": f["label"], "group": f["group"], "text": text, "body": body, **length_of(counted),
                          "sentences": sentence_count(body),
                          "projects": draft_projects(answer, check["corpus"]), "sources": draft_sources(answer),
                          "voice": voice_of(body, f), "passed": not failures, "failures": failures, "pass": n}
    return out


# ---------------------------------------------------------------- the second reader and the edit pass (issue 351)

VOICE_PROMPT = "jev_voice"                           # the second reader, a decide: prompt sent to Jev (§3, Decisions)
EDIT_PASSES = 2                                      # rule 8: voice edit, 2 passes; never a third
PERSON, AI = "this person", "an AI assistant"        # jev_voice.md's two choices, in its order
SECTION_QUESTION = "section"                         # the whole-section question: recorded, never sends a section alone
EXAMPLES = 3                                         # his paragraphs the reader sees beside the section
SENTENCE_RULES = {"third person about himself": "third person", "the prompt's own words": "a leaked prompt word"}
OPENING_RULE = "colon in the opening sentence"       # the voice rule that sends a free opening sentence
ROLE_VERBS = re.compile(r"\b(?:led|leads|leading|owned|owns|owning|architected|architects|architecting)\b", re.I)   # rule 5
SKIPPED_READ = "Not read a second time: config/profile.yaml has no {missing}, which the second reader and the edit pass need."
READ_FAILED = "Not read a second time: the second reading failed ({error}); the draft stands as written."   # issue 358


class EditedSentence(BaseModel):
    n: int                                           # the sentence's number in the section, from 1
    after: str                                       # the rewrite, or empty to delete it


class VoiceEditReply(BaseModel):
    """voice_edit's reply (§3, issue 351): each flagged sentence it changes, by its number, `after` empty to delete it;
    `drop`, the one sentence of his it drops where a rewritten join no longer needs it, else None."""
    sentences: list[EditedSentence]
    drop: int | None = None


def stored_answer(key: str, draft: dict) -> dict:
    """A stored draft as the reply's answer it came from: its paragraphs, `body`, and each sentence's source."""
    return {"key": key, "text": draft.get("body") or draft.get("text") or "",
            "sentences": [{"source": s["source"], "projects": s.get("projects") or []} for s in draft.get("sources") or []]}


def parts_body(parts: list[dict]) -> str:
    """The section's text from its sentences: each paragraph's sentences joined by a space, a blank line between."""
    paras: dict[int, list[str]] = {}
    for p in parts:
        paras.setdefault(p["paragraph"], []).append(p["text"])
    return "\n\n".join(" ".join(said) for _, said in sorted(paras.items()))


def parts_answer(key: str, parts: list[dict]) -> dict:
    return {"key": key, "text": parts_body(parts),
            "sentences": [{"source": p["source"], "projects": p["projects"] if p["source"] == FREE else []} for p in parts]}


def voice_examples(corpus: Corpus, parts: list[dict]) -> list[str]:
    """Three of his paragraphs for the reader's state: the first paragraph of each story, the stories this section
    doesn't use first, in the file's order (issue 351)."""
    used = {p["source"] for p in parts}
    told = corpus.story_bank()["stories"]
    ordered = [e for e in told if f"story:{e['id']}" not in used] + [e for e in told if f"story:{e['id']}" in used]
    return [paragraphs(e["text"])[0] for e in ordered if paragraphs(e["text"])][:EXAMPLES]


def section_kind(field: dict) -> str:
    return "the cover letter" if field["group"] == "cover_letter" else f'an answer to the question "{field["label"]}"'


def voice_state(field: dict, body: str, examples: list[str]) -> str:
    """The second reader's state: his paragraphs, labelled as his own writing, then the section (issue 351)."""
    return ("== The applicant's own writing: three paragraphs he wrote himself ==\n\n" + "\n\n".join(examples)
            + f"\n\n== The section: {section_kind(field)}, from his application ==\n\n" + body)


def voice_questions(parts: list[dict]) -> dict[str, dict]:
    """One question per free sentence, `s<n>` by its place in the section from 1, and one about the whole section."""
    asked = {f"s{i}": {"question": f'Who wrote this sentence of the section: "{p["text"]}"?'}
             for i, p in enumerate(parts, 1) if p["source"] == FREE}
    return {**asked, SECTION_QUESTION: {"question": "Who wrote the section as a whole?"}}


def voice_reader_call(conn: sqlite3.Connection, job_id: int | None, state: str, questions: dict) -> dict:
    """One decision call to Jev's pinned version (§3, Decisions): {answers, model, prompt_hash, llm_call_id}."""
    got = llm.decide(VOICE_PROMPT, conn=conn, job_id=job_id, model=llm.JEV_MODEL, state=state, questions=questions,
                     wording=WORDINGS["stories"])
    return {"answers": got.answers, "model": got.model, "prompt_hash": got.prompt_hash, "llm_call_id": got.llm_call_id}


def ai_share(answer: dict) -> float:
    """Jev's probability of "an AI assistant" for one question: from its probabilities, else from its confidence."""
    probs = answer.get("probabilities") or {}
    if AI in probs:
        return probs[AI]
    if PERSON in probs:
        return 1 - probs[PERSON]
    return answer["confidence"] if answer["choice"] == AI else 1 - answer["confidence"]


def read_section(conn: sqlite3.Connection, job_id: int, corpus: Corpus, field: dict, parts: list[dict]) -> dict | None:
    """The second reader on one version of a section (issue 351): one call, each free sentence's and the whole
    section's answer with its probability of "an AI assistant"; None with no free sentence, which asks nothing."""
    if not any(p["source"] == FREE for p in parts):
        return None
    got = voice_reader_call(conn, job_id, voice_state(field, parts_body(parts), voice_examples(corpus, parts)),
                            voice_questions(parts))
    said = lambda a: {"choice": a["choice"], "ai": round(ai_share(a), 4)}
    return {"model": got["model"], "prompt_hash": got["prompt_hash"], "llm_call_id": got["llm_call_id"],
            "sentences": [{"n": i, "text": p["text"], **said(got["answers"][f"s{i}"])}
                          for i, p in enumerate(parts, 1) if p["source"] == FREE],
            "section": said(got["answers"][SECTION_QUESTION])}


def same_sentence(a: str) -> str:
    return stories.flat(a.replace("’", "'"))


def voice_flags(parts: list[dict], checked: dict, reading: dict | None, *, threshold: float, reader_threshold: float) -> list[dict]:
    """The free sentences that send a section to the edit pass, each {n, text, reasons} (issue 351): one holding third
    person or a leaked prompt word, the opening one with a colon, and one Jev reads as an AI assistant's at
    `reader_threshold` or above. A section whose voice score is above `threshold` also sends each free sentence a
    voice rule hit, or with none, every free sentence. Jev's whole-section answer never sends one."""
    rules: dict[str, list[str]] = {}
    for h in checked["hits"]:
        if h["sentence"] is not None:
            rules.setdefault(same_sentence(h["sentence"]), []).append(h["rule"])
    ai = {s["n"]: s["ai"] for s in (reading or {}).get("sentences") or []}
    over = checked["score"] > threshold
    flags = []
    for n, p in enumerate(parts, 1):
        if p["source"] != FREE:
            continue
        hit = rules.get(same_sentence(p["text"]), [])
        reasons = [SENTENCE_RULES[r] for r in hit if r in SENTENCE_RULES]
        if n == 1 and OPENING_RULE in hit:
            reasons.append("a colon in the opening sentence")
        if n in ai and ai[n] >= reader_threshold:
            reasons.append(f"the second reader reads it as an AI assistant's ({ai[n]:.2f})")
        if over:
            reasons += [f"the voice check: {r}" for r in dict.fromkeys(hit) if r not in SENTENCE_RULES and r != OPENING_RULE]
        if reasons:
            flags.append({"n": n, "text": p["text"], "reasons": list(dict.fromkeys(reasons))})
    if over and not flags:
        why = f"the section's voice score, {checked['score']:.1f}, is above {threshold}"
        flags = [{"n": n, "text": p["text"], "reasons": [why]} for n, p in enumerate(parts, 1) if p["source"] == FREE]
    return flags


def section_lines(parts: list[dict]) -> str:
    """voice_edit's {section}: each paragraph's sentences numbered across the section, marked his or written."""
    out, last = [], None
    for n, p in enumerate(parts, 1):
        if p["paragraph"] != last:
            out.append(f"{'' if last is None else chr(10)}Paragraph {p['paragraph'] + 1}:")
            last = p["paragraph"]
        out.append(f"{n}. ({'written' if p['source'] == FREE else 'his'}) {p['text']}")
    return "\n".join(out)


def edit_fields(corpus: Corpus, field: dict, parts: list[dict], flags: list[dict]) -> dict:
    """voice_edit.md's fields (issue 351): the section numbered, its flagged sentences with their reasons, his stories as
    the examples of his writing, and the ledger slice the writer had for the projects this section draws on."""
    bank = corpus.story_bank()
    used = {pid for p in parts for pid in (p["projects"] if p["source"] == FREE else bank["projects"].get(p["source"], []))}
    return {"kind": section_kind(field), "section": section_lines(parts),
            "flagged": "\n".join(f"{f['n']}. {f['text']}\n   why: {'; '.join(f['reasons'])}" for f in flags),
            "stories": "\n\n".join(e["text"].strip() for e in bank["stories"]), "ledger": ledger_field(corpus, only=used)}


def voice_edit_call(conn: sqlite3.Connection, job_id: int, fields: dict) -> llm.Reply:
    return llm.call("voice_edit", conn=conn, job_id=job_id, reply=VoiceEditReply, wording=WORDINGS["stories"],
                    kind=fields["kind"],
                    section=fields["section"], flagged=fields["flagged"], stories=fields["stories"], ledger=fields["ledger"])


def every_tech(corpus: Corpus) -> list[str]:
    return sorted({*ledger.all_tech(corpus.ledger["projects"]), *corpus.inventory}, key=len, reverse=True)


def added_facts(after: str, before: str, corpus: Corpus) -> list[str]:
    """The fact lock (issue 351, CLAUDE.md rule 5): what `after` adds that the section it started from, `before`,
    doesn't hold: a number, a technology, a name (a capitalized or symbol-bearing word anywhere but a sentence's plain
    first word, which counts only when it is a name the ledger knows), or a role verb from rule 5's list."""
    added, bare = [], after
    numbers = lambda t: [*ledger.NUM.findall(t), *(m[0].lower() for m in ledger.NUMBER_WORD.finditer(t))]
    held = set(numbers(before))
    added += [f"the number {x}" for x in dict.fromkeys(numbers(after)) if x not in held]
    for term in every_tech(corpus):
        pattern = ledger.tech_pattern(term)
        if pattern.search(bare):
            if not pattern.search(before):
                added.append(term)
            bare = pattern.sub(" ", bare)
    known = ledger.known_names(corpus.page_projects(), corpus.ledger)
    first = (ledger.NAME.search(after) or [""])[0]
    for token in ledger.name_tokens(bare):
        plain_first = token == first and token[:1].isupper() and token[1:].islower() and token.isalpha()
        if token == "I" or (plain_first and not ledger.contains(token.lower(), known)):
            continue
        if not ledger.contains(token, before):
            added.append(token)
    added += [w for w in dict.fromkeys(m[0].lower() for m in ROLE_VERBS.finditer(after))
              if not re.search(rf"\b{w}\b", before, re.I)]
    return added


def edit_judge_block(corpus: Corpus, parts: list[dict], rewrites: dict[int, str]) -> str:
    """rewrite_judge.md's field for the edit pass: each rewritten sentence's Before, After, the Role line of its projects
    and their page facts, under its number."""
    out = []
    for n, after in rewrites.items():
        projects = [corpus.projects[pid] for pid in parts[n - 1]["projects"] if pid in corpus.projects]
        facts = [f"- {f['id']}: {f.get('text', '')}" for pr in projects for f in pr.get("facts", []) if ledger.page_fact(f, pr)]
        out.append("\n".join([f"## s{n}", f"Before: {parts[n - 1]['text']}", f"After: {after}",
                              *(f"Role: {pr.get('role', '')}" for pr in projects), "Facts:", *facts]))
    return "\n\n".join(out)


def changed(parts: list[dict], after: dict[int, str], drop: int | None = None) -> list[dict]:
    """The section with each numbered sentence in `after` replaced, an empty one deleted, and `drop` left out."""
    out = []
    for n, p in enumerate(parts, 1):
        if n == drop or (n in after and not after[n]):
            continue
        out.append({**p, "text": after[n]} if n in after else p)
    return out


def edited_section(corpus: Corpus, field: dict, parts: list[dict], flags: list[dict], reply: dict, *, n: int,
                   readers: "Readers", check: dict, name: str | None) -> tuple[list[dict], list[dict]]:
    """One edit pass's reply applied, then held in Python, in the issue's order (issue 351): the fact lock, the draft's
    checks with the projects of the sentence each rewrite replaces, and the before-and-after judge; a rewrite failing
    any keeps its Before. A dropped sentence of his stays unless it sits beside a rewritten or deleted one. The edited
    section must pass every check of the draft as a whole, else the pass keeps the section it started from. Returns
    (the section's sentences, each fallback {pass, sentence, check, why})."""
    flagged = {f["n"] for f in flags}
    before = parts_body(parts)
    fell = lambda k, check_, why: {"pass": n, "sentence": k, "check": check_, "why": why}
    fallbacks, after = [], {}
    for e in reply["sentences"]:
        text = stories.flat(e["after"])
        if e["n"] not in flagged:
            fallbacks.append(fell(e["n"], "not_flagged", "the edit may change only a flagged sentence"))
        elif text != parts[e["n"] - 1]["text"]:
            after[e["n"]] = text
    for k, text in list(after.items()):
        if text and len(stories.split(text)) != 1:
            fallbacks.append(fell(k, "one_sentence", "a rewrite is one sentence"))
        elif text and (added := added_facts(text, before, corpus)):
            fallbacks.append(fell(k, "fact_lock", f"adds {', '.join(added)}"))
        else:
            continue
        del after[k]
    whole = lambda cand: letter(parts_body(cand), name) if field["group"] == "cover_letter" and name else parts_body(cand)
    failing = lambda cand: check_answer(field, parts_answer(field["name"], cand), full=whole(cand), **check)
    for k in list(after):
        if fails := failing(changed(parts, {k: after[k]})):
            fallbacks.append(fell(k, "checks", "; ".join(fails)))
            del after[k]
    rewrites = {k: t for k, t in after.items() if t}
    if rewrites:
        verdict: dict[str, list] = {}
        for v in readers.rewrite_judge(edit_judge_block(corpus, parts, rewrites))["rewrites"]:
            verdict.setdefault(v["id"], []).extend(v["unsupported"])
        for k in rewrites:
            if f"s{k}" not in verdict:
                fallbacks.append(fell(k, "rewrite_judge", "the judge gave no verdict on it"))
            elif verdict[f"s{k}"]:
                fallbacks.append(fell(k, "rewrite_judge", "; ".join(c["claim"] for c in verdict[f"s{k}"])))
            else:
                continue
            del after[k]
    drop = reply.get("drop")
    if drop is not None:
        his = 1 <= drop <= len(parts) and parts[drop - 1]["source"] != FREE
        if not (his and ({drop - 1, drop + 1} & set(after))):
            fallbacks.append(fell(drop, "drop", "a sentence of his is dropped only beside a rewritten or deleted one"))
            drop = None
    if not after:
        return parts, fallbacks
    if drop is not None and (fails := failing(changed(parts, after, drop))):
        fallbacks.append(fell(drop, "drop", "; ".join(fails)))
        drop = None
    if fails := failing(changed(parts, after, drop)):
        fallbacks.append(fell(None, "checks", "; ".join(fails)))
        return parts, fallbacks
    return changed(parts, after, drop), fallbacks


def second_read(conn: sqlite3.Connection, job_id: int, corpus: Corpus, field: dict, draft: dict, *, check: dict,
                name: str | None, pol: dict) -> dict:
    """The second reader and the edit pass on one passing draft (issue 351; §2.6, The form questions): read by Jev and
    the voice check; a flagged section edited, held in Python and read again, at most EDIT_PASSES passes (rule 8). At
    the cap the version with the lowest voice score is kept, the earliest on a tie; every version passed every check of
    the draft. Returns the draft with the kept version's text, its `reader`, its `edit` (None when no pass ran) and
    `flagged`, each free sentence of the kept version still flagged {text, reasons}. Nothing parks."""
    threshold, reader_threshold = llm.voice_threshold(pol), llm.voice_reader_threshold(pol)
    readers = Readers(conn, job_id)

    def version(parts: list[dict], n: int, like: dict | None = None) -> dict:
        body = parts_body(parts)
        if like is not None and body == like["body"]:     # nothing changed: the same readings, nothing asked again
            return {**like, "pass": n}
        checked = voice.check(body, "cover_letter" if field["group"] == "cover_letter" else "answer")
        reading = read_section(conn, job_id, corpus, field, parts)
        return {"pass": n, "parts": parts, "body": body, "voice": voice_of(body, field), "reading": reading,
                "flags": voice_flags(parts, checked, reading, threshold=threshold, reader_threshold=reader_threshold)}

    parts, _ = answer_parts(stored_answer(field["name"], draft))
    versions = [version(parts, 0)]
    calls, fallbacks, model, phash = [], [], None, None
    while versions[-1]["flags"] and len(versions) <= EDIT_PASSES:
        current, n = versions[-1], len(versions)
        got = voice_edit_call(conn, job_id, edit_fields(corpus, field, current["parts"], current["flags"]))
        calls.append(got.llm_call_id)
        model, phash = got.model, got.prompt_hash
        edited, fell = edited_section(corpus, field, current["parts"], current["flags"], got.fields, n=n, readers=readers,
                                      check=check, name=name)
        fallbacks += fell
        versions.append(version(edited, n, like=current))
    capped = bool(versions[-1]["flags"]) and len(versions) > EDIT_PASSES
    kept = min(versions, key=lambda v: (v["voice"]["score"], v["pass"])) if capped else versions[-1]
    out = dict(draft)
    if kept["body"] != versions[0]["body"]:
        answer = parts_answer(field["name"], kept["parts"])
        body = kept["body"]
        text = letter(body, name) if field["group"] == "cover_letter" and name else body
        out.update({"text": text, "body": body, **length_of(text if answer_limit(field)["stated"] else body),
                    "sentences": sentence_count(body), "projects": draft_projects(answer, corpus),
                    "sources": draft_sources(answer), "voice": kept["voice"]})
    shown = lambda v: [{"text": f["text"], "reasons": f["reasons"]} for f in v["flags"]]
    out["reader"] = kept["reading"]
    out["edit"] = None if not calls else {
        "passes": len(calls), "model": model, "prompt_hash": phash, "llm_call_ids": calls, "kept": kept["pass"],
        "capped": capped, "versions": [{"pass": v["pass"], "body": v["body"], "score": v["voice"]["score"],
                                        "reading": v["reading"], "flagged": shown(v)} for v in versions],
        "fallbacks": fallbacks}
    out["flagged"] = shown(kept)
    return out


def unread(drafts: dict, asked: list[dict]) -> list[dict]:
    """The asked fields whose draft passed and has had no second reading yet (issue 351)."""
    return [f for f in asked if (d := drafts.get(f["name"])) and d.get("passed") and "flagged" not in d]


def read_drafts(conn: sqlite3.Connection, job_id: int, application_id: int, asked: list[dict], *, corpus: Corpus,
                check: dict, name: str | None) -> int:
    """The second reading of every passing draft that hasn't had one (issue 351), each stored as it ends, so a later
    stop keeps what was read. With a setting it needs missing, each such draft says so instead and keeps its text.
    An error from Jev or from the edit pass (DecideError, InvalidReply) is caught per draft and recorded as its
    `second_read` line, the draft standing as written, so the job goes on to its park for failing drafts (issue 358).
    Returns how many were read."""
    pol = llm.policy()
    stored = db.get(conn, "application", application_id)["form_drafts"] or {}
    todo = unread(stored.get("fields") or {}, asked)
    if not todo:
        return 0
    if missing := llm.voice_entry_errors(pol):
        line = SKIPPED_READ.format(missing=" or ".join(missing))
        fields = {**stored["fields"], **{f["name"]: {**stored["fields"][f["name"]], "second_read": line} for f in todo}}
        with db.transaction(conn):
            db.update(conn, "application", application_id, {"form_drafts": {**stored, "fields": fields}})
        return 0
    done = 0
    for f in todo:
        draft = {k: v for k, v in stored["fields"][f["name"]].items() if k != "second_read"}
        try:
            read = second_read(conn, job_id, corpus, f, draft, check=check, name=name, pol=pol)
            done += 1
        except (llm.DecideError, llm.InvalidReply) as e:   # this draft unread, as written; the others still read
            said = " ".join(str(e).split())[:200]
            read = {**draft, "second_read": READ_FAILED.format(error=f"{type(e).__name__}: {said}" if said
                                                                else type(e).__name__)}
        stored = db.get(conn, "application", application_id)["form_drafts"] or {}
        with db.transaction(conn):
            db.update(conn, "application", application_id,
                      {"form_drafts": {**stored, "fields": {**stored["fields"], f["name"]: read}}})
    return done


def store_form(conn: sqlite3.Connection, application_id: int, form: dict) -> None:
    with db.transaction(conn):
        db.update(conn, "application", application_id, {"form": form})


def tailor_answer(payload: dict, *, conn: sqlite3.Connection, job_id: int) -> dict:
    """The form questions' job (§2.1, §2.6): draft_answers, which leaves out `then`, the questions he added after its
    batch request was already asked (issue 936). Those are never sent in the request it replays, so its paid reply is
    used as asked; once it ends done, a successor drafts them alone (`draft` "one", their `keys`), one call. A run that
    parks keeps `then` on its payload, so Run again or his answer still drafts them after."""
    then = list(payload.get("then") or [])
    result = draft_answers(payload, conn=conn, job_id=job_id)
    if not then:
        return result
    return {**result, "enqueue": [*result.get("enqueue", []), {"kind": "tailor_answer", "payload": {
        "posting_id": payload["posting_id"], "application_id": payload["application_id"], "draft": "one", "keys": then}}]}


def draft_answers(payload: dict, *, conn: sqlite3.Connection, job_id: int) -> dict:
    """The form questions (Robin, Nov 12; §2.1, §2.6, §2.7): read the application's form, free and with no model, then
    draft its written answers and its cover letter when due, in one call, every draft checked in code, at most one
    rewrite told its failures. Drafts that pass are stored; any still failing after the rewrite parks `needs_input`,
    the passing ones kept. A redraft (`draft: "one"`, #142) asks one question, `key`, with his `note`, lists the form's
    other passing drafts as kept, and replaces only that draft, the old one kept as its `earlier`. It never fills or
    submits anything, and never writes to the answer bank. A `due` run whose stored drafts are its own, for the current
    page, is Run again of this job after it parked: it drafts only the failing or missing questions, told each failing
    draft as the rewrite is, and the passing drafts stay as they are (#272)."""
    from jobagent.agents import apply
    application = db.get(conn, "application", payload["application_id"])
    posting = db.get(conn, "posting", application["posting_id"])
    mode = payload.get("draft") if payload.get("draft") in DRAFT_MODES else "read"   # no word never drafts (issue 1799)
    if (added := payload.get("added")) and (mode == "read" or (mode == "due" and application["form_drafts"]
                                                               and not own_drafts(conn, job_id, application))):
        mode, payload = "one", {**payload, "keys": added}   # his questions joined this job: they are drafted (issue 893)
    base = {"posting_id": posting["id"], "application_id": application["id"]}
    if application["submitted_at"] is not None:
        return {**base, "skipped": "sent"}
    before = application["form"] or {}
    read = apply.read_form(posting, before)
    unread = set()                                    # fields Jev couldn't be reached for, under decide (issue 1803)
    kept = None                                       # a failed read never wipes a good one (#51, fix round 1)
    if read.get("kept"):                              # Greenhouse's API failed: its stored read stays, not the browser's
        kept = read["kept"]
    elif read["source"] == "not_read" and not read.get("gone") and before.get("source") in apply.READ_SOURCES:
        kept = "not_read"                             # a re-read that found nothing keeps what was read
    if kept:
        form = before
    elif read.get("gone") and before.get("fields"):   # closed since it was read: what was read, and its drafts, stay (fix round 1)
        form = {**before, "gone": True, "why": apply.GONE}
    else:
        if before.get("source") == "pasted" and read["source"] not in apply.API_SOURCES:
            read = {key: before[key] for key in ("source", "fields")}   # his pasted questions stay until a site's data is read
        read = {**read, "fields": [f for f in read["fields"] if not apply.is_added(f)]}   # his added ones go back below
        read = {**read, "fields": [f for f in read["fields"] if not f.get("standard")]}   # added below, as of today
        form = {**read, "read_at": db.now(conn), "counts": apply.form_counts(read["fields"])}
        decide = fields.mode() == "decide"
        if found := fields.read(conn, job_id, form["fields"], company_of(conn, posting)):   # beside each field (issue 554)
            form = {**form, "fields": fields.attach(form["fields"], found), "jev_fields": fields.record(found)}
        elif decide:                                  # Jev unreached: the reads kept before stand (issue 1803)
            form = apply.with_earlier_reads(form, before)
        if decide:                                    # listed as Jev read them, not as the word patterns do (issue 1803)
            form = apply.decided_groups(form, posting)
            unread = apply.unread_fields(form) if found is None else set()
        form = with_standard(form, posting, company_of(conn, posting), application["form_drafts"])
        form = apply.with_added(form, [f for f in before.get("fields") or [] if apply.is_added(f)])   # kept (issue 741)
    store_form(conn, application["id"], form)
    # a form holding only his added questions has no source until a site's form is read (issue 1060)
    done = {**base, "form": form.get("source"), "counts": form.get("counts") or apply.form_counts(form.get("fields") or []),
            **({"kept": kept} if kept else {})}
    if form.get("gone"):                              # a closed posting is never drafted, Draft again included (fix round 2)
        return {**done, "drafted": 0, "not_drafted": "gone"}
    then = payload.get("then") or []                  # added after its batch request was asked: drafted after (issue 936)
    asked = [f for f in drafted_fields(form) if f["name"] not in then]
    keys = payload.get("keys") or [payload.get("key")]
    if mode != "read" and (unread & set(keys) if mode == "one" else unread):   # never skipped without a word (issue 1803)
        store_form(conn, application["id"], {**form, "note": UNREAD_LINE})
        return {**done, "drafted": 0, "not_drafted": "unread"}
    if mode == "one":                                 # Redraft: that one question only (#142); his added ones (issue 741)
        asked = [f for f in asked if f["name"] in keys]
        if not asked:
            return {**done, "drafted": 0, "not_drafted": "no_question"}
    if not asked or mode == "read":
        return {**done, "drafted": 0}
    company = company_of(conn, posting)
    if llm.answer_skipped(company):
        store_form(conn, application["id"], {**form, "note": SKIPPED_LINE})
        return {**done, "drafted": 0, "not_drafted": "skip_list"}
    finishing = mode == "due" and own_drafts(conn, job_id, application)   # Run again of this job, parked (#272)
    if answer_writer() == WHOLE and mode == "due" and not finishing:   # the whole-text writer's first job, parked and
        finishing = queued_texts(conn, job_id)       # run again, has queued the form's other texts (issue 1167)
    if application["form_drafts"] and mode not in ("again", "one") and not finishing:   # never drafted automatically a second time (§2.6)
        return {**done, "drafted": 0, "kept": True}
    args = {"mode": mode, "payload": payload, "done": done, "company": company, "finishing": finishing}
    if answer_writer() == "mindset":                 # the form read and wording m, the letter first (issue 971)
        return mindset_route(conn, job_id, application, posting, form, asked, **args)
    if answer_writer() == WHOLE:                     # the whole-text writer, one job a text (issue 1167)
        return whole_route(conn, job_id, application, posting, form, asked, **args)
    if answer_writer() != "topics":                  # stories, or absent: the story-bank writer drafts every field
        return stories_answer(conn, job_id, application, posting, form, asked, **args)
    lw = letter_writer()
    letters = [f for f in asked if f["group"] == COVER] if lw in ("stories", ONECALL) else []
    if not letters:                                  # the topics writer (issue 711), the letter too under letter_writer topics
        return topics_answer(conn, job_id, application, posting, form, asked, **args)
    rest = [f for f in asked if f["group"] != COVER]
    if not rest:                                     # a cover letter and nothing else: the letter's writer alone
        return LETTER_ROUTES[lw](conn, job_id, application, posting, form, letters, **args)
    return both_writers(conn, job_id, application, posting, form, asked, rest, letters, **args, letter_by=lw)


def stories_answer(conn: sqlite3.Connection, job_id: int, application: dict, posting: dict, form: dict,
                   asked: list[dict], *, mode: str, payload: dict, done: dict, company: str, finishing: bool,
                   share: dict | None = None) -> dict:
    """tailor_answer's story-bank writer (§2.6, The form questions): every field under policy.answer_writer stories,
    and only the cover letter under answer_writer topics while policy.letter_writer is stories (issue 740). `share`,
    when the topics writer drafts the form's other fields, keeps its drafts beside these (`joined`)."""
    reading_only = finishing and not unfinished(application["form_drafts"], asked)
    if reading_only and not unread((application["form_drafts"] or {}).get("fields") or {}, asked):
        return {**done, "drafted": 0, "kept": True}
    if missing := llm.answer_entry_errors(llm.policy()):   # checked right before the call, as the typed review checks its own
        store_form(conn, application["id"], {**form, "note": MISSING_LINE.format(missing=" or ".join(missing))})
        return {**done, "drafted": 0, "not_drafted": "settings", "missing": missing}
    name, unsigned = signed_name() if any(f["group"] == "cover_letter" for f in asked) else (None, [])
    if unsigned:                                     # his name signs the letter: never a default (rule 6), before anything is paid
        raise jobs.NeedsInput("missing_profile_key", detail={
            "why": f"config/profile.yaml has no {' or '.join(unsigned)}, which signs the cover letter."})
    page = answer_page(application)
    if page is None:
        store_form(conn, application["id"], {**form, "note": NO_PAGE_LINE})
        return {**done, "drafted": 0, "not_drafted": "no_page"}
    corpus = Corpus()
    jd = posting.get("jd_text") or ""
    check = {"corpus": corpus, "posting_text": f"{jd} {posting.get('title') or ''}",
             "known": " ".join([jd, company, posting.get("title") or "", page,
                                ledger.known_names(corpus.page_projects(), corpus.ledger)]).lower(),
             "masked": (company, posting.get("title") or ""),
             "read": lambda todo: read_names(conn, job_id, todo)}   # each answer's names in one call (#72)
    before_drafts = application["form_drafts"] or {}
    note = (payload.get("note") or "")[:NOTE_CHARS] if mode == "one" else None
    others = {k: d for k, d in (before_drafts.get("fields") or {}).items() if k not in {f["name"] for f in asked}} \
        if mode == "one" else {}
    drafts, calls, revision, todo = {}, [], redraft_revision(others) if mode == "one" else "none", asked
    if finishing:                                    # only the failing or missing drafts, told as the rewrite is (#272)
        drafts = dict(before_drafts.get("fields") or {})
        calls, todo = list(before_drafts.get("llm_call_ids") or []), unfinished(before_drafts, asked)
        revision = answer_revision(drafts, todo)
    drafting = [] if reading_only else todo           # Run again with every draft passing: only the second reading (issue 351)
    for n in range(1, ANSWER_PASSES + 1 if drafting else 1):
        f = answer_fields(corpus, posting, company, page, todo, revision, note)
        got = llm.call(ANSWER_PROMPT, conn=conn, job_id=job_id, reply=AnswerReply, wording=WORDINGS["stories"],
                       ledger=f["ledger"], stories=f["stories"],
                       page=f["page"], company=f["company"], title=f["title"], posting=f["posting"],
                       questions=f["questions"], revision=f["revision"], note=f["note"])
        calls.append(got.llm_call_id)
        drafts.update(drafts_for(got.fields, todo, n, name, **check))
        stored = {"page": application["resume_path"], "model": got.model, "prompt_hash": got.prompt_hash, "at": db.now(conn),
                  "llm_call_ids": calls, "passes": n, "fields": {f["name"]: drafts[f["name"]] for f in asked}}
        if mode == "one":                            # only that draft replaced, the old one its `earlier` (#142)
            stored = redrafted(before_drafts, stored, note)
        stored = joined(conn, application["id"], stored, "stories", share)
        with db.transaction(conn):                   # each pass stored, so passing drafts stay whatever comes next
            db.update(conn, "application", application["id"], {"form_drafts": stored, "form": {**form, "note": None}})
        todo = [f for f in asked if not drafts[f["name"]]["passed"]]
        if not todo:
            break
        revision = answer_revision(drafts, todo, others)
    if reading_only:
        drafts, todo = dict(before_drafts.get("fields") or {}), []
    read = read_drafts(conn, job_id, application["id"], asked, corpus=corpus, check=check, name=name)
    result = {**done, "drafted": len(drafting), "passed": sum(drafts[f["name"]]["passed"] for f in asked),
              "calls": len(calls), "read": read}
    if todo:                                         # never a third pass: the failing ones wait for him (rule 8)
        listed = [{"name": f["name"], "label": f["label"], "failures": drafts[f["name"]]["failures"]} for f in todo]
        why = (f"{len(todo)} of {len(asked)} drafts didn't pass after the rewrite; the drafts that passed are stored. "
               + " ".join(f"{q['label']}: {'; '.join(q['failures'])}." for q in listed))
        raise jobs.NeedsInput(CHECKS_FAILED, detail={"why": why, "failed": listed, **result})
    return result


def own_drafts(conn: sqlite3.Connection, job_id: int, application: dict) -> bool:
    """Whether the stored drafts are this job's own, for the application's current page: every call
    form_drafts.llm_call_ids names is this job's, and form_drafts.page is its resume_path. Then a `due` run is Run
    again of this job after it parked, which finishes its failing drafts (§2.6, #272)."""
    stored = application["form_drafts"] or {}
    ids = stored.get("llm_call_ids") or []
    if not ids or stored.get("page") != application["resume_path"]:
        return False
    owners = conn.execute(f"SELECT job_id FROM llm_call WHERE id IN ({', '.join('?' * len(ids))})", ids).fetchall()
    return len(owners) == len(set(ids)) and all(r["job_id"] == job_id for r in owners)


def unfinished(stored: dict, asked: list[dict]) -> list[dict]:
    """The asked fields whose stored draft failed or is missing: what Run again of a parked form job drafts (#272)."""
    fields = (stored or {}).get("fields") or {}
    return [f for f in asked if not (fields.get(f["name"]) or {}).get("passed")]


def drafted_fields(form: dict) -> list[dict]:
    """The form's fields a draft is written for: its written questions and its cover letter, never one aimed at AI tools
    (one stored before #72 too, fix round 1)."""
    from jobagent.agents import apply
    return [f for f in form.get("fields") or [] if f["group"] in DRAFTED and not apply.ai_aimed(f)]


def redrafted(before: dict, stored: dict, note: str | None) -> dict:
    """form_drafts after a redraft (#142): the drafts as they were, the one redrafted replaced by the new draft, which
    names its own call (`redraft`: model, prompt_hash, at, llm_call_ids and his note) and keeps the old one's draft as
    `earlier`, its own `redraft` with it so a draft brought back still names its call and note (fix round 1), never an
    earlier's earlier."""
    fields = dict(before.get("fields") or {})
    for key, new in stored["fields"].items():
        old = fields.get(key)
        fields[key] = {**new, "redraft": {k: stored[k] for k in ("model", "prompt_hash", "at", "llm_call_ids")} | {"note": note or None},
                       **({"earlier": {k: v for k, v in old.items() if k != "earlier"}}
                          if old and old.get("text") else
                          {"earlier": old["earlier"]} if old and old.get("unwritten") and old.get("earlier") else {})}
    if not before.get("fields"):                      # nothing drafted before: this call is the drafts' own
        return {**stored, "fields": fields}
    return {**before, "fields": fields}


def use_earlier(conn: sqlite3.Connection, application_id: int, key: str) -> bool:
    """Use the earlier draft (#142): the redrafted question's earlier draft becomes its draft again, and the one it
    replaces becomes its earlier, so either can be chosen back; free, with no call. False when it has no earlier."""
    app = db.get(conn, "application", application_id)
    stored = app["form_drafts"] or {}
    current = (stored.get("fields") or {}).get(key)
    if not current or not current.get("earlier"):
        return False
    swapped = {**current["earlier"], "earlier": {k: v for k, v in current.items() if k != "earlier"}}
    db.update(conn, "application", application_id, {"form_drafts": {**stored, "fields": {**stored["fields"], key: swapped}}})
    return True


def form_view(conn: sqlite3.Connection, application: dict, pending: dict | None = None) -> dict:
    """What the form section shows (§6), built on read with no call: where the form was read from and when, its counts,
    why it wasn't read, the flags, each drafted question with its draft, words and characters, whether it passed and why
    not, whether the drafts were written for an earlier page, his questions with their options and the consents at submit,
    and the form job still to finish, a parked text of the form aside (`standing_form_job`); `parked`, that text's job
    and its line, only when it is the application's newest form job, which every change of one answer is refused for."""
    from jobagent.agents import apply
    form, stored = application.get("form") or {}, application.get("form_drafts") or {}
    every = form.get("fields") or []
    kept = [f for f in every if not apply.bare_consent(f)]     # a stored "gdpr" names nothing on the form (#72)
    aimed = {f["name"] for f in kept if f["group"] in DRAFTED and apply.ai_aimed(f)}   # stored before #72 under written
    fields = [{**f, "group": "yours"} if f["name"] in aimed else f for f in kept]       # his, under For you (fix round 2)
    drafts = stored.get("fields") or {}
    changed = len(kept) < len(every) or aimed               # the line's numbers match what the section shows
    counts = apply.form_counts(fields) if changed else form.get("counts") or apply.form_counts(fields)
    if pending is None:                               # a list passes db.pending_form_jobs, one query for every row
        pending = db.pending_form_jobs(conn)
    found = pending.get(application.get("id")) or {}
    pending, text = found.get("standing"), found.get("parked")   # a parked text never closes Draft again (issue 2179)
    drafted = []
    for f in fields:
        if f["group"] not in DRAFTED:                     # a stored AI question moved to yours above (fix round 2)
            continue
        d = drafts.get(f["name"])
        limit = d["limit"] if d and d.get("limit") else answer_limit(f)   # a topics draft keeps its own (issue 711)
        drafted.append({"name": f["name"], "label": "Cover letter" if f["group"] == "cover_letter" else f["label"],
                        **({"his": True} if apply.is_added(f) else {}),   # a question he added, his to remove (issue 741)
                        "cover_letter": f["group"] == "cover_letter", "required": f["required"], "limit": limit_line(limit),
                        **({"standard": f["standard"]} if f.get("standard") else {}),   # YC's standard question (issue 714)
                        "characters_limit": "characters" in limit_caps(limit),
                        "sentences_limit": "sentences" in limit_caps(limit),
                        **({"text": d["text"], "words": d["words"], "characters": d["characters"],
                            "sentences": d["sentences"] if "sentences" in d else sentence_count(d.get("body") or d["text"] or ""),
                            "passed": d["passed"],
                            "failures": d["failures"], "earlier": (d.get("earlier") or {}).get("text"),
                            "flagged": d.get("flagged") or [], "second_read": d.get("second_read"),
                            **{k: d[k] for k in MARK_KEYS if k in d},
                            **({"plan": letter_plan_view(d.get("plan"))} if letter_plan_view(d.get("plan")) else {})}
                           if d else {"text": None})})
    group = lambda g: [{"label": f["label"], "options": f["options"], "required": f["required"],
                        **({"name": f["name"], "his": True} if apply.is_added(f) else {}),   # his to remove (issue 741)
                        **({"note": apply.AI_AIMED_LINE} if apply.ai_aimed(f) else {})} for f in fields if f["group"] == g]
    consents = [{"label": apply.first_sentence(f["label"]), "options": f["options"], "required": f["required"],
                 **({"name": f["name"], "his": True} if apply.is_added(f) else {})}
                for f in fields if f["group"] == "yours_at_submit"]   # by its label, its first sentence (#72)
    return {"source": form.get("source"), "read_at": form.get("read_at"), "why": form.get("why"), "note": form.get("note"),
            "gone": bool(form.get("gone")),           # closed: nothing is drafted again (fix round 3)
            "counts": counts, "line": form_line(form, counts), "flags": group("flagged"), "drafted": drafted,
            "yours": group("yours"), "at_submit": consents,
            "earlier_page": bool(stored) and stored.get("page") != application.get("resume_path")   # YC's rests on no page
                            and (not drafts or any(not (d or {}).get("standard") for d in drafts.values())),
            "drafted_at": stored.get("at"), "model": stored.get("model"), "has_drafts": bool(stored),
            "can_paste": form.get("source") in ("not_read", "pasted", "page") and not application.get("submitted_at")
                         and not form.get("gone"),    # a closed posting takes no paste (fix round 4)
            "pending": {"job_id": pending["id"], "state": pending["state"], "joins": pending["state"] in FORM_JOINS,
                        "asked": pending["state"] in FORM_JOINS and bool(pending.get("asked")),   # issue 936
                        "said": pending_said(pending)} if pending else None,
            **({"parked": {"job_id": text, "said": PENDING_LINES["needs_input"]}} if text else {}),
            "sent": application.get("submitted_at") is not None}


FORM_JOINS = ("queued", "held", "waiting")         # a form job not started: his added question joins it (issue 893)
PENDING_LINES = {"queued": "Queued to read and draft the form; it hasn't started.",
                 "held": "Held: reading and drafting the form waits until it is let go.",
                 "night": "Waiting for tonight's batch.",
                 "waiting": "Waiting for the batch's answer to draft the form.",
                 "running": "Reading or drafting the form…",
                 "needs_input": "A form job is waiting in Needs you."}


def pending_said(pending: dict) -> str:
    """The form job's line in words, by its state (issue 893): a held overnight job waits for tonight's batch."""
    state = pending["state"]
    return PENDING_LINES["night" if state == "held" and pending.get("night") else state]


def joined_keys(payload: dict, add: list[str] = (), drop: str | None = None, *, after: bool = False) -> dict:
    """A waiting form job's payload with his added questions joined to it or one dropped (issue 893): a draft of named
    questions (`draft` "one") takes them in its `keys`; a draft of every question has them in `added`, which its run
    drafts when it would draft none of them otherwise (a read, or a `due` run that keeps the drafts it finds). With
    `after`, the job's batch request already asked without them (issue 936): they go in `then`, which its run leaves
    out of what it drafts, so the request it replays stays the one asked, and they are drafted on their own once it ends (tailor_answer's successor).
    A dropped key leaves every list it is in."""
    main = "then" if after else "keys" if payload.get("draft") == "one" else "added"
    out = payload
    for field in dict.fromkeys([main, "then"]):        # a drop leaves `then` too; an add goes only in `main`
        was = list(out.get(field) or ([out["key"]] if field == "keys" and out.get("key") else []))
        joined = [*was, *[k for k in add if k not in was]] if field == main else was
        now = [k for k in joined if k != drop]
        if now != was:
            out = {**out, field: now}
    return out


def form_line(form: dict, counts: dict) -> str:
    """The section's first line, after where and when: the counts, or why the form wasn't read (§6)."""
    if not form:
        return "The form hasn't been read yet."
    if form.get("source") == "not_read":
        return form.get("why") or apply_not_read()
    n = lambda k, one, many: f"{counts.get(k, 0)} {one if counts.get(k, 0) == 1 else many}"
    parts = [n("usual", "usual field the profile answers", "usual fields the profile answers"),
             n("written", "written question", "written questions"),
             "a cover letter" if counts.get("cover_letter") else "no cover letter",
             n("yours", "question for you", "questions for you"), n("yours_at_submit", "consent at submit", "consents at submit")]
    if counts.get("flagged"):
        parts.insert(0, n("flagged", "flagged question", "flagged questions"))
    line = ", ".join(parts) + "."
    return f"{form['why']} As read before it closed: {line[0].lower()}{line[1:]}" if form.get("gone") else line


def apply_not_read() -> str:
    from jobagent.agents import apply
    return apply.NO_FORM


# ---------------------------------------------------------------- the topics writer (issue 711, behind policy.answer_writer)
#
# The answer writer's seventh build (§2.6, The form questions: the topics writer; Fable's design of Nov 27, sections 2,
# 5.2, 6 and 7.2, and of Nov 28, sections 10.5 to 10.7, with Robin's answers of Nov 28). Under policy.answer_writer
# topics, tailor_answer reads each written question with the classifier and the gate (questions.py, issue 709), chooses
# the topic and the interest by his order of precedence, writes each question's brief, and sends tailor_answer.md's
# wording t: his topics, interests, closings, rewrites and passages of his own writing above the mark, the posting's
# sections and the company's notes below it. Python checks facts and structure only (check_topics_answer); the readers
# and the edit pass on Jev are the next build's. Under stories, or with the knob absent, the story-bank writer runs as
# before, wording s.

WRITERS = ("stories", "topics")                      # the two writers of issue 740, each a policy.letter_writer value
WHOLE = "whole"                                      # the whole-text writer, writer.py (issue 1167; docs/writer/DESIGN.md §18)
ONECALL = "onecall"                                  # the one-call writer of a cover letter, writer.py (issue 1349)
LETTER_WRITERS = (*WRITERS, "mindset", WHOLE, ONECALL)   # policy.letter_writer's values; mindset, the judgment's plan
#                                                     and letter_write.md, only under answer_writer mindset (issue 972);
#                                                     whole only under answer_writer whole (issue 1167); onecall, the
#                                                     letter by write_text_onecall.md, its two reads and one revise,
#                                                     under answer_writer topics, mindset or whole (issue 1349)
ANSWER_WRITERS = (*WRITERS, "mindset", WHOLE)        # policy.answer_writer: absent is stories (Fable, step 2, the rollout
#                                                     knob); mindset, the form read and wording m (issue 971); whole (1167)
WORDINGS = {"stories": "s", "topics": "t"}            # tailor_answer.md's wording for each writer
MIND_WORDING = "m"                                   # the answer writer's under policy.answer_writer mindset (issue 971)
PLAN_WORDING = "p"                                   # the topics writer's under policy.letter_plan on (Fable 4.4; issue 744)
SENT_SECTIONS = ("about_company", "about_role", "responsibilities", "working_there")   # what the writer may read
NOT_SENT = "not sent"                                # a section held back on purpose (Fable 10.6)
NO_SECTION = "none"                                  # a section the posting doesn't have
BEATS = ("what", "why", "challenge", "how", "result")
COMPANY_NOTE_KINDS = ("product", "company")           # what a company_interest answer's opening rests on (Fable 10.7)
SUMMARY_TOPICS = ("northwind", "research", "jobigent")  # an experience summary covers these, those that are on (Fable 7.2)
FIGURES = {"proud_work": 2, "hard_problem": 2, "fit": 1, "why_role": 1, "asks_ai": 1, None: 1, "company_interest": 0,
           "working_there": 0, "experience_summary": 1, "starting_point": 0}   # Fable 6.3; the letter: COVER_FIGURES
COVER_FIGURES = (2, 1)                               # a cover letter: 2 in the whole letter, at most 1 in a paragraph
TOPIC_KINDS = {"proud_work": 1, "hard_problem": 1, "fit": 3, "why_role": 1, "working_there": 1}   # how many topics a kind takes
COVER_TOPICS, COVER = 2, "cover_letter"
QUESTION_MARKS = {"About the company only": "company_only", "Part of this is yours": "part_yours"}   # §2.6's `mark` codes
NOT_TOLD = re.compile(r"(?:(?:over|about|nearly|more than)\s+)?(?:\d+|[a-z]+)\+?[ -](?:years?|papers?)\b", re.I)   # not figures
TOPIC_PARK = "unresolved_field"                       # a required question left to him parks, as rule 2's field does
DECLINED = "writer_declined"


def answer_writer(pol: dict | None = None) -> str:
    """policy.answer_writer: stories, the story-bank writer, topics, the topics writer, or mindset, the form read and
    wording m (issue 971); absent is stories. Any other value is refused, in the start check's words, before anything is
    paid (§7)."""
    pol = llm.policy() if pol is None else pol
    value = pol.get("answer_writer", "stories")
    if value not in ANSWER_WRITERS:
        raise ValueError(f"answer_writer ({value!r}, not one of {', '.join(ANSWER_WRITERS)})")
    return value


def answer_writer_errors(pol: dict) -> list[str]:
    """policy.answer_writer's error in the start check's words, [] when absent or one of the three."""
    value = pol.get("answer_writer")
    if value is None or value in ANSWER_WRITERS:
        return []
    return [f"answer_writer ({value!r}, not one of {', '.join(ANSWER_WRITERS)})"]


def letter_writer(pol: dict | None = None) -> str:
    """policy.letter_writer: the writer that drafts a cover letter field under policy.answer_writer topics or mindset,
    stories or topics; absent is stories (issue 740: the letter stays on the story-bank writer until its own design
    passes); mindset, the mindset writer's reads, its plan and letter_write.md, under answer_writer mindset only (issue
    972). Any other value is refused, in the start check's words, before anything is paid (§7)."""
    pol = llm.policy() if pol is None else pol
    if errors := letter_writer_errors(pol):
        raise ValueError(errors[0])
    return pol.get("letter_writer", "stories")


def letter_writer_errors(pol: dict) -> list[str]:
    """policy.letter_writer's error in the start check's words, [] when absent or one of the five; mindset is refused
    unless policy.answer_writer is mindset too, since the letter's plan feeds the form read (issue 972), and whole unless
    policy.answer_writer is whole, since the first call of a form divides his material among its texts (issue 1167);
    onecall unless policy.answer_writer is topics, mindset or whole, since under stories that writer drafts every field
    (issue 1349)."""
    value = pol.get("letter_writer")
    if value is None or value in WRITERS:
        return []
    if value not in LETTER_WRITERS:
        return [f"letter_writer ({value!r}, not one of {', '.join(LETTER_WRITERS)})"]
    if value == WHOLE:                               # the first call of a form divides his material between the
        return [] if pol.get("answer_writer") == WHOLE else [WHOLE_ALONE]   # letter and the answers (issue 1167)
    if value == ONECALL:                             # the letter alone: answer_writer stories drafts every field itself
        return [] if pol.get("answer_writer") in ONECALL_WITH else [ONECALL_ALONE]   # (issue 1349)
    if pol.get("answer_writer") != "mindset":
        return [f"letter_writer ({value!r}, only while answer_writer is mindset)"]
    return []


WHOLE_ALONE = "letter_writer ('whole', only while answer_writer is whole)"   # llm.knob_errors says it too (issue 1167)
ONECALL_WITH = ("topics", "mindset", WHOLE)         # the answer writers beside which a onecall letter is drafted
ONECALL_ALONE = "letter_writer ('onecall', only while answer_writer is topics, mindset or whole)"   # (issue 1349)


def drafted_by(stored: dict, writer: str) -> dict:
    """The call a draft came from in a form two writers drafted (issue 740): its writer, model, prompt_hash, when and
    its calls, so every draft names its own model and prompt_hash (§1)."""
    return {"writer": writer, **{k: stored.get(k) for k in ("model", "prompt_hash", "at", "llm_call_ids", "passes")}}


def joined(conn: sqlite3.Connection, application_id: int, stored: dict, writer: str, share: dict | None) -> dict:
    """form_drafts as one writer stores its pass in a form both writers draft (§2.6, The form questions: the two
    writers in one form; issue 740): its own drafts, each with its `drafted_by`, beside the other writer's drafts as
    they stand in the database, every field in the form's order (`share["order"]`); `llm_call_ids` both writers'
    calls; the top level the topics writer's, with `writers` naming both. Unchanged with no `share` (one writer)."""
    if not share:
        return stored
    now = db.get(conn, "application", application_id)["form_drafts"] or {}
    mine = {k: {**d, "drafted_by": drafted_by(stored, writer)} for k, d in (stored.get("fields") or {}).items()}
    theirs = {k: d for k, d in (now.get("fields") or {}).items() if k in share["theirs"]}
    fields = {k: mine.get(k) or theirs[k] for k in share["order"] if k in mine or k in theirs}
    calls = [*((d.get("drafted_by") or {}).get("llm_call_ids") or [] for d in theirs.values())]
    calls = list(dict.fromkeys([i for ids in calls for i in ids] + list(stored.get("llm_call_ids") or [])))
    top = share.get("top", "topics")                 # the writer whose record is the top level (issue 971: mindset's)
    base = now if writer != top and now.get("writer") == top else stored
    return {**base, "page": stored.get("page"), "fields": fields, "llm_call_ids": calls,
            "writers": list(share.get("writers") or WRITERS[::-1])}


def both_writers(conn: sqlite3.Connection, job_id: int, application: dict, posting: dict, form: dict,
                 asked: list[dict], rest: list[dict], letters: list[dict], letter_by: str = "stories", **args) -> dict:
    """A form with a cover letter and other free-text fields under policy.answer_writer topics and letter_writer
    stories (§2.6, The form questions: the two writers in one form; issue 740), or onecall (`letter_by`, issue 1349):
    the topics writer drafts the other fields, then the letter's writer the letter, each with its own call and its own
    checks, their drafts stored together (`joined`). A writer that parks parks the job once both have run, the drafts
    that passed kept (rule 8)."""
    order = [f["name"] for f in asked]
    names = lambda fs: [f["name"] for f in fs]       # noqa: E731
    results, parked = {}, []
    try:
        results["topics"] = topics_answer(conn, job_id, application, posting, form, rest, **args,
                                          share={"order": order, "theirs": names(letters)})
    except jobs.NeedsInput as e:
        parked.append(e)
        results["topics"] = {k: v for k, v in (e.detail or {}).items() if k not in ("why", "failed", "yours")}
    application = db.get(conn, "application", application["id"])   # the form and drafts as the topics writer left them
    form = application["form"] or form
    share = {"order": order, "theirs": names(rest)}
    if letter_by != "stories":                       # the letter's own writer named beside the topics writer (issue 1349)
        share["writers"] = ["topics", letter_by]
    try:
        results[letter_by] = LETTER_ROUTES[letter_by](conn, job_id, application, posting, form, letters, **args,
                                                      share=share)
    except jobs.NeedsInput as e:
        parked.append(e)
        results[letter_by] = {k: v for k, v in (e.detail or {}).items() if k not in ("why", "failed", "yours")}
    total = lambda key: sum(r.get(key) or 0 for r in results.values() if isinstance(r.get(key), int))   # noqa: E731
    result = {**args["done"], "drafted": total("drafted"), "passed": total("passed"), "calls": total("calls"),
              "writers": results}
    if parked:
        detail = {"why": " ".join((e.detail or {}).get("why") or e.reason for e in parked),
                  "failed": [q for e in parked for q in (e.detail or {}).get("failed") or []], **result}
        if yours := [k for e in parked for k in (e.detail or {}).get("yours") or []]:
            detail["yours"] = yours
        raise jobs.NeedsInput(parked[0].reason, field=parked[0].field, detail=detail)
    return result


class TopicSentence(BaseModel):
    topics: list[str] = []                           # the topic ids it draws on
    beat: str | None = None                          # what, why, challenge, how or result
    company: list[str] = []                          # the company notes it draws on, n1, n2, ...
    interest: str | None = None                      # the interest it states
    section: str | None = None                       # the part of the job description it rests on (Fable 10.6)
    line: str | None = None                          # the line of the role's work it speaks to, w1, w2, ... (Fable 4.4)
    closing: str | None = None                       # the closing it says in its own words (Fable 4.4)


class TopicAnswer(BaseModel):
    key: str
    text: str
    sentences: list[TopicSentence]


class TopicReply(BaseModel):
    """tailor_answer.md wording t's reply (§3; Fable 5.2 and 10.6): each question's answer as plain text, then one
    entry a sentence, extraction and never a rating."""
    answers: list[TopicAnswer]


# ------------------------------------------------------------- his material, as the prompt reads it

def topic_material(config: Path | None = None) -> dict:
    """config/topics.yaml loaded and checked by topics.load (issue 706), with the ledger, his documents and the Jev
    prompts' options: a file it refuses fails loudly (rule 6)."""
    from jobagent import topics
    config = Path(config or CONFIG)
    return topics.load(config / "topics.yaml", claims=config / "claims.yaml", writing=config / "writing",
                       checks=config / "resume-checks.yaml", candidate=config / "candidate.md")


def topics_sent(mat: dict, early_career: bool) -> list[dict]:
    """The topics the writer is sent: those that are on, an early career one only for an early career posting."""
    from jobagent import questions
    return [t for t in mat["topics"] if questions.topic_on(t, early_career)]


def _quoted(items) -> str:
    return ", ".join(json.dumps(str(i), ensure_ascii=False) for i in items) or "none"


def topics_field(sent: list[dict]) -> str:
    """{topics}: each topic sent, its id, name, beats, figures, names, names_when_asked and leave_out; never its
    his_words (Fable 5.2)."""
    out = []
    for t in sent:
        lines = [f"id: {t['id']}", f"name: {t.get('name') or t['id']}", "beats:"]
        lines += [f"  {b}: {t['beats'][b]}" for b in BEATS if (t.get("beats") or {}).get(b)]
        lines += [f"figures: {_quoted(t.get('figures') or [])}", f"names: {_quoted(t.get('names') or [])}",
                  f"names_when_asked: {_quoted(t.get('names_when_asked') or [])}",
                  f"leave_out: {t.get('leave_out') or 'nothing'}"]
        out.append("\n".join(lines))
    return "\n\n".join(out)


def interests_field(mat: dict) -> str:
    from jobagent import questions
    return "\n".join(f"- {i['id']}: {i['text']}" for i in mat["interests"] if questions.on(i))


def closings_field(mat: dict) -> str:
    return "\n".join(f"- {c['id']}: {c['text']}" for c in mat.get("closings") or [])


def rewrites_field(mat: dict) -> str:
    return "\n\n".join(f"before: {r['before']}\nafter: {r['after']}\nwhy: {r['why']}" for r in mat.get("rewrites") or [])


def voice_field(mat: dict) -> str:
    return "\n\n".join(json.dumps(v["quote"], ensure_ascii=False) for v in mat.get("voice_samples") or [])


# ------------------------------------------------------------- what the writer reads of the posting and the company

def writer_context(conn: sqlite3.Connection, job_id: int, posting: dict, company: str) -> dict:
    """The posting's sections, read once by Jev and kept (posting_sections, issue 708), and the company's research and
    notes (research, issue 710), the notes made here when the research is read and they aren't current: the writer is
    where the notes call may be made. Research never blocks a draft, nor does a section read that fails: either is
    written from what is there. {company, title, sections, research, notes, yc, text}."""
    from jobagent import posting_sections, questions, research
    sections = posting.get("sections") or {}
    if not posting_sections.current(sections) and (posting.get("jd_text") or "").strip():
        try:
            sections = posting_sections.read(conn, job_id, posting, company)
            posting_sections.store(conn, posting["id"], sections)
        except (posting_sections.Unread, *questions.FAILED):
            sections = {}
    row = db.get(conn, "company", posting["company_id"]) if posting.get("company_id") else None
    found = dict((row or {}).get("research") or {})
    if found.get("state") == "ok" and not research.notes_current(found):
        try:
            found = research.make_notes(conn, row["id"], job_id=job_id)
        except (research.NoNotes, *questions.FAILED):
            pass
    notes = list(found.get("notes") or []) if found.get("state") == "ok" else []
    yc = ((row or {}).get("about") or {}).get("description")
    return {"company": company, "title": posting.get("title") or "", "sections": sections, "research": found,
            "notes": notes, "yc": yc, "text": posting.get("jd_text") or ""}


def section_text(ctx: dict, key: str) -> str:
    """One section as the writer reads it: the posting's own, else "none"; a posting whose sections couldn't be told
    apart gives its whole text as About the role, as the choices read it."""
    s = ctx["sections"] or {}
    if s and s.get("readable") is False and key == "about_role":
        return (s.get("whole") or ctx["text"])[:6000] or NO_SECTION
    return (s.get(key) or "").strip() or NO_SECTION


def research_view(ctx: dict) -> dict:
    """The research a draft was written from, as §2.6's writer's marks hold it: {state, reason}."""
    found = ctx["research"] or {}
    return {"state": found.get("state") or "none", "reason": found.get("reason") or (
        None if found.get("state") else "No company site known.")}


# ------------------------------------------------------------- YC's standard question (issue 714)
#
# §2.6, The form questions: YC's standard question (Fable's design of Nov 28, section 10.2; jev-additions 7). Every YC
# posting's form asks why he is interested in the company, and that form is never read, so under policy.answer_writer
# topics the form job adds the question (apply.standard_fields), its class fixed to company_interest with no
# classifier call, its gate the company side's three lines in their order, and the writer sent About the company with
# YC's description under it. A pasted question Jev reads as company_interest replaces it.

YC_ABOUT = "YC's description of the company: {description}"   # under About the company, for the YC question


def standard_of(field: dict) -> str | None:
    return field.get("standard") if field.get("group") != COVER else None


def replacing(fields: list[dict], reads: dict) -> str | None:
    """The written question that replaces the standard one (Fable 10.2, When he pastes the form): the first of `fields`,
    not itself standard, that jev_question.md read as company_interest at its 0.60 or above. `reads` holds each read by
    its question's name, {label, probabilities}, this run's or a stored draft's; a read counts only for a field whose
    label is the one it read, case and punctuation aside, since a pasted question's name is only its place in the paste
    (fix round 1). None when there is none."""
    from jobagent import questions
    from jobagent.ats import greenhouse_form as gh
    at = questions.at(questions.QUESTION, "company_interest")
    for f in fields:
        read = reads.get(f["name"]) or {}
        if f.get("group") == "written" and not f.get("standard") and \
                gh.normal(read.get("label") or "") == gh.normal(f.get("label") or "") and \
                ((read.get("probabilities") or {}).get("company_interest") or 0.0) >= at:
            return f["name"]
    return None


def stored_reads(stored: dict | None) -> dict:
    """Each stored draft's classifier read by its question's name: {label, probabilities}, the label the draft
    answered and plan_record's `classified` probabilities."""
    return {k: {"label": (d or {}).get("label") or "",
                "probabilities": ((d or {}).get("classified") or {}).get("probabilities") or {}}
            for k, d in ((stored or {}).get("fields") or {}).items()}


def with_standard(form: dict, posting: dict, company: str, stored: dict | None) -> dict:
    """The form with its standard questions (apply.standard_fields) after the ones read or pasted, under
    policy.answer_writer topics only, each as the knob sets it today; none where a stored draft's question replaced
    it. The counts follow."""
    from jobagent.agents import apply
    if answer_writer() != "topics":
        return form
    std = apply.standard_fields(posting, company)
    if not std or replacing(form["fields"], stored_reads(stored)):
        return form
    fields_ = [*form["fields"], *std]
    return {**form, "fields": fields_, "counts": apply.form_counts(fields_)}


def fixed_class(field: dict, pol: dict | None = None) -> dict:
    """The standard question's class (Fable 10.2): route job, asks company_interest, by his own words; no call. An
    optional question, so policy.answers_optional skip leaves it to him as it does any optional one."""
    from jobagent import questions
    out = {"state": "ask", "route": "job", "kinds": ["company_interest"], "reason": None, "mark": None,
           "link_line": False, "names": False, "who_did_what": False, "classified": "fixed", "fixed": standard_of(field)}
    if not field.get("required") and questions.answers_optional(pol) == "skip":
        return {**out, "state": "left", "mark": questions.LEFT_OPTIONAL}
    return out


def standard_gate(conn: sqlite3.Connection, job_id: int, field: dict, classified: dict, ctx: dict, mat: dict) -> dict:
    """The standard question's gate (Fable 10.2, The gate), its order fixed: no source, a card and no call
    (no_company_source); then company_is_described, a no a card (company_too_thin); then interest_meets_company once for
    each interest whose speaks_to holds company, none a card (no_company_reason). Never asks_beyond_material: the
    question is his own wording. A failed call decides nothing: drafted, marked "Not checked"."""
    from jobagent import questions
    if classified["state"] != "ask":
        return questions._finish({"state": classified["state"], "reason": None, "mark": classified.get("mark")}, field, None)
    a = questions._Asker(conn, job_id)
    try:
        state = questions.gate_state(field, ctx, ["company_interest"], mat)
        ok, reason, passed = questions._side_company(a, state, mat["interests"])
        out = ({"state": "draft", "reason": None, "kinds": ["company_interest"],
                "interests": {"company_interest": passed}} if ok else {"state": "manual", "reason": reason})
    except questions.FAILED as e:
        out = {"state": "draft", "mark": questions.NOT_CHECKED, "kinds": ["company_interest"],
               "error": f"{type(e).__name__}: {e}"}
    return questions._finish(out, field, a)


# ------------------------------------------------------------- each question's plan: classify, gate, choose, brief

def choice_view(choice: dict | None, by_id: dict, name_key: str) -> dict | None:
    """A choice as §2.6's writer's marks hold it: {id, name, section, close}, the section with Qualifications by its
    name, the close second {id, name} when the choice was close."""
    if not choice or not choice.get("winner"):
        return None
    name = lambda i: (by_id.get(i) or {}).get(name_key) or i   # noqa: E731
    section = {"requirements": "qualifications"}.get(choice.get("section"), choice.get("section"))
    close = {"id": choice["runner_up"], "name": name(choice["runner_up"])} \
        if choice.get("close") and choice.get("runner_up") else None
    return {"id": choice["winner"], "name": name(choice["winner"]), "section": section, "close": close}


def _choose(reader, prompt: str, cands: list[str], order: list[str], *, exclude=(), most: int = 1) -> dict | None:
    """questions.choose, or None when a call it needs fails: the brief then names nothing and the writer uses the work
    that answers best, as the prompt says."""
    from jobagent import questions
    try:
        return questions.choose(reader, prompt, cands, order, exclude=exclude, most=most)
    except questions.FAILED:
        return None


def topic_limit(field: dict, plan: dict) -> dict:
    """The length a topics draft keeps: the stated limit as today, else the default by what it asks (apply.TOPIC_WORDS),
    a starting point three sentences too, a cover letter 180 to 260 words, 200 to 300 while policy.letter_plan is on
    (apply.topic_cover_words, issue 744)."""
    from jobagent.agents import apply
    if field.get("limit"):
        return {**field["limit"], "stated": True}
    if field["group"] == COVER:
        low, high = apply.topic_cover_words()
        return {"min": low, "max": high, "unit": "words", "stated": False}
    if plan["route"] == "personal":
        return {"max": apply.TOPIC_WORDS["starting_point"], "unit": "words",
                "sentences": {"max": apply.STARTING_SENTENCES}, "stated": False}
    kinds = list(plan["kinds"])
    if all(k in kinds for k in ("company_interest", "working_there")):   # the pair is one kind, "both" (Fable 10.6)
        kinds = [k for k in kinds if k not in ("company_interest", "working_there")] + ["both"]
    words = [apply.TOPIC_WORDS.get(k, apply.TOPIC_WORDS[None]) for k in kinds] or [apply.TOPIC_WORDS[None]]
    return {"max": min(words), "unit": "words", "stated": False}   # two kinds: the stricter, the shorter (Robin, Nov 29)


COVER_LEEWAY = 0.10                                  # a letter with no stated limit: its target, about 10% either side (issue 1061)


def checked_limit(limit: dict, field: dict) -> dict:
    """The limit a draft is held to (issue 1061): a cover letter's with no stated limit is a target, held with
    COVER_LEEWAY either side (180 to 260 words checks 162 to 286), so a letter a few words off never fails or blocks an
    edit; a stated limit, and every other field's, held exactly."""
    if field.get("group") != COVER or limit.get("stated") or limit.get("unit") != "words":
        return limit
    out = {**limit, "max": round(limit["max"] * (1 + COVER_LEEWAY))}
    if limit.get("min"):
        out["min"] = round(limit["min"] * (1 - COVER_LEEWAY))
    return out


def figures_allowed(plan: dict) -> int:
    """How many figures the answer may hold (Fable 6.3), by its kind, the fewest of its kinds when it asks several
    (Robin, Nov 29); a starting point none; a letter 2."""
    if plan["group"] == COVER:
        return COVER_FIGURES[0]
    if plan["route"] == "personal":
        return FIGURES["starting_point"]
    return min((FIGURES.get(k, FIGURES[None]) for k in plan["kinds"]), default=FIGURES[None])


def plan_questions(conn: sqlite3.Connection, job_id: int, asked: list[dict], ctx: dict, mat: dict,
                   level: dict | None, reads: dict | None = None) -> tuple[list[dict], dict]:
    """Each asked field's plan (Fable, steps 3 to 6): the classifier's read and the gate's, then the topic and the
    interest chosen by his order of precedence, the second question of a kind taking the next choice. The cover letter
    is never classified, nor a standard question, whose class is fixed (fixed_class) and whose gate is its own
    (standard_gate); one a pasted question replaces is planned `replaced`, never gated (`reads`, the stored drafts'
    probabilities by name, with this run's). Returns (plans, the level read), the level asked once and only where an
    early career topic would otherwise be a candidate."""
    from jobagent import questions
    topics_all, interests = mat["topics"], mat["interests"]
    by_topic, by_interest = {t["id"]: t for t in topics_all}, {i["id"]: i for i in interests}
    order = questions.his_order(topics_all)
    plans = []
    for f in asked:
        if f["group"] == COVER:
            plans.append({"field": f, "group": COVER, "route": "job", "kinds": [], "classified": None,
                          "gate": {"state": "draft"}, "state": "draft"})
            continue
        if standard_of(f):
            found = fixed_class(f)
        else:
            found = questions.classify(conn, job_id, f, company=ctx["company"], title=ctx["title"])
        plans.append({"field": f, "group": f["group"], "route": found.get("route") or "job", "kinds": found["kinds"],
                      "classified": found, "state": "pending"})
    if any(standard_of(p["field"]) for p in plans if p["group"] != COVER):   # the paste rule (Fable 10.2)
        reads = {**(reads or {}), **{p["field"]["name"]: {"label": p["field"].get("label") or "", "probabilities":
                                                          (p["classified"] or {}).get("probabilities") or {}}
                                     for p in plans if p["group"] != COVER and not standard_of(p["field"])}}
        written = [f for f in ctx.get("fields") or [p["field"] for p in plans]]
        if by := replacing(written, reads):
            for p in plans:
                if p["group"] != COVER and standard_of(p["field"]):
                    p.update(state="replaced", replaced_by=by)
    if level is None:
        needs = any(questions.needs_level(["fit"] if p["group"] == COVER else p["kinds"], topics_all,
                                          asks_ai=bool((p["classified"] or {}).get("names")))
                    for p in plans if p["route"] != "personal" and p["state"] != "replaced")   # a personal one tells no topic
        level = questions.level(conn, job_id, {**dict(ctx.get("posting") or {}), "title": ctx["title"],
                                               "jd_text": ctx["text"]}, ctx["sections"]) if needs else \
            {"early_career": False, "by": "not asked", "p": None}
    early = bool(level.get("early_career"))
    mode = questions.letter_plan_mode()
    gate_ctx = {"company": ctx["company"], "title": ctx["title"], "sections": ctx["sections"], "notes": ctx["notes"],
                "yc": ctx["yc"], "level": level}
    used: dict[str, list[str]] = {}
    made: dict[str, dict] = {}
    has_letter = any(p["group"] == COVER for p in plans)

    def shared() -> dict:                            # the form's one plan: the letter's and the why answers' (issue 745)
        if "plan" not in made:
            made["plan"] = letter_plan_of(conn, job_id, ctx, mat, early)
        return made["plan"]

    for p in plans:
        f = p["field"]
        if p["state"] == "replaced":
            continue
        if p["group"] != COVER:
            g = (standard_gate(conn, job_id, f, p["classified"], gate_ctx, mat) if standard_of(f)
                 else questions.gate(conn, job_id, f, p["classified"], gate_ctx, mat))
            p["gate"] = g
            if g["state"] in ("manual", "left"):
                p["state"] = "manual"
                continue
            p["state"] = "draft"
            if g.get("kinds"):
                p["kinds"] = list(g["kinds"])
            if g["state"] == "starting_point":
                p["route"] = "personal"
        reader = questions.Reader(conn, job_id, title=ctx["title"], sections=ctx["sections"], text=ctx["text"],
                                  question=None if p["group"] == COVER else f.get("label"))
        asks_ai = bool((p["classified"] or {}).get("names"))
        p.update(topic=None, topics=[], interest=None, working_interest=None, choices={}, plan_on=mode == "on")
        kinds = p["kinds"]
        if p["group"] == COVER and mode != "off":    # the letter's plan, stored beside it (issue 743), followed under on
            p["letter_plan"] = dict(shared())
            p["letter_plan"]["sentence"] = plan_sentence(p["letter_plan"], by_topic)
            p["letter_plan"]["followed"] = mode == "on"
        if p["route"] == "personal":
            pass
        elif p["group"] == COVER and mode == "on" and p["letter_plan"].get("state") == "planned":
            p["topics"] = planned_topics(p["letter_plan"])   # the writer follows the plan (Fable 4.3 and 4.4; issue 744)
            p["interest"] = p["letter_plan"].get("interest")
        elif p["group"] == COVER:
            got = _choose(reader, questions.TOPIC, questions.topic_candidates("fit", topics_all, early_career=early),
                          order, exclude=used.get(COVER, ()), most=COVER_TOPICS)
            p["choices"]["topics"] = got
            p["topics"] = [c["id"] for c in (got or {}).get("picks") or []]
            got = _choose(reader, questions.INTEREST, questions.interest_candidates(None, interests),
                          [i["id"] for i in interests], exclude=used.get("cover_interest", ()))
            p["choices"]["interest"] = got
            p["interest"] = (got or {}).get("winner")
        else:
            sides = [k for k in kinds if k in questions.SIDES]
            passed = (p["gate"].get("interests") or {})
            line = None
            if mode == "on" and (any(k in kinds for k in questions.WHY_LEAD_KINDS) or "company_interest" in sides):
                lp = shared()                        # the why answers take the letter's plan (Fable 4.5; issue 745)
                if "company_interest" in sides:
                    p["why_domain"] = (lp.get("domain") or {}).get("topic")
                if any(k in kinds for k in questions.WHY_LEAD_KINDS):
                    line = questions.why_line(lp, has_letter)
                    p["why"] = {"line": line, "plan": lp.get("state"), "reason": lp.get("reason"),
                                "interest": None, "interest_read": None}
                    if line:
                        p["why"]["interest"], p["why"]["interest_read"] = why_interest(conn, job_id, ctx, lp, line,
                                                                                       interests)
            for side, key in (("company_interest", "interest"), ("working_there", "working_interest")):
                if side not in sides:
                    continue
                got = _choose(reader, questions.INTEREST, questions.interest_candidates(side, interests, passed.get(side) or []),
                              [i["id"] for i in interests])
                p["choices"][key] = got
                p[key] = (got or {}).get("winner")
            if "company_interest" in sides:
                on = mode == "on"
                facts = questions.company_facts(ctx["notes"], ctx["sections"], ctx["yc"],
                                                work=posting_work(conn, ctx) if on else None)
                try:
                    told = questions.company_topic(reader, topics_all, facts, company=ctx["company"], early_career=early,
                                                   tries=questions.COMPANY_TOPIC_TRIES if on else
                                                   questions.COMPANY_TOPIC_BEFORE)
                except questions.FAILED:
                    told = {"topic": None, "choice": None}
                p["choices"]["topic"] = told.get("choice")
                p["topic"] = told.get("topic")
            if line:                                 # the lead's topic and interest (Fable 4.5, steps 2 and 3)
                if "company_interest" in sides:      # one question of both sides: the working part opens on the line
                    p["working_interest"] = p["why"]["interest"]
                    p["topic"] = p["topic"] or line["topic"]
                else:
                    p["interest"], p["topic"] = p["why"]["interest"], line["topic"]
            elif "working_there" in sides and "company_interest" not in sides:
                got = _choose(reader, questions.TOPIC, questions.topic_candidates("working_there", topics_all, early_career=early), order)
                p["choices"]["topic"] = got
                p["topic"] = (got or {}).get("winner")
            for k in kinds:
                if k not in TOPIC_KINDS or k in questions.SIDES or (k == "why_role" and line):
                    continue
                got = _choose(reader, questions.TOPIC, questions.topic_candidates(k, topics_all, asks_ai=asks_ai, early_career=early),
                              order, exclude=used.get(k, ()), most=TOPIC_KINDS[k])
                ids = [c["id"] for c in (got or {}).get("picks") or []]
                if k in ("proud_work", "hard_problem") and p["topic"] is None and ids:
                    p["topic"], p["choices"]["topic"] = ids[0], got
                elif k in ("fit", "why_role") and not p["topics"]:
                    p["topics"], p["choices"]["topics"] = ids, got
                    if k == "why_role" and p["interest"] is None:
                        got = _choose(reader, questions.INTEREST, questions.interest_candidates(None, interests),
                                      [i["id"] for i in interests])
                        p["choices"]["interest"] = got
                        p["interest"] = (got or {}).get("winner")
                used.setdefault(k, []).extend(ids[:1])
        if p["group"] == COVER:
            used.setdefault(COVER, []).extend(p["topics"][:1])
            if p["interest"]:
                used.setdefault("cover_interest", []).append(p["interest"])
        p["allowed_names"] = asks_ai
        p["team"] = bool((p["classified"] or {}).get("who_did_what"))
        p["choice_views"] = {
            "topic": choice_view(p["choices"].get("topic") or p["choices"].get("topics"), by_topic, "name"),
            "interest": choice_view(p["choices"].get("interest"), by_interest, "text")}
    return plans, level


def letter_plan_of(conn: sqlite3.Connection, job_id: int, ctx: dict, mat: dict, early: bool) -> dict:
    """A cover letter's plan under policy.letter_plan report or on (§2.6, The form questions: the letter's plan; issue
    743): the posting's work read or reused and the plan made from it (questions.plan_for_letter), the claim's place
    from policy.letter_claim_place. Under report the letter is written as before and the plan is only stored."""
    from jobagent import questions
    claims = Path(CONFIG) / "claims.yaml"
    posting = {**dict(ctx.get("posting") or {}), "title": ctx["title"], "sections": ctx["sections"]}
    if posting.get("id") is not None:                # the work as stored now: an earlier read this job may have kept it
        posting["work"] = (db.get(conn, "posting", posting["id"]) or {}).get("work") or {}
    return questions.plan_for_letter(conn, job_id, posting, mat, notes=ctx.get("notes"), company=ctx.get("company"),
                                     early_career=early, claim=questions.claim_place(),
                                     employers=questions.project_employers(claims),
                                     research=questions.research_employers(claims))


def posting_work(conn: sqlite3.Connection, ctx: dict) -> dict:
    """The posting's stored read of its work (posting.work), what the form's plan left there; {} with none. A read that
    failed was kept nowhere, so it is never asked again here (rule 8)."""
    pid = (ctx.get("posting") or {}).get("id")
    return ((db.get(conn, "posting", pid) or {}).get("work") or {}) if pid is not None else {}


def why_interest(conn: sqlite3.Connection, job_id: int, ctx: dict, lp: dict, line: dict,
                 interests: list[dict]) -> tuple[str | None, dict | None]:
    """A working_there or why_role answer's interest (Fable 4.5, step 2): every interest that is on, the first that
    interest_meets_work passes for its line. On the letter's lead line the plan has asked it already; on the second
    line it is asked here (questions.interest_for). (interest or None, the read)."""
    from jobagent import questions
    if line["of"] == "lead":
        read = lp.get("interest_read")
        return lp.get("interest"), read
    reader = questions.Reader(conn, job_id, title=ctx["title"], sections=ctx["sections"])
    reader.company = questions.jev_gate.clean(ctx.get("company"))
    a = questions._Asker(conn, job_id)
    read = questions.interest_for(a, reader, line, interests)
    read["llm_call_ids"] = reader.calls + a.calls
    return read["interest"], read


def planned_topics(lp: dict) -> list[str]:
    """The topics a planned letter tells, in the plan's order: the lead's, the second's, the background's and the
    domain line's, each once (Fable 4.3)."""
    return list(dict.fromkeys(t for t in (lp.get("lead_topic"), lp.get("second_topic"), lp.get("background"),
                                          (lp.get("domain") or {}).get("topic")) if t))


PLAN_LINE_WORDS = 8                                  # the words of a line the plan's sentence quotes


def _line_head(text: str) -> str:
    words = (text or "").split()
    head = " ".join(words[:PLAN_LINE_WORDS]).rstrip(".,;:")
    return head + ("..." if len(words) > PLAN_LINE_WORDS else "")


def plan_sentence(lp: dict, by_topic: dict) -> str:
    """The plan in one sentence, as Proof prints it under the letter (Fable 4.3): the lead line's first words and its
    topic's name, then the second's; with no plan, its mark."""
    if lp.get("state") != "planned":
        return f"{lp.get('mark') or questions_mod().NO_MATCH}."
    name = lambda t: (by_topic.get(t) or {}).get("name") or t   # noqa: E731
    said = f'Led with "{_line_head(lp["lead"]["text"])}" ({name(lp["lead_topic"])})'
    if lp.get("second"):
        said += f', then "{_line_head(lp["second"]["text"])}" ({name(lp["second_topic"])})'
    return said + "."


def questions_mod():
    from jobagent import questions
    return questions


def told_topics(plan: dict, mat: dict) -> list[str]:
    """The topics a plan's brief names: its topic, its topics, or for an experience summary the summary's that are on."""
    if "experience_summary" in plan["kinds"]:
        on = {t["id"] for t in mat["topics"] if t.get("enabled", True) is not False}
        return [t for t in SUMMARY_TOPICS if t in on]
    return [plan["topic"]] if plan.get("topic") else list(plan.get("topics") or [])


def brief(plan: dict, mat: dict) -> str:
    """One question's brief, as tailor.answer_questions writes it for wording t (Fable 5.2 and 10.5)."""
    f, kinds = plan["field"], plan["kinds"]
    if plan["group"] == COVER:
        lines = [f"key: {f['name']}", "kind: the cover letter", "route: job", "asks: nothing in particular"]
    else:
        lines = [f"key: {f['name']}", f"kind: a written question, {'required' if f['required'] else 'optional'}",
                 f"route: {plan['route']}", f"asks: {', '.join(kinds) if kinds else 'nothing in particular'}",
                 f"label: {json.dumps(f['label'], ensure_ascii=False)}"]
        if f.get("description"):
            lines.append(f"description: {json.dumps(f['description'][:1500], ensure_ascii=False)}")
    lines.append(f"length: {limit_words(topic_limit(f, plan))}")
    if plan["group"] == COVER and plan.get("plan_on"):   # wording p: the letter's plan (Fable 4.3 and 4.4; issue 744)
        lines += plan_brief(plan)
    elif plan["route"] != "personal":
        lines += why_brief(plan)
        if any(k in kinds for k in ("proud_work", "hard_problem", "company_interest", "working_there")) \
                or (plan.get("why") or {}).get("line"):
            lines.append(f"topic: {plan['topic'] or 'none'}")
        elif plan.get("topics") or "experience_summary" in kinds:
            lines.append(f"topics: {', '.join(told_topics(plan, mat)) or 'none'}")
        if plan.get("interest"):
            lines.append(f"interest: {plan['interest']}")
        if plan.get("working_interest"):
            lines.append(f"working_interest: {plan['working_interest']}")
    lines.append("names: tools and models may be named" if plan.get("allowed_names")
                 else "names: no tool or model names beyond each topic's names")
    lines.append(f"figures: at most {figures_allowed(plan)}")
    lines.append("team: the question asks who did what" if plan.get("team") else "team: say only what he did")
    return "\n".join(lines)


def why_brief(plan: dict) -> list[str]:
    """A why answer's plan lines under policy.letter_plan on (Fable 4.4 and 4.5; issue 745): a working_there or why_role
    question's `lead:`, its line by key with the text quoted, or none; a company_interest question's `domain:`, the
    field's topic from the form's plan, or none. Nothing under off or report."""
    out = []
    if "why" in plan:
        line = plan["why"].get("line")
        out.append(f"lead: {line['key']} {json.dumps(line['text'], ensure_ascii=False)}" if line else "lead: none")
    if "why_domain" in plan:
        out.append(f"domain: {plan['why_domain'] or 'none'}")
    return out


def plan_brief(plan: dict) -> list[str]:
    """A letter's plan lines in wording p's brief (Fable 4.3): the lead and second lines by key with their text
    quoted, their topics, the background, domain, interest and closing, each an id or none, and the claim's place. A
    letter with no plan reads `lead: none`, with the topics and the interest chosen as wording t's and no closing."""
    lp = plan.get("letter_plan") or {}
    quoted = lambda line: f"{line['key']} {json.dumps(line['text'], ensure_ascii=False)}" if line else "none"   # noqa: E731
    if lp.get("state") != "planned":
        return ["lead: none", f"topics: {', '.join(plan.get('topics') or []) or 'none'}",
                f"interest: {plan.get('interest') or 'none'}", "closing: none"]
    return [f"lead: {quoted(lp['lead'])}", f"lead_topic: {lp['lead_topic']}", f"second: {quoted(lp.get('second'))}",
            f"second_topic: {lp.get('second_topic') or 'none'}", f"background: {lp.get('background') or 'none'}",
            f"domain: {(lp.get('domain') or {}).get('topic') or 'none'}", f"interest: {lp.get('interest') or 'none'}",
            f"closing: {lp.get('closing') or 'none'}", f"claim: {lp.get('claim') or 'second'}"]


def sent_sections(plans: list[dict], ctx: dict) -> dict:
    """The four sections the call sends (Fable 7 and 10.8): Working there only when a question asks working_there or
    the form has a letter, else "not sent". With YC's standard question among them, YC's description under About the
    company; with it alone, every other section "not sent" (Fable 10.2)."""
    working = any("working_there" in p["kinds"] or p["group"] == COVER for p in plans)
    out = {k: (section_text(ctx, k) if k != "working_there" or working else NOT_SENT) for k in SENT_SECTIONS}
    standard = [p for p in plans if p["group"] != COVER and standard_of(p["field"])]
    if standard and (ctx.get("yc") or "").strip():   # YC's standard question: YC's description under About the company
        yc = YC_ABOUT.format(description=" ".join(ctx["yc"].split()))
        out["about_company"] = yc if out["about_company"] == NO_SECTION else f"{out['about_company']}\n\n{yc}"
    if standard and len(standard) == len(plans):     # the call holds that question alone (Fable 10.2)
        out.update({k: NOT_SENT for k in SENT_SECTIONS if k != "about_company"})
    return out


def topics_fields(plans: list[dict], ctx: dict, mat: dict, sent: list[dict], revision: str, note: str | None) -> dict:
    """tailor_answer.md wording t's fields, and nothing else: never the ledger, the printed page, the story bank, the
    whole posting, candidate.md or a profile value (Fable 5.2)."""
    from jobagent import research
    return {"topics": topics_field(sent), "interests": interests_field(mat), "closings": closings_field(mat),
            "rewrites": rewrites_field(mat), "voice": voice_field(mat), "company": ctx["company"] or "the company",
            "title": ctx["title"], **sent_sections(plans, ctx),
            "company_notes": research.writer_notes(ctx["research"]),
            "questions": "\n\n".join(brief(p, mat) for p in plans), "revision": revision, "note": note_field(note)}


# ------------------------------------------------------------- Python's checks: facts and structure (Fable 7.2)

SOURCE_KEYS = ("text", "topics", "beat", "company", "interest", "section")   # a sentence as a draft keeps it
PLAN_KEYS = ("line", "closing")                      # wording p's two keys, kept only where the writer set them (issue 744)


def source_of(part: dict) -> dict:
    """One sentence as a draft keeps it: its text and entry, wording p's `line` and `closing` only where set."""
    return {**{k: part.get(k) for k in SOURCE_KEYS}, **{k: part[k] for k in PLAN_KEYS if part.get(k) is not None}}


def topic_parts(answer: dict) -> tuple[list[dict], list[str]]:
    """The answer's sentences, split paragraph by paragraph as stories.split splits, matched in order to its
    `sentences` list: each {text, topics, beat, company, interest, section, paragraph}; and the match's failures."""
    said = [(n, x) for n, para in enumerate(paragraphs(answer.get("text") or "")) for x in stories.split(para)]
    listed = answer.get("sentences") or []
    parts, fails = [], []
    for i, (n, x) in enumerate(said):
        if i < len(listed):
            e = listed[i]
            parts.append({"text": x, "topics": list(e.get("topics") or []), "beat": e.get("beat"),
                          "company": list(e.get("company") or []), "interest": e.get("interest"),
                          "section": e.get("section"), "line": e.get("line"), "closing": e.get("closing"),
                          "paragraph": n})
        else:
            fails.append(f"sentence {i + 1} ('{x}') has no entry in sentences")
    if len(listed) > len(said):
        fails.append(f"sentences lists {len(listed)} entries for the text's {len(said)} sentences")
    return parts, fails


def _masked(text: str, names) -> str:
    for name in names:
        if name:
            text = re.sub(re.escape(name), " ", text, flags=re.I)
    return text


def figure_hits(sentence: str, allowed: list[str]) -> tuple[int, str]:
    """(how many of `allowed`'s figures the sentence says, written as they are, longest first; the sentence with them,
    and every count of years or papers, taken out)."""
    n, rest = 0, NOT_TOLD.sub(" ", sentence)
    for fig in sorted(allowed, key=len, reverse=True):
        pat = re.compile(r"(?<![\w.])" + r"\s+".join(map(re.escape, fig.split())) + r"(?![\w])", re.I)
        rest, k = pat.subn(" ", rest)
        n += k
    return n, rest


def topics_mod():
    """jobagent.topics, read on use: its number check is the topics loader's (Marlpit, Z3 and B2B are names)."""
    from jobagent import topics
    return topics


def tech_in(sentence: str, terms: list[str]) -> list[str]:
    """The technologies of `terms` a sentence names, longest first, each once."""
    out, bare = [], sentence
    for term in terms:
        if ledger.tech_pattern(term).search(bare):
            out.append(term)
            bare = ledger.tech_pattern(term).sub(" ", bare)
    return out


def check_topics_answer(plan: dict, answer: dict | None, *, mat: dict, sent: list[dict], ctx: dict, corpus: Corpus,
                        reader: ledger.Reading | None = None, full: str | None = None) -> list[str]:
    """Every check Python makes of one topics draft, each a fact code can settle, its failures in plain words, [] when
    it passes (Fable 7.2 with 10.7): 1, the sentence list matches the text and every topic, note, interest, beat and
    section it names exists; 2, a sentence citing topics held to rule 5 through those topics' projects
    (ledger.check_generated, answer facts and derived figures counting, the Jobigent ban), its figures within the
    topics' `figures`, its technologies within their `names`, and `names_when_asked` where the brief allows; 3, a
    sentence citing nothing names no number, no technology and no name the sections, the notes and the ledger lack; 4, a
    company sentence's names and numbers in a note it cites or in the sections, no eight words copied from a quote or
    the posting; 5, what each kind must do; 6, the figure count; 8, rule 4's tells and every length limit. A voice rule
    fails nothing here: the readers judge them. An empty answer is no failure: it is his to answer."""
    f = plan["field"]
    text = draft_text(answer or {})
    parts, fails = topic_parts(answer or {})
    sent_ids = {t["id"]: t for t in sent}
    notes = {n["id"]: n for n in ctx["notes"]}
    interests = {i["id"] for i in mat["interests"] if i.get("enabled", True) is not False}
    projects = {p["id"]: p for p in corpus.ledger["projects"]}
    masked = (ctx["company"], ctx["title"])
    every = every_tech(corpus)
    sections = " ".join(section_text(ctx, k) for k in SENT_SECTIONS)
    quotes = " ".join(n.get("quote") or "" for n in ctx["notes"])
    known = " ".join([sections, quotes, ctx["company"] or "", ctx["title"] or "",
                      ledger.known_names(list(projects.values()), corpus.ledger, True)]).lower()
    for p in parts:
        x = p["text"]
        if bad := [t for t in p["topics"] if t not in sent_ids]:
            fails.append(f"'{x}' cites {', '.join(bad)}, no topic sent")
        if bad := [n for n in p["company"] if n not in notes]:
            fails.append(f"'{x}' cites the note {', '.join(bad)}, which the notes don't hold")
        if p["interest"] is not None and p["interest"] not in interests:
            fails.append(f"'{x}' states the interest {p['interest']}, which isn't one of his")
        if p["beat"] is not None and p["beat"] not in BEATS:
            fails.append(f"'{x}' tells the beat {p['beat']!r}, not one of {', '.join(BEATS)}")
        if p["section"] is not None and p["section"] not in SENT_SECTIONS:
            fails.append(f"'{x}' rests on the section {p['section']!r}, not one of {', '.join(SENT_SECTIONS)}")
        told = [sent_ids[t] for t in p["topics"] if t in sent_ids]
        bare = _masked(x, masked)
        if told:
            backers = [projects[pid] for t in told for pid in t.get("projects") or [] if pid in projects]
            fails += [e.split(": ", 1)[-1] for e in ledger.check_generated(
                f["name"], x, backers, ledger=corpus.ledger, inventory=corpus.inventory, waivable=corpus.waivable,
                known_extra=" ".join([*masked, SELF, *(n for t in told for n in [*(t.get("names") or []),
                                                                              *(t.get("names_when_asked") or [])])]),
                reader=reader, answer=True)]
            allowed = [g for t in told for g in t.get("figures") or []]
            names_known = ledger.known_names(backers, corpus.ledger, True)
            n, rest = figure_hits(bare, allowed)
            nums = topics_mod()._numbers(rest, names_known)
            within = {v for g in allowed for v in topics_mod()._numbers(g, names_known)}
            p["figures"] = n + sum(1 for v in nums if v in within)
            if left := [v for v in nums if v not in within]:
                fails.append(f"'{x}' holds '{left[0]}', which is none of {', '.join(t['id'] for t in told)}'s figures")
            names = {nm.lower() for t in told for nm in [*(t.get("names") or []),
                                                          *((t.get("names_when_asked") or []) if plan.get("allowed_names") else [])]}
            names |= {term.lower() for t in told for term in tech_in(" ".join((t.get("beats") or {}).values()), every)}
            fails += [f"'{x}' names {term}, which isn't among {', '.join(t['id'] for t in told)}'s names"
                      for term in tech_in(bare, every) if term.lower() not in names]
        else:
            p["figures"] = 0                         # a count of years or papers is no figure, but still a number of his
            if left := topics_mod()._numbers(bare, known):
                fails.append(f"'{x}' holds the number {left[0]} and cites no topic")
            cited = [notes[i] for i in p["company"] if i in notes]
            if cited:
                from jobagent import research
                held = research.company_unheld(x, cited, sections, ctx["company"] or "")
                fails += [f"'{x}' says {h}, which neither the notes it cites nor the job description hold"
                          for h in held if re.fullmatch(r"[\d.,%x+]+", h)]
            fails += [f"'{x}' names {term}, which the job description and the notes don't, and cites no topic"
                      for term in tech_in(bare, every) if not ledger.tech_pattern(term).search(f"{sections} {quotes}")]
    uncited = " ".join(p["text"] for p in parts if not p["topics"])
    if uncited:
        fails += [f"names {nm}, which neither the job description, the notes nor the ledger holds"
                  for nm in unknown_names(uncited, known, reader)]
    if text and (copied := echoed(text, f"{ctx['text']} {quotes}")):
        fails.append(f"copies {ECHO_WORDS} words in a row from the job description or a note ('{copied}')")
    fails += kind_failures(plan, parts, ctx, mat)
    fails += figure_count_failures(plan, parts)
    if text:
        fails += [f"{h['rule']} ('{h['token']}')" for h in
                  ai_tells.check_ai_tells([{"where": f["name"], "text": text, "kind": "answer"}], kind="answer")["hard"]]
    limit = checked_limit(topic_limit(f, plan), f)   # a letter's target with its leeway (issue 1061)
    size = {**length_of(full if full and limit["stated"] else text), "sentences": sentence_count(text)}
    fails += over_limit(size, limit)
    if f["group"] == COVER:
        for unit, cap in limit_caps(limit).items():
            if unit != "sentences" and cap.get("min") and size[unit] < cap["min"]:
                fails.append(f"{size[unit]} {unit}, under the cover letter's {cap['min']}")
    return list(dict.fromkeys(fails))


def kind_failures(plan: dict, parts: list[dict], ctx: dict, mat: dict) -> list[str]:
    """What each kind must do (Fable 7.2, item 5, with 10.7), in plain words."""
    kinds, fails = plan["kinds"], []
    if not parts:
        return []
    first = parts[0]
    notes = {n["id"]: n for n in ctx["notes"]}
    kind_of_notes = lambda p: {notes[i]["kind"] for i in p["company"] if i in notes}   # noqa: E731
    cited = {t for p in parts for t in p["topics"]}
    if plan.get("plan_on"):                          # wording p: the plan's checks (Fable 4.6; issue 744)
        fails += check_plan(plan, parts, ctx=ctx)
        if plan["group"] == COVER:
            return fails
    if plan["group"] == COVER:
        if plan.get("interest") and first["interest"] != plan["interest"]:
            fails.append(f"the letter's first sentence doesn't state the interest {plan['interest']}")
        opening = parts[:2]
        if ctx["notes"] and not any(kind_of_notes(p) & {"product"} for p in opening):
            fails.append("neither of the letter's first two sentences cites a product note")
        if not ctx["notes"] and not any(p["section"] == "about_company" for p in opening):
            fails.append("neither of the letter's first two sentences rests on About the company")
        if extra := sorted(cited - set(plan.get("topics") or [])):
            fails.append(f"the letter tells {', '.join(extra)}, which its brief doesn't name")
        if len(cited) > COVER_TOPICS:
            fails.append(f"the letter tells {len(cited)} topics, more than {COVER_TOPICS}")
        return fails
    if plan["route"] == "personal":
        from jobagent.agents import apply
        if len(parts) > apply.STARTING_SENTENCES:
            fails.append(f"a starting point of {len(parts)} sentences, over {apply.STARTING_SENTENCES}")
        return fails
    sides = [k for k in kinds if k in ("company_interest", "working_there")]
    if sides:
        company_part = parts if sides == ["company_interest"] else []
        working_part = parts if sides == ["working_there"] else []
        if len(sides) == 2:                          # the company part first, until the working interest opens its part
            cut = next((i for i, p in enumerate(parts) if i and p["interest"] == plan.get("working_interest")), len(parts))
            company_part, working_part = parts[:cut], parts[cut:]
        if company_part:
            if plan.get("interest") and company_part[0]["interest"] != plan["interest"]:
                fails.append(f"the first sentence doesn't state the interest {plan['interest']}")
            opening = company_part[:2]
            on = bool(plan.get("plan_on"))           # wording p: About the role may say what this team builds (Fable 4.4)
            sources = ("about_company", "about_role") if on else ("about_company",)
            if ctx["notes"] and not any(kind_of_notes(p) & set(COMPANY_NOTE_KINDS) or (on and p["section"] in sources)
                                        for p in opening):
                fails.append("neither of the first two sentences cites a product or company note")
            if not ctx["notes"] and not any(p["section"] in sources for p in opening):
                fails.append("neither of the first two sentences rests on About the company" + (" or About the role"
                                                                                                if on else ""))
            if any("working_there" in kind_of_notes(p) for p in company_part):
                fails.append("a sentence about the company cites a working_there note")
            if any(p["section"] not in (None, *sources) for p in company_part):
                fails.append("a sentence about the company rests on a section other than About the company"
                             + (" or About the role" if on else ""))
            topical = [p for p in company_part if p["topics"]]
            allowed = {t for t in (plan.get("topic"), plan.get("why_domain") if on else None) if t}
            if {t for p in topical for t in p["topics"]} - allowed:
                fails.append("it tells a topic its brief doesn't name")
            if len(topical) > 2:
                fails.append(f"it tells its topic in {len(topical)} sentences, more than 2")
        if working_part and not plan.get("plan_on"):   # under on, checks 9 and 10 read it (Fable 4.6; issue 745)
            key = "working_interest" if len(sides) == 2 else "interest"
            if plan.get(key) and working_part[0]["interest"] != plan[key]:
                fails.append(f"the working-there part doesn't open with the interest {plan[key]}")
            opening = working_part[:2]
            if not any("working_there" in kind_of_notes(p) or p["section"] == "working_there" for p in opening):
                fails.append("neither of its first two sentences on working there cites a working_there note or the "
                             "Working there section")
            if sum(1 for p in working_part if kind_of_notes(p) - {"working_there"}) > 1:
                fails.append("more than one sentence on working there cites a note of another kind")
    if any(k in kinds for k in ("proud_work", "hard_problem")) and plan.get("topic"):
        if cited - {plan["topic"]}:
            fails.append(f"it tells {', '.join(sorted(cited - {plan['topic']}))}, not only {plan['topic']}")
        beats = [p["beat"] for p in parts if plan["topic"] in p["topics"] and p["beat"] in BEATS]
        caps = limit_caps(topic_limit(plan["field"], plan)).get("sentences") or {}
        if beats and beats[0] not in ("what", "why") and not caps.get("max", 99) <= 2:
            fails.append(f"its story opens on the {beats[0]} beat, not what or why")
        if any(BEATS.index(b) < BEATS.index(a) for a, b in zip(beats, beats[1:])):
            fails.append("its beats go backward")
    if any(k in kinds for k in ("fit", "why_role")) and plan.get("topics"):
        if extra := sorted(cited - set(plan["topics"]) - ({plan["topic"]} if plan.get("topic") else set())):
            fails.append(f"it tells {', '.join(extra)}, which its brief doesn't name")
    if "experience_summary" in kinds:
        if missing := [t for t in told_topics(plan, mat) if t not in cited]:
            fails.append(f"the summary leaves out {', '.join(missing)}")
    return fails


def figure_count_failures(plan: dict, parts: list[dict]) -> list[str]:
    """The figure count (Fable 6.3): a letter 2 in all and 1 in a paragraph, every other answer its kind's allowance."""
    total = sum(p.get("figures", 0) for p in parts)
    allowed = figures_allowed(plan)
    fails = []
    if total > allowed:
        fails.append(f"{total} figures, over the {allowed} {'the letter' if plan['group'] == COVER else 'it'} may hold")
    if plan["group"] == COVER:
        per: Counter = Counter()
        for p in parts:
            per[p["paragraph"]] += p.get("figures", 0)
        if any(n > COVER_FIGURES[1] for n in per.values()):
            fails.append(f"a paragraph with more than {COVER_FIGURES[1]} figure")
    return fails


# ------------------------------------------------------------- the plan's checks (Fable 4.6; issue 744)
#
# §2.6, The form questions: the letter's checks. Under policy.letter_plan on the writer is sent wording p and follows
# the letter's plan; Python checks that it did, checks 1 to 8 of Fable's 4.6, each failure in plain words for the one
# rewrite. Checks 9 and 10, the why answers', are the next build's.

GENERAL_PHRASES = ("similar challenges", "another domain")   # a closing in its general form: never without its plan's closing
CLOSING_OWN_AT = 0.80                                # a closing sentence this share of whose words are the closing's own fails
ALIKE_AT = 0.80                                      # a sentence this share of whose words stand in a letter to another company
PARAGRAPH_SENTENCES = {"opening": (1, 3), "claim": (1, 3), "proof": (3, 5), "second": (2, 4)}   # check 8
OPENING_SECTIONS = ("responsibilities", "about_role")   # what a letter's first sentence may rest on


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", (text or "").replace("’", "'").casefold())


def share_of(a: str, b: str) -> float:
    """The share of `a`'s words that stand in `b`, 0 for a sentence of no words."""
    wa, wb = _words(a), set(_words(b))
    return sum(1 for w in wa if w in wb) / len(wa) if wa else 0.0


def letter_layout(lp: dict) -> list[str]:
    """A planned letter's paragraphs in order (Fable 4.4, The order): opening, claim, proof and second under `second`;
    opening, proof, second and claim under `last`; no claim paragraph with no closing, and no second-line paragraph
    with no second line."""
    out = ["opening", "proof"] + (["second"] if lp.get("second") else [])
    if lp.get("closing") and lp.get("claim", "second") == "second":
        out.insert(1, "claim")
    elif lp.get("closing"):
        out.append("claim")
    return out


def other_letters(conn: sqlite3.Connection, application_id: int | None, company: str | None) -> list[dict]:
    """Check 7's material: each sentence of his stored cover letters to other companies that cites no topic or says a
    closing, {company, text}."""
    from jobagent.ats import greenhouse_form as gh
    rows = conn.execute(
        "SELECT a.form_drafts AS form_drafts, c.name AS company FROM application a JOIN posting p ON p.id = a.posting_id "
        "LEFT JOIN company c ON c.id = p.company_id WHERE a.id IS NOT ?", (application_id,)).fetchall()
    out = []
    for r in rows:
        if gh.normal(r["company"] or "") == gh.normal(company or ""):
            continue
        stored = json.loads(r["form_drafts"]) if r["form_drafts"] else {}
        for d in (stored.get("fields") or {}).values():
            if (d or {}).get("group") != COVER or d.get("state") not in (None, "drafted") or not d.get("text"):
                continue
            out += [{"company": r["company"], "text": x["text"]} for x in d.get("sources") or []
                    if x.get("text") and (not x.get("topics") or x.get("closing"))]
    return out


def _interchangeable(parts: list[dict], ctx: dict) -> list[str]:
    """Check 7: a sentence that cites no topic, or says a closing, that 80% of whose words stand in a sentence of his
    letter to another company, each company's name aside."""
    fails = []
    for p in parts:
        if p["topics"] and not p.get("closing"):
            continue
        mine = _masked(p["text"], (ctx.get("company"),))
        for o in ctx.get("other_letters") or []:
            if share_of(mine, _masked(o["text"], (o.get("company"),))) >= ALIKE_AT:
                fails.append(f"'{p['text']}' could go to any company: {round(ALIKE_AT * 100)}% of its words are in "
                             f"your letter to {o.get('company') or 'another company'}. Say which part of this job it means")
                break
    return fails


def _closing_failures(lp: dict, parts: list[dict], closings: dict, text: str) -> list[str]:
    """Check 6: the brief's closing, said at most once, about the lead line and its topic, never in its general form;
    with no closing, no sentence says one and the general phrases fail the letter."""
    fails = []
    said = [p for p in parts if p.get("closing")]
    if not lp.get("closing"):
        fails += [f"'{p['text']}' says the closing {p['closing']}, and the brief has none" for p in said]
        fails += [f'the letter says "{w}", and its brief has no closing' for w in GENERAL_PHRASES if w in text.casefold()]
        return fails
    if len(said) > 1:
        fails.append(f"{len(said)} sentences say a closing, more than one")
    for p in said:
        if p["closing"] != lp["closing"]:
            fails.append(f"'{p['text']}' says the closing {p['closing']}, not the brief's {lp['closing']}")
            continue
        if p.get("line") != lp["lead"]["key"] or lp["lead_topic"] not in p["topics"]:
            fails.append(f"'{p['text']}' says the closing without the lead line {lp['lead']['key']} and its topic "
                         f"{lp['lead_topic']}: say it about this work")
        if share_of(p["text"], closings.get(p["closing"], "")) >= CLOSING_OWN_AT:
            fails.append(f"'{p['text']}' is the closing in its general form: name the challenge and the part of this job "
                         f"where it comes up")
    return fails


WHY_KINDS = ("company_interest", "working_there", "why_role")   # the why answers checks 9 and 10 read (Fable 4.6)


def why_failures(plan: dict, parts: list[dict]) -> list[str]:
    """Checks 9 and 10 of Fable's 4.6 (issue 745), on a why answer written under policy.letter_plan on. 9: where the
    brief has a `topic:` line naming a topic, a sentence cites it; at most one sentence rests on the job description or
    a note while citing no topic and no interest. 10: a why_role or working_there answer with a lead line has that line
    on sentence 1 or 2; a question of both company sides opens on the company, so 10 is not asked of it."""
    kinds = plan.get("kinds") or []
    if plan.get("route") == "personal" or not parts or not any(k in kinds for k in WHY_KINDS):
        return []
    fails = []
    if plan.get("topic") and not any(plan["topic"] in p["topics"] for p in parts):
        fails.append(f"no sentence tells the topic {plan['topic']}: show the work with it")
    bare = [p for p in parts if (p.get("section") or p.get("company")) and not p["topics"] and not p.get("interest")]
    if len(bare) > 1:
        fails.append(f"{len(bare)} sentences only say what the job description or the notes say, more than one: give the "
                     f"rest to his reason and his work")
    line = (plan.get("why") or {}).get("line")
    both = all(k in kinds for k in questions_mod().SIDES)
    if line and not both and not any(p.get("line") == line["key"] for p in parts[:2]):
        fails.append(f"neither of the first two sentences is about the line {line['key']}: open with that part of the "
                     f"job, said in plain words")
    return fails


def check_plan(plan: dict, parts: list[dict], *, ctx: dict) -> list[str]:
    """Python's checks of a section written under policy.letter_plan on (Fable 4.6, checks 1 to 8; issue 744), each
    failure in plain words for the rewrite. A letter with a plan: 1, its first sentence is the lead line's work, resting
    on Responsibilities or About the role and citing no note; 2, sentence 1 or 2 ties him to it, by the plan's interest
    or the lead topic; 3, the claim paragraph where the brief puts it, citing only the lead topic, or with no closing the
    opening's last sentence citing it; 4, the proof citing only the lead topic, the second-line paragraph opening on the
    second line and citing only the second, background and domain topics; 5, no topic the plan lacks; 6, the closing;
    7, nothing interchangeable with a letter to another company; 8, each paragraph's sentences (the length and the
    figures are check_topics_answer's). A letter with no plan: its first sentence on the role's work, only the topics on
    its brief, no closing, and 7. Any other answer: no sentence says a closing and neither general phrase."""
    text = " ".join(p["text"] for p in parts)
    if plan["group"] != COVER:
        fails = [f"'{p['text']}' says a closing, which only a cover letter may" for p in parts if p.get("closing")]
        return fails + [f'it says "{w}", which no answer but a cover letter\'s closing may' for w in GENERAL_PHRASES
                        if w in text.casefold()] + why_failures(plan, parts)
    if not parts:
        return []
    lp = plan.get("letter_plan") or {}
    closings = {c["id"]: c.get("text") or "" for c in ctx.get("closings") or []}
    first, fails = parts[0], []
    if first.get("section") not in OPENING_SECTIONS:
        fails.append("the letter's first sentence doesn't rest on Responsibilities or About the role: open with the work "
                     "of the role")
    if first["company"]:
        fails.append("the letter's first sentence cites a company note: open with the work of the role, not the company")
    if lp.get("state") != "planned":
        if extra := sorted({t for p in parts for t in p["topics"]} - set(plan.get("topics") or [])):
            fails.append(f"the letter tells {', '.join(extra)}, which its brief doesn't name")
        if plan.get("interest") and not any(p.get("interest") == plan["interest"] for p in parts[:2]):
            fails.append(f"neither of the letter's first two sentences states the interest {plan['interest']}")
        return fails + _closing_failures({}, parts, closings, text) + _interchangeable(parts, ctx)
    lead, lead_t = lp["lead"], lp["lead_topic"]
    second = lp.get("second")
    if first.get("line") != lead["key"]:
        fails.append(f"the letter's first sentence isn't about the lead line {lead['key']}: open with that work, said "
                     f"in your own words")
    tie = lambda p: (lp.get("interest") and p.get("interest") == lp["interest"]) or lead_t in p["topics"]   # noqa: E731
    if not any(tie(p) for p in parts[:2]):
        by = f"the interest {lp['interest']} or " if lp.get("interest") else ""
        fails.append(f"neither of the first two sentences ties him to the work by {by}the lead topic {lead_t}")
    paras: list[list[dict]] = []
    for p in parts:
        if not paras or paras[-1][0]["paragraph"] != p["paragraph"]:
            paras.append([])
        paras[-1].append(p)
    layout = letter_layout(lp)
    if len(paras) != len(layout):
        fails.append(f"the letter has {len(paras)} paragraphs, and its plan asks {len(layout)}: {', '.join(layout)}")
    else:
        named = dict(zip(layout, paras))
        for p in named.get("claim", []):
            if set(p["topics"]) != {lead_t}:
                fails.append(f"'{p['text']}' in the claim paragraph cites {', '.join(p['topics']) or 'no topic'}, not "
                             f"the lead topic {lead_t} alone")
        if "claim" not in named and lead_t not in named["opening"][-1]["topics"]:
            fails.append(f"the opening's last sentence doesn't say what he would bring from the lead topic {lead_t}")
        side = {t for t in (lp.get("second_topic"), lp.get("background"), (lp.get("domain") or {}).get("topic")) if t}
        extra_side = {lp.get("background"), (lp.get("domain") or {}).get("topic")} - {None}
        if extra := sorted({t for p in named["proof"] for t in p["topics"]} - {lead_t}
                           - (extra_side if not second else set())):   # with no second line, they end the proof
            fails.append(f"the proof tells {', '.join(extra)}, not only the lead topic {lead_t}")
        if not any(lead_t in p["topics"] for p in named["proof"]):
            fails.append(f"the proof doesn't tell the lead topic {lead_t}")
        if "second" in named:
            if named["second"][0].get("line") != second["key"]:
                fails.append(f"the second-line paragraph doesn't open on the line {second['key']}: name that part of "
                             f"the job first")
            if extra := sorted({t for p in named["second"] for t in p["topics"]} - side):
                fails.append(f"the second-line paragraph tells {', '.join(extra)}, which its plan doesn't put there")
        for name_, group in named.items():
            low, high = PARAGRAPH_SENTENCES[name_]
            n = len(group)
            if name_ == "opening" and "claim" not in named:
                n -= 1                               # the claim's one sentence ends the opening
            if name_ == "second":
                n -= sum(1 for p in group if set(p["topics"]) and set(p["topics"]) <= extra_side)
            if name_ == "proof" and not second:
                n -= sum(1 for p in group if set(p["topics"]) and set(p["topics"]) <= extra_side)
            if not low <= n <= high:
                fails.append(f"the {name_ if name_ != 'second' else 'second-line'} paragraph has {n} sentences, not "
                             f"{low} to {high}")
    if extra := sorted({t for p in parts for t in p["topics"]} - set(planned_topics(lp))):
        fails.append(f"the letter tells {', '.join(extra)}, which its plan doesn't name")
    fams = lp.get("families") or {}
    told_jobigent = {t for p in parts for t in p["topics"] if fams.get(t) == questions_mod().JOBIGENT}
    if len(told_jobigent) > max(1, sum(1 for f in fams.values() if f == questions_mod().JOBIGENT)):
        fails.append(f"the letter tells {len(told_jobigent)} Jobigent topics, more than one")
    if bad := sorted({p["line"] for p in parts if p.get("line")} - {lead["key"], *([second["key"]] if second else [])}):
        fails.append(f"a sentence speaks to the line {', '.join(bad)}, which its brief doesn't name")
    return fails + _closing_failures(lp, parts, closings, text) + _interchangeable(parts, ctx)


def form_failures(drafts: dict, order: list[str]) -> dict[str, list[str]]:
    """Across the form (Fable 7.2, item 7): no sentence twice, and no topic told in more than two sentences in two
    answers; each a failure of the later draft, by its key."""
    seen: dict[str, str] = {}
    full: dict[str, str] = {}
    out: dict[str, list[str]] = {}
    for key in order:
        d = drafts.get(key) or {}
        if d.get("state") != "drafted":
            continue
        told = Counter(t for s in d.get("sources") or [] for t in s.get("topics") or [])
        for s in d.get("sources") or []:
            flat = stories.flat(s["text"]).casefold()
            if flat in seen and seen[flat] != key:
                out.setdefault(key, []).append(f"'{s['text']}' is a sentence of {seen[flat]} too")
            seen.setdefault(flat, key)
        for t, n in told.items():
            if n > 2:
                if t in full and full[t] != key:
                    out.setdefault(key, []).append(f"tells {t} in {n} sentences, and {full[t]} tells it in full too")
                full.setdefault(t, key)
    return out


# ------------------------------------------------------------- the job's topics path

MARK_KEYS = ("state", "reason", "mark", "lacks", "withdrawn", "asks_link", "topic", "interest", "research", "notes",
             "standard", "marked", "voice_rule", "voice_notes")                          # §2.6's writer's marks: the form view passes them on as they are


def manual_draft(plan: dict, ctx: dict, reason: str | None = None) -> dict:
    """A question left to him: no text, the card's reason, never a failure (Fable step 4)."""
    f, g = plan["field"], plan.get("gate") or {}
    code = reason or g.get("reason")
    return {"label": f["label"], "group": f["group"], "text": None, "body": "", "words": 0, "characters": 0,
            "sentences": 0, "passed": True, "failures": [], "state": "manual", "reason": code,
            "sentence": g.get("sentence") if code == g.get("reason") and g.get("sentence") else reason_sentence(code),
            "mark": None, "lacks": g.get("quote"), "research": research_view(ctx), "limit": topic_limit(f, plan),
            "parks": bool(f.get("required")) if code in (DECLINED, *WITHDRAWN_REASONS) else bool(g.get("parks")),
            **standard_mark(f), **plan_record(plan)}


def standard_mark(field: dict) -> dict:
    """A standard question's draft names its standard, `ycombinator`, so the card shows it as YC's (§2.6)."""
    return {"standard": field["standard"]} if standard_of(field) else {}


def reason_sentence(code: str | None) -> str | None:
    """The card's sentence for a reason code (questions.REASONS, §2.6's table), None for none."""
    from jobagent import questions
    return questions.REASONS.get(code) if code else None


def plan_record(plan: dict) -> dict:
    """What a draft keeps of its plan (Fable, step 12): the route, what it asks with Jev's probabilities, the gate's
    answers and calls, and the choices."""
    c, g = plan.get("classified") or {}, plan.get("gate") or {}
    return {"route": plan["route"], "asks": list(plan["kinds"]),
            "classified": {k: c.get(k) for k in ("probabilities", "llm_call_id", "prompt_hash", "classified", "mark")
                           if k in c} or None,
            "gate": {k: g.get(k) for k in ("state", "reason", "mark", "answers", "per_interest", "llm_call_ids",
                                            "prompt_hash", "part", "parks") if k in g} or None,
            "chosen": {"topic": plan.get("topic"), "topics": list(plan.get("topics") or []),
                       "interest": plan.get("interest"), "working_interest": plan.get("working_interest")},
            **letter_plan_record(plan), **why_record(plan)}


def why_record(plan: dict) -> dict:
    """A why answer's lead as its draft keeps it, under policy.letter_plan on (Fable 4.5; issue 745): `why`, {line, plan,
    reason, interest, interest_read}, the line {key, text, section, rank, topic, of}; and a company_interest
    answer's domain topic, `why_domain`; {} otherwise."""
    return {k: plan[k] for k in ("why", "why_domain") if k in plan}


PLAN_VIEW_KEYS = ("lead", "lead_topic", "second", "second_topic", "background", "domain", "interest", "closing",
                  "sentence")                        # a drafted letter's plan as the form view passes it (Fable 4.10)


def letter_plan_view(stored: dict | None) -> dict | None:
    """A letter's plan as the form view passes it (Fable 4.10, the contract; issue 744): {lead, lead_topic, second,
    second_topic, background, domain, interest, closing, sentence}, each line its text and the domain its topic; only
    for a letter the writer wrote following it, under policy.letter_plan on, else None."""
    if not stored or not stored.get("followed"):
        return None
    line = lambda x: (x or {}).get("text")           # noqa: E731
    return {"lead": line(stored.get("lead")), "lead_topic": stored.get("lead_topic"), "second": line(stored.get("second")),
            "second_topic": stored.get("second_topic"), "background": stored.get("background"),
            "domain": (stored.get("domain") or {}).get("topic"), "interest": stored.get("interest"),
            "closing": stored.get("closing"), "sentence": stored.get("sentence")}


def letter_plan_record(plan: dict) -> dict:
    """A letter's plan as its draft keeps it (Fable 4.3 and 4.10, What is stored; issue 743): `plan`, each choice with
    its probabilities and call ids, and `closing_read`, each closing's probability; {} with no plan made."""
    lp = plan.get("letter_plan")
    if not lp:
        return {}
    kept = {k: v for k, v in lp.items() if k != "closing_read"}
    return {"plan": kept, "closing_read": dict((lp.get("closing_read") or {}).get("read") or {})}


def topics_draft(plan: dict, answer: dict | None, n: int, name: str | None, *, mat, sent, ctx, corpus, read) -> dict:
    """One planned field's draft from one reply, checked: its text and counts, each sentence's topics, beat, notes,
    interest and section, the projects its topics rest on, its voice report, pass and failures, and the marks. An
    empty answer is his to answer, `writer_declined`."""
    f, g = plan["field"], plan.get("gate") or {}
    body = draft_text(answer) if answer else ""
    if not body:
        return manual_draft(plan, ctx, DECLINED)
    text = letter(body, name) if f["group"] == COVER and name else body
    failures = ledger.batched(ledger.Reading(read), lambda reader: check_topics_answer(
        plan, answer, mat=mat, sent=sent, ctx=ctx, corpus=corpus, reader=reader, full=text))
    parts = topic_parts(answer)[0]
    limit = topic_limit(f, plan)
    counted = text if limit["stated"] else body
    by_topic = {t["id"]: t for t in mat["topics"]}
    told = sorted({t for p in parts for t in p["topics"]})
    notes = {nt["id"]: nt for nt in ctx["notes"]}
    used = sorted({i for p in parts for i in p["company"] if i in notes}, key=lambda i: int(i[1:]) if i[1:].isdigit() else 0)
    report = {**voice_of(body, f), "stock_phrases": ai_tells.stock_phrases(body, ai_tells.load_exempt())}   # a report: it fails nothing (§4)
    mark = QUESTION_MARKS.get(g.get("mark"))
    return {"label": f["label"], "group": f["group"], "text": text, "body": body, **length_of(counted),
            "sentences": sentence_count(body), "topics": told,
            "projects": sorted({pid for t in told for pid in (by_topic.get(t) or {}).get("projects") or []}),
            "sources": [source_of(p) for p in parts],
            "voice": report, "passed": not failures, "failures": failures, "pass": n, "limit": limit,
            "state": "drafted", "reason": g.get("cause") if mark == "company_only" else None, "mark": mark,
            "lacks": g.get("quote") if mark == "part_yours" else None, "asks_link": bool(g.get("link_line")),
            "topic": plan["choice_views"]["topic"], "interest": plan["choice_views"]["interest"],
            "research": research_view(ctx),
            "notes": [{"id": i, "kind": notes[i]["kind"], "says": notes[i]["says"]} for i in used],
            "parks": bool(f.get("required")) and g.get("state") == "partial", **standard_mark(f), **plan_record(plan)}


def topics_revision(drafts: dict, failed: list[str], others: dict | None = None, why: dict | None = None) -> str:
    """What the rewrite is told: each failed draft and why, Python's failures then the readers' reasons (`why`, by key;
    issue 712), and the answers kept, which it must not repeat."""
    lines = [f"key: {k}\nyour draft: {(drafts.get(k) or {}).get('body') or '(none)'}\nwhy it failed: "
             f"{'; '.join([*((drafts.get(k) or {}).get('failures') or []), *((why or {}).get(k) or [])])}" for k in failed]
    kept = kept_lines(others or {}) + kept_lines({k: d for k, d in drafts.items() if k not in failed})
    return ("These drafts failed the checks. Rewrite only them, keeping every rule:\n\n" + "\n\n".join(lines)
            + ("\n\nAnswers already kept, which the rewrite must not repeat:\n" + "\n".join(kept) if kept else ""))


# ------------------------------------------------------------- the readers and the edit pass (issue 712)
#
# §2.6, The form questions: the readers. Four reads on Jev follow every topics draft that passed Python's checks: the
# rules reader on each sentence (jev_rules.md, voice.read_rules), the draft reader on the whole section (jev_draft.md),
# the voice reader on each sentence (jev_voice.md, wording t) and the support reader on each company sentence
# (jev_supported.md). A section-level fault or a rules route of "rewrite" sends the draft to the one rewrite pass; after
# it, a withdrawing block's yes withdraws the draft, any other section-level yes is marked, and every flagged sentence
# goes to the edit pass (voice_edit.md, wording t), at most EDIT_PASSES passes (rule 8).

DRAFT_PROMPT = "jev_draft"                           # the draft reader, a prompt of blocks sent to Jev (§3, Decisions)
OPENING_WORK, OPENING_NO = "opens_on_the_work", 0.5   # the one block whose fault is a no, at 0.50 or under (Fable 4.6)
WITHDRAWS = ("answers_another_question", "says_nothing_specific", "drifts_to_working_there")   # past the rewrite: his
DID_NOT_ANSWER = "draft_did_not_answer"
# Fable's five blocks of Nov 29 (4.6), asked only of a section written while policy.letter_plan is on, so nothing
# changes until Robin sets it (issue 744); the two opening blocks withdraw a letter they still fault past the rewrite.
PLAN_BLOCKS = ("opens_on_the_work", "opening_halves_unrelated", "evidence_without_tie", "could_go_to_any_company",
               "restates_the_posting")
OPENING_WITHDRAWS = ("opens_on_the_work", "opening_halves_unrelated")
OPENING_MISSED = "opening_missed_the_work"           # the letter's card: "The opening did not reach the work of the role."
WITHDRAWN_REASONS = (DID_NOT_ANSWER, OPENING_MISSED)
WHY_COMPANY = ("company_interest", "working_there")  # "answers asked why this company": the old kind, split (Fable 10.8)
# A jev_draft.md block's `applies` line -> is it asked of this plan's section. A block with any other line is refused.
DRAFT_APPLIES = {
    "every section": lambda p: True,
    "answers": lambda p: p["group"] != COVER,
    "cover letters": lambda p: p["group"] == COVER,
    "answers asked why this company": lambda p: p["group"] != COVER and any(k in (p.get("kinds") or []) for k in WHY_COMPANY),
    "cover letters, and answers asked why this company":
        lambda p: p["group"] == COVER or any(k in (p.get("kinds") or []) for k in WHY_COMPANY),
    "answers that ask company_interest and not working_there":
        lambda p: p["group"] != COVER and "company_interest" in (p.get("kinds") or [])
        and "working_there" not in (p.get("kinds") or []),
}
DRAFT_LEVELS = ("sentence", "section")
SUPPORT_WHY = "says more about the company than its sources do"   # the support reader's reason (jev_supported.md)
COMPANY_SECTIONS = ("about_company", "working_there")   # a sentence resting on one of these is about the company
VOICE_RULE = "Failed a voice rule"                   # a draft still breaking a rule after the edit pass (Fable, step 10)
RUN_WORDS = 6                                        # words in a row a voice sample shares with a topic's his_words


class TopicEditReply(BaseModel):
    """voice_edit wording t's reply (§3; Fable 7.4): each flagged sentence it changes, by its number, `after` one
    sentence or two, or empty to delete it."""
    sentences: list[EditedSentence]


def draft_problems(blocks: list[dict] | None = None) -> list[str]:
    """What in jev_draft.md Python can't act on: an `applies` line DRAFT_APPLIES lacks, a `level` that is neither
    sentence nor section, or no `says` line."""
    blocks = llm.decision_blocks(DRAFT_PROMPT) if blocks is None else blocks
    out = []
    for b in blocks:
        if b["meta"].get("applies") not in DRAFT_APPLIES:
            out.append(f"{b['id']}: applies {b['meta'].get('applies')!r} is none of {', '.join(map(repr, DRAFT_APPLIES))}")
        if b["meta"].get("level") not in DRAFT_LEVELS:
            out.append(f"{b['id']}: level {b['meta'].get('level')!r} is neither sentence nor section")
        if not b["meta"].get("says"):
            out.append(f"{b['id']}: no says line")
    return out


def draft_question(field: dict) -> str:
    """The question as the readers' states name it: its label with its help text, "Cover letter" for a letter."""
    if field["group"] == COVER:
        return voice.LETTER_QUESTION
    return field["label"] + (f"\n{field['description']}" if (field.get("description") or "").strip() else "")


def draft_parts(draft: dict) -> list[dict]:
    """A stored topics draft's sentences, as topic_parts reads its answer: {text, topics, beat, company, interest,
    section, paragraph}."""
    return topic_parts({"key": "", "text": draft.get("body") or "", "sentences": draft.get("sources") or []})[0]


def parts_topic_answer(key: str, parts: list[dict]) -> dict:
    """The answer a version of the section is, as the writer's reply gives one: its text and each sentence's entry."""
    return {"key": key, "text": parts_body(parts),
            "sentences": [{k: v for k, v in source_of(p).items() if k != "text"} for p in parts]}


def _failed_text(e: Exception) -> str:
    said = " ".join(str(e).split())[:200]
    return f"{type(e).__name__}: {said}" if said else type(e).__name__


def read_draft_section(conn: sqlite3.Connection, job_id: int, plan: dict, parts: list[dict], pol: dict) -> dict:
    """The draft reader on one version of a section (jev_draft.md): one call, the blocks its `applies` lines ask of
    this section, Fable's five blocks of Nov 29 only under policy.letter_plan on (PLAN_BLOCKS). A fault is a yes at
    policy.draft_reader_threshold or above, for opens_on_the_work a no at 0.50 or under. A failed call decides nothing and keeps its error. {model, prompt_hash, llm_call_id, threshold, answers,
    faults, error}, each fault {block, level, says, p}."""
    at = llm.draft_reader_threshold(pol)
    out = {"model": None, "prompt_hash": None, "llm_call_id": None, "threshold": at, "answers": {}, "faults": [],
           "error": None}
    asked = [b for b in llm.decision_blocks(DRAFT_PROMPT) if DRAFT_APPLIES[b["meta"]["applies"]](plan)
             and (b["id"] not in PLAN_BLOCKS or plan.get("plan_on"))]
    if not asked or not parts:
        return out
    f = plan["field"]
    state = {"question": draft_question(f), "kind": voice.RULES_KINDS["cover_letter" if f["group"] == COVER else "answer"],
             "opening": parts[0]["text"], "text": parts_body(parts)}
    try:
        got = llm.decide(DRAFT_PROMPT, conn=conn, job_id=job_id, model=llm.JEV_MODEL, state=state,
                         questions=[b["id"] for b in asked])
    except (llm.DecideError, llm.InvalidReply) as e:
        return {**out, "error": _failed_text(e)}
    answers = {k: round(v, 4) for k, v in got.answers.items()}
    faults = [{"block": b["id"], "level": b["meta"]["level"], "says": b["meta"]["says"], "p": answers[b["id"]]}
              for b in asked if (answers[b["id"]] <= OPENING_NO if b["id"] == OPENING_WORK else answers[b["id"]] >= at)]
    return {**out, "model": got.model, "prompt_hash": got.prompt_hash, "llm_call_id": got.llm_call_id,
            "answers": answers, "faults": faults}


def _run_words(text: str) -> list[str]:
    return WORD.findall(text.replace("’", "'").casefold())


def shares_run(a: str, b: str, n: int = RUN_WORDS) -> bool:
    """Do `a` and `b` share `n` words in a row?"""
    wa, wb = _run_words(a), _run_words(b)
    runs = {tuple(wb[i:i + n]) for i in range(len(wb) - n + 1)}
    return any(tuple(wa[i:i + n]) in runs for i in range(len(wa) - n + 1))


def topic_voice_examples(mat: dict, told: list[str]) -> list[str]:
    """The voice reader's three passages of his own writing (Fable 7.3): one voice sample from each of his two
    documents, in the file's order, word for word, the first that is not about the section's own topics (shares no
    RUN_WORDS words in a row with one of their his_words quotes), else the document's first; and one built from the
    `after` lines of his rewrites, in the file's order."""
    quotes = [q["quote"] for t in mat["topics"] if t["id"] in told for q in t.get("his_words") or []]
    about = lambda text: any(shares_run(text, q) for q in quotes)   # noqa: E731
    samples = mat.get("voice_samples") or []
    out = []
    for doc in list(dict.fromkeys(v.get("from") for v in samples))[:2]:
        of = [v for v in samples if v.get("from") == doc]
        out.append(next((v for v in of if not about(v["quote"])), of[0])["quote"])
    after = " ".join(r["after"] for r in mat.get("rewrites") or [] if r.get("after"))
    return out + ([after] if after else [])


def read_voice_topics(conn: sqlite3.Connection, job_id: int, plan: dict, parts: list[dict], mat: dict) -> dict:
    """The voice reader on one version of a section (jev_voice.md wording t): one call, a question for every sentence,
    s<n>, and one for the whole section; each answer with its probability of "an AI assistant". A failed call decides
    nothing and keeps its error."""
    told = sorted({t for p in parts for t in p["topics"]})
    state = voice_state(plan["field"], parts_body(parts), topic_voice_examples(mat, told))
    asked = {f"s{i}": {"question": f'Who wrote this sentence of the section: "{p["text"]}"?'} for i, p in enumerate(parts, 1)}
    asked[SECTION_QUESTION] = {"question": "Who wrote the section as a whole?"}
    try:
        got = llm.decide(VOICE_PROMPT, conn=conn, job_id=job_id, model=llm.JEV_MODEL, state=state, questions=asked,
                         wording=WORDINGS["topics"])
    except (llm.DecideError, llm.InvalidReply) as e:
        return {"model": None, "prompt_hash": None, "llm_call_id": None, "sentences": [], "section": None,
                "error": _failed_text(e)}
    said = lambda a: {"choice": a["choice"], "ai": round(ai_share(a), 4)}   # noqa: E731
    return {"model": got.model, "prompt_hash": got.prompt_hash, "llm_call_id": got.llm_call_id,
            "sentences": [{"n": i, "text": p["text"], **said(got.answers[f"s{i}"])} for i, p in enumerate(parts, 1)],
            "section": said(got.answers[SECTION_QUESTION]), "error": None}


def company_sentence(part: dict) -> bool:
    """A sentence about the company: it cites a company note, or rests on About the company or Working there."""
    return bool(part.get("company")) or part.get("section") in COMPANY_SECTIONS


def read_support(conn: sqlite3.Connection, job_id: int, plan: dict, parts: list[dict], ctx: dict) -> list[dict]:
    """The support reader on each company sentence (jev_supported.md, Fable 7.3): the sentence against the quotes of
    the notes it cites and the posting's sections this question's writer read, one call each; {n, text, supported,
    error}, `supported` None where the call failed, which decides nothing."""
    from jobagent import research
    notes = {nt["id"]: nt for nt in ctx["notes"]}
    sections = {k: v for k, v in sent_sections([plan], ctx).items() if v not in (NOT_SENT, NO_SECTION) and v.strip()}
    out = []
    for n, p in enumerate(parts, 1):
        if not company_sentence(p):
            continue
        sources = {**{i: notes[i]["quote"] for i in p["company"] if i in notes}, **sections}
        row = {"n": n, "text": p["text"], "supported": None, "error": None}
        try:
            row["supported"] = round(research.supported(conn, job_id, p["text"], sources), 4)
        except (llm.DecideError, llm.InvalidReply) as e:
            row["error"] = _failed_text(e)
        out.append(row)
    return out


def rules_parts(rows: list[dict], parts: list[dict]) -> dict[int, int]:
    """Each rules reading row's part number: by place when the two split alike, else the first part, from the last
    one matched on, whose text holds the row's."""
    if [stories.flat(r["text"]) for r in rows] == [stories.flat(p["text"]) for p in parts]:
        return {r["n"]: r["n"] for r in rows}
    out, at = {}, 0
    for r in rows:
        for i in range(at, len(parts)):
            if stories.flat(r["text"]) in stories.flat(parts[i]["text"]):
                out[r["n"]], at = i + 1, i
                break
    return out


def read_version(conn: sqlite3.Connection, job_id: int, plan: dict, parts: list[dict], *, mat: dict, ctx: dict,
                 pol: dict) -> dict:
    """The four readers on one version of a section, and what they send (Fable, step 10): `flags`, each sentence
    flagged for the edit pass {n, text, reasons} (a rules failure with its `says`, the draft reader's sentence-level
    fault on the opening sentence, the voice reader at policy.voice_reader_threshold or above, the support reader under
    policy.supported_threshold); `section`, the draft reader's section-level faults; `rewrite`, whether the section goes
    to the rewrite pass (a section-level fault, or the rules reader's route); `notes`, Python's semicolon notes."""
    f = plan["field"]
    kind = "cover_letter" if f["group"] == COVER else "answer"
    rules = voice.read_rules(conn, job_id, "\n".join(p["text"] for p in parts), kind, f["label"],
                             team_asked=bool(plan.get("team")), pol=pol)
    drafted = read_draft_section(conn, job_id, plan, parts, pol)
    voiced = read_voice_topics(conn, job_id, plan, parts, mat)
    support = read_support(conn, job_id, plan, parts, ctx)
    reasons: dict[int, list[str]] = {}
    where = rules_parts(rules["sentences"], parts)
    for r in rules["sentences"]:
        for fail in r["failed"]:
            reasons.setdefault(where.get(r["n"], r["n"]), []).append(fail["says"])
    for fault in drafted["faults"]:
        if fault["level"] == "sentence":
            reasons.setdefault(1, []).append(fault["says"])
    reader_at, supported_at = llm.voice_reader_threshold(pol), llm.supported_threshold(pol)
    for s in voiced["sentences"]:
        if s["ai"] >= reader_at:
            reasons.setdefault(s["n"], []).append(f"the voice reader reads it as an AI assistant's ({s['ai']:.2f})")
    for s in support:
        if s["supported"] is not None and s["supported"] < supported_at:
            reasons.setdefault(s["n"], []).append(SUPPORT_WHY)
    flags = [{"n": n, "text": parts[n - 1]["text"], "reasons": list(dict.fromkeys(reasons[n]))}
             for n in sorted(reasons) if 1 <= n <= len(parts)]
    section = [x for x in drafted["faults"] if x["level"] == "section"]
    return {"rules": rules, "draft": drafted, "voice": voiced, "support": support, "flags": flags, "section": section,
            "rewrite": bool(section) or rules["route"] == "rewrite", "notes": voice.notes(rules)}


def reader_reasons(reading: dict) -> list[str]:
    """What the rewrite is told of a reading that sends it there, in plain words: each section-level fault's `says`,
    and with the rules reader's route, each failed sentence and its rules."""
    out = [x["says"] for x in reading["section"]]
    if reading["rules"]["route"] == "rewrite":
        out += [f"sentence {r['n']} ('{r['text']}'): {'; '.join(x['says'] for x in r['failed'])}"
                for r in reading["rules"]["sentences"] if r["failed"]]
    return out


def company_names(ctx: dict) -> set[str]:
    """The names about the company the section's sources hold: the company's own name, and each name token of the
    notes and the posting's sections that stands anywhere but a sentence's first word."""
    out = {w for w in (ctx.get("company") or "").split() if w[:1].isupper()}
    texts = [x for nt in ctx["notes"] for x in (nt.get("says") or "", nt.get("quote") or "")]
    texts += [section_text(ctx, k) for k in SENT_SECTIONS]
    for text in texts:
        for s in stories.split(text):
            first = (ledger.NAME.search(s) or [""])[0].rstrip(".,/-")
            out |= {t for t in ledger.name_tokens(s) if t != first}
    return out - {"I"}


def company_added(after: str, before: str, ctx: dict) -> list[str]:
    """The fact lock's company line (Fable 7.4): a rewrite adds no company fact. added_facts already holds every
    number and every name past a sentence's first word; this holds the first word too, when it is a name about the
    company (company_names) that the section did not hold."""
    first = (ledger.NAME.search(after) or [""])[0].rstrip(".,/-")
    if not first or ledger.contains(first, before) or first not in company_names(ctx):
        return []
    return [f"the company name {first}"]


def topics_section_lines(parts: list[dict]) -> str:
    """voice_edit wording t's {section}: each paragraph's sentences numbered across the section."""
    out, last = [], None
    for n, p in enumerate(parts, 1):
        if p["paragraph"] != last:
            out.append(f"{'' if last is None else chr(10)}Paragraph {p['paragraph'] + 1}:")
            last = p["paragraph"]
        out.append(f"{n}. {p['text']}")
    return "\n".join(out)


def topics_edit_fields(plan: dict, parts: list[dict], flags: list[dict], mat: dict, sent: list[dict]) -> dict:
    """voice_edit wording t's fields (Fable 7.4): the section's kind, the question, the section numbered, its flagged
    sentences with why, his rewrites as the examples of his writing, and the topics the section draws on."""
    told = {t for p in parts for t in p["topics"]}
    return {"kind": section_kind(plan["field"]), "question": draft_question(plan["field"]),
            "section": topics_section_lines(parts),
            "flagged": "\n".join(f"{x['n']}. {x['text']}\n   why: {'; '.join(x['reasons'])}" for x in flags),
            "rewrites": rewrites_field(mat), "topics": topics_field([t for t in sent if t["id"] in told]) or "none"}


def topics_edit_call(conn: sqlite3.Connection, job_id: int, fields_: dict) -> llm.Reply:
    return llm.call("voice_edit", conn=conn, job_id=job_id, reply=TopicEditReply, wording=WORDINGS["topics"],
                    kind=fields_["kind"], question=fields_["question"], section=fields_["section"],
                    flagged=fields_["flagged"], rewrites=fields_["rewrites"], topics=fields_["topics"])


def edit_parts(parts: list[dict], after: dict[int, str]) -> list[dict]:
    """The section with each numbered sentence in `after` replaced, a split one by both its sentences, each keeping
    the entry of the sentence it replaces, and an empty one deleted."""
    out = []
    for n, p in enumerate(parts, 1):
        if n not in after:
            out.append(p)
        else:
            out += [{**p, "text": s} for s in stories.split(after[n])]
    return out


def edited_topics(plan: dict, parts: list[dict], flags: list[dict], reply: dict, *, n: int, readers: "Readers",
                  check: Callable[[list[dict]], list[str]], corpus: Corpus, ctx: dict, mat: dict) -> tuple:
    """One edit pass's reply applied to a topics draft, then held in Python, in Fable's order (7.4): the fact lock
    (added_facts, with the company line), the draft's every check on the section with that one rewrite in it, and the
    before-and-after judge; a rewrite failing any keeps its Before. The edited section must pass every check as a
    whole, else the pass keeps the section it started from. Returns (the section's sentences, each fallback)."""
    flagged = {x["n"] for x in flags}
    before = parts_body(parts)
    fell = lambda k, check_, why: {"pass": n, "sentence": k, "check": check_, "why": why}   # noqa: E731
    fallbacks, after = [], {}
    for e in reply["sentences"]:
        text = stories.flat(e["after"])
        if e["n"] not in flagged:
            fallbacks.append(fell(e["n"], "not_flagged", "the edit may change only a flagged sentence"))
        elif text != parts[e["n"] - 1]["text"]:
            after[e["n"]] = text
    for k, text in list(after.items()):
        if text and len(stories.split(text)) > 2:
            fallbacks.append(fell(k, "two_sentences", "a rewrite is one sentence or two"))
        elif text and (added := added_facts(text, before, corpus) + company_added(text, before, ctx)):
            fallbacks.append(fell(k, "fact_lock", f"adds {', '.join(added)}"))
        else:
            continue
        del after[k]
    for k in list(after):
        if fails := check(edit_parts(parts, {k: after[k]})):
            fallbacks.append(fell(k, "checks", "; ".join(fails)))
            del after[k]
    if rewrites := {k: t for k, t in after.items() if t}:
        by_topic = {t["id"]: t for t in mat["topics"]}
        judged = [{**p, "projects": sorted({pid for t in p["topics"] for pid in (by_topic.get(t) or {}).get("projects") or []})}
                  for p in parts]
        verdict: dict[str, list] = {}
        for v in readers.rewrite_judge(edit_judge_block(corpus, judged, rewrites))["rewrites"]:
            verdict.setdefault(v["id"], []).extend(v["unsupported"])
        for k in rewrites:
            if f"s{k}" not in verdict:
                fallbacks.append(fell(k, "rewrite_judge", "the judge gave no verdict on it"))
            elif verdict[f"s{k}"]:
                fallbacks.append(fell(k, "rewrite_judge", "; ".join(c["claim"] for c in verdict[f"s{k}"])))
            else:
                continue
            del after[k]
    if not after:
        return parts, fallbacks
    if fails := check(edit_parts(parts, after)):
        fallbacks.append(fell(None, "checks", "; ".join(fails)))
        return parts, fallbacks
    return edit_parts(parts, after), fallbacks


def withdrawn_draft(plan: dict, draft: dict, reading: dict, ctx: dict, reason: str = DID_NOT_ANSWER,
                    blocks: tuple = WITHDRAWS) -> dict:
    """A draft that did not answer (Fable, step 11): the question is his, `draft_did_not_answer`, a required one
    parking (rule 2); the withdrawn draft kept folded under the card, with the blocks that withdrew it. A letter whose
    opening still missed the role's work is withdrawn the same way, `opening_missed_the_work` (Fable 4.6)."""
    out = manual_draft(plan, ctx, reason)
    out["withdrawn"] = {"text": draft["text"], "body": draft["body"], "sources": draft.get("sources") or [],
                        "blocks": [{"block": x["block"], "says": x["says"], "p": x["p"]} for x in reading["section"]
                                   if x["block"] in blocks]}
    out["readers"] = reader_record(reading)
    return out


def reader_record(reading: dict) -> dict:
    """What a draft keeps of the readers (Fable, step 12): each reader's answers, and Python's voice report."""
    return {k: reading[k] for k in ("rules", "draft", "voice", "support")}


def finish_draft(conn: sqlite3.Connection, job_id: int, plan: dict, draft: dict, reading: dict, *, mat: dict,
                 sent: list[dict], ctx: dict, corpus: Corpus, read, name: str | None, pol: dict) -> dict:
    """A passing topics draft after the rewrite pass (Fable, steps 10 and 11): withdrawn when a withdrawing block of the
    draft reader still reads a yes; else its flagged sentences edited, held in Python and read again, at most
    EDIT_PASSES passes (rule 8). At the cap the version with the lowest voice score is kept, the earliest on a tie; every
    version passed every check. The kept version's section-level faults are `marked`, its rules failures `voice_rule`
    ("Failed a voice rule", with each rule named), its flagged sentences `flagged`. Nothing parks here."""
    if any(x["block"] in WITHDRAWS for x in reading["section"]):
        return withdrawn_draft(plan, draft, reading, ctx)
    f = plan["field"]
    if f["group"] == COVER and any(x["block"] in OPENING_WITHDRAWS for x in reading["section"]):
        return withdrawn_draft(plan, draft, reading, ctx, OPENING_MISSED, OPENING_WITHDRAWS)
    whole = lambda cand: letter(parts_body(cand), name) if f["group"] == COVER and name else parts_body(cand)   # noqa: E731
    check = lambda cand: ledger.batched(ledger.Reading(read), lambda reader: check_topics_answer(   # noqa: E731
        plan, parts_topic_answer(f["name"], cand), mat=mat, sent=sent, ctx=ctx, corpus=corpus, reader=reader,
        full=whole(cand)))
    readers = Readers(conn, job_id)
    parts = draft_parts(draft)
    versions = [{"pass": 0, "parts": parts, "body": parts_body(parts), "score": voice_of(parts_body(parts), f)["score"],
                 "reading": reading}]
    calls, fallbacks, model, phash, error = [], [], None, None, None
    while versions[-1]["reading"]["flags"] and len(versions) <= EDIT_PASSES:
        current, k = versions[-1], len(versions)
        try:
            got = topics_edit_call(conn, job_id, topics_edit_fields(plan, current["parts"], current["reading"]["flags"],
                                                                    mat, sent))
        except llm.InvalidReply as e:                # the pass decides nothing: the section stands as it is
            error = _failed_text(e)
            break
        calls.append(got.llm_call_id)
        model, phash = got.model, got.prompt_hash
        edited, fell = edited_topics(plan, current["parts"], current["reading"]["flags"], got.fields, n=k,
                                     readers=readers, check=check, corpus=corpus, ctx=ctx, mat=mat)
        fallbacks += fell
        body = parts_body(edited)
        if body == current["body"]:                  # nothing changed: the same readings, nothing asked again
            versions.append({**current, "pass": k})
            continue
        versions.append({"pass": k, "parts": edited, "body": body, "score": voice_of(body, f)["score"],
                         "reading": read_version(conn, job_id, plan, edited, mat=mat, ctx=ctx, pol=pol)})
    capped = bool(versions[-1]["reading"]["flags"]) and len(versions) > EDIT_PASSES
    kept = min(versions, key=lambda v: (v["score"], v["pass"])) if capped else versions[-1]
    out = dict(draft)
    if kept["body"] != versions[0]["body"]:
        rebuilt = topics_draft(plan, parts_topic_answer(f["name"], kept["parts"]), draft["pass"], name, mat=mat,
                               sent=sent, ctx=ctx, corpus=corpus, read=read)
        if rebuilt["passed"]:
            out = rebuilt
        else:                                        # never: every version passed; the draft as written stays
            kept = versions[0]
    flagged = lambda v: [{"text": x["text"], "reasons": x["reasons"]} for x in v["reading"]["flags"]]   # noqa: E731
    broken = [{"rule": x["rule"], "says": x["says"], "sentence": r["text"]}
              for r in kept["reading"]["rules"]["sentences"] for x in r["failed"]]
    out.update({
        "readers": reader_record(kept["reading"]), "flagged": flagged(kept),
        "marked": [{"block": x["block"], "says": x["says"], "p": x["p"]} for x in kept["reading"]["section"]],
        "voice_rule": {"mark": VOICE_RULE, "rules": broken} if broken else None, "voice_notes": kept["reading"]["notes"],
        "edit": None if not calls and error is None else {
            "passes": len(calls), "model": model, "prompt_hash": phash, "llm_call_ids": calls, "kept": kept["pass"],
            "capped": capped, "error": error, "fallbacks": fallbacks,
            "versions": [{"pass": v["pass"], "body": v["body"], "score": v["score"], "flagged": flagged(v)}
                         for v in versions]}})
    return out


def topics_answer(conn: sqlite3.Connection, job_id: int, application: dict, posting: dict, form: dict, asked: list[dict],
                  *, mode: str, payload: dict, done: dict, company: str, finishing: bool,
                  share: dict | None = None) -> dict:
    """tailor_answer under policy.answer_writer topics (§2.6, The form questions: the topics writer): the settings it
    needs and his name checked before anything is paid; the posting's sections and the company's notes read; each
    question planned (plan_questions); a question left to him stored as his, with its card; the rest drafted in one call
    of wording t, checked in Python, and rewritten once, told why (rule 8: never a third pass). A draft still failing
    parks as the story-bank writer's do; a required question left to him, or in part his, parks too (rule 2)."""
    if missing := llm.answer_entry_errors(llm.policy()):
        store_form(conn, application["id"], {**form, "note": MISSING_LINE.format(missing=" or ".join(missing))})
        return {**done, "drafted": 0, "not_drafted": "settings", "missing": missing}
    name, unsigned = signed_name() if any(f["group"] == COVER for f in asked) else (None, [])
    if unsigned:
        raise jobs.NeedsInput("missing_profile_key", detail={
            "why": f"config/profile.yaml has no {' or '.join(unsigned)}, which signs the cover letter."})
    corpus, mat = Corpus(), topic_material()
    before = application["form_drafts"] or {}
    note = (payload.get("note") or "")[:NOTE_CHARS] if mode == "one" else None
    others = {k: d for k, d in (before.get("fields") or {}).items() if k not in {f["name"] for f in asked}} \
        if mode == "one" else {}
    drafts: dict = dict(before.get("fields") or {}) if finishing else {}
    calls = list(before.get("llm_call_ids") or []) if finishing else []
    todo = unfinished(before, asked) if finishing else list(asked)
    ctx = {**writer_context(conn, job_id, posting, company), "posting": posting, "fields": form.get("fields") or []}
    planned = questions_mod().letter_plan_mode() == "on"   # wording p and the plan's checks (issue 744)
    ctx["closings"] = list(mat.get("closings") or [])
    ctx["other_letters"] = other_letters(conn, application["id"], company) if planned else []
    plans, level = plan_questions(conn, job_id, todo, ctx, mat, before.get("level") if finishing else None,
                                  reads=stored_reads(before))
    if gone := {p["field"]["name"] for p in plans if p["state"] == "replaced"}:   # a pasted question replaced it (Fable 10.2)
        from jobagent.agents import apply
        kept_fields = [f for f in form["fields"] if f["name"] not in gone]
        form = {**form, "fields": kept_fields, "counts": apply.form_counts(kept_fields)}
        store_form(conn, application["id"], form)
        plans = [p for p in plans if p["state"] != "replaced"]
        asked = [f for f in asked if f["name"] not in gone]
        for key in gone:
            drafts.pop(key, None)
    early = bool(level.get("early_career"))
    sent = topics_sent(mat, early)
    for p in plans:
        if p["state"] == "manual":
            drafts[p["field"]["name"]] = manual_draft(p, ctx)
    drafting = [p for p in plans if p["state"] == "draft"]
    read = lambda todo_: read_names(conn, job_id, todo_)   # noqa: E731  each answer's names in one call (#72)
    revision = redraft_revision(others) if mode == "one" else "none"
    got = None
    order = [f["name"] for f in asked]

    def stored() -> dict:
        out = {"page": application["resume_path"], "writer": "topics", "model": got.model if got else before.get("model"),
               "prompt_hash": got.prompt_hash if got else before.get("prompt_hash"), "at": db.now(conn),
               "llm_call_ids": calls, "passes": n, "level": level, "research": research_view(ctx),
               "fields": {k: drafts[k] for k in order if k in drafts}}
        return joined(conn, application["id"], redrafted(before, out, note) if mode == "one" else out, "topics", share)

    pol = llm.policy()
    unread_why = llm.voice_entry_errors(pol)         # the readers' and the edit pass's settings (issue 712)
    readings: dict[str, dict] = {}                   # each passing draft's reading of its current version

    def read_passing(ps: list[dict]) -> None:
        for p in ps:
            key = p["field"]["name"]
            readings.pop(key, None)
            if not unread_why and drafts[key].get("passed") and drafts[key].get("state") == "drafted":
                readings[key] = read_version(conn, job_id, p, draft_parts(drafts[key]), mat=mat, ctx=ctx, pol=pol)

    n = 0
    for n in range(1, ANSWER_PASSES + 1 if drafting else 1):
        f = topics_fields(drafting, ctx, mat, sent, revision, note)
        got = llm.call(ANSWER_PROMPT, conn=conn, job_id=job_id, reply=TopicReply,
                       wording=PLAN_WORDING if planned else WORDINGS["topics"], topics=f["topics"], interests=f["interests"], closings=f["closings"], rewrites=f["rewrites"],
                       voice=f["voice"], company=f["company"], title=f["title"], about_company=f["about_company"],
                       about_role=f["about_role"], responsibilities=f["responsibilities"],
                       working_there=f["working_there"], company_notes=f["company_notes"], questions=f["questions"],
                       revision=f["revision"], note=f["note"])
        calls.append(got.llm_call_id)
        by_key = {a["key"]: a for a in got.fields["answers"]}
        for p in drafting:
            drafts[p["field"]["name"]] = topics_draft(p, by_key.get(p["field"]["name"]), n, name, mat=mat, sent=sent,
                                                      ctx=ctx, corpus=corpus, read=read)
        for key, extra in form_failures({**others, **drafts}, [*others, *order]).items():
            if key in drafts and extra:
                drafts[key] = {**drafts[key], "failures": list(dict.fromkeys([*drafts[key]["failures"], *extra])),
                               "passed": False}
        with db.transaction(conn):                   # each pass stored, so passing drafts stay whatever comes next
            db.update(conn, "application", application["id"], {"form_drafts": stored(), "form": {**form, "note": None}})
        read_passing(drafting)                       # the readers after Python's checks (Fable, step 10)
        failing = [p for p in drafting if not drafts[p["field"]["name"]]["passed"]
                   or (readings.get(p["field"]["name"]) or {}).get("rewrite")]
        if not failing:
            break
        drafting = failing
        revision = topics_revision(drafts, [p["field"]["name"] for p in failing], others,
                                   why={k: reader_reasons(r) for k, r in readings.items() if r["rewrite"]})
    for p in plans:                                  # after the one rewrite: withdrawn, edited, marked (Fable, 10 and 11)
        key = p["field"]["name"]
        if key in readings:
            drafts[key] = finish_draft(conn, job_id, p, drafts[key], readings[key], mat=mat, sent=sent, ctx=ctx,
                                       corpus=corpus, read=read, name=name, pol=pol)
        elif unread_why and p["state"] == "draft" and (drafts.get(key) or {}).get("passed") \
                and drafts[key].get("state") == "drafted":
            drafts[key] = {**drafts[key], "second_read": SKIPPED_READ.format(missing=" or ".join(unread_why))}
    if readings or unread_why:
        with db.transaction(conn):
            db.update(conn, "application", application["id"], {"form_drafts": stored(), "form": {**form, "note": None}})
    if not plans or not got:
        with db.transaction(conn):
            db.update(conn, "application", application["id"], {"form_drafts": stored(), "form": {**form, "note": None}})
    left = [f for f in asked if not (drafts.get(f["name"]) or {}).get("passed")]
    result = {**done, "drafted": sum(1 for p in plans if p["state"] == "draft"),
              "passed": sum(1 for f in asked if (drafts.get(f["name"]) or {}).get("passed")
                            and drafts[f["name"]].get("state") == "drafted"),
              "manual": sum(1 for f in asked if (drafts.get(f["name"]) or {}).get("state") == "manual"),
              "calls": len(calls), "writer": "topics", "read": len(readings),
              "withdrawn": sum(1 for f in asked if (drafts.get(f["name"]) or {}).get("reason") in WITHDRAWN_REASONS)}
    if left:                                         # never a third pass: the failing ones wait for him (rule 8)
        listed = [{"name": f["name"], "label": f["label"], "failures": drafts[f["name"]]["failures"]} for f in left]
        why = (f"{len(left)} of {len(asked)} drafts didn't pass after the rewrite; the drafts that passed are stored. "
               + " ".join(f"{q['label']}: {'; '.join(q['failures'])}." for q in listed))
        raise jobs.NeedsInput(CHECKS_FAILED, detail={"why": why, "failed": listed, **result})
    if yours := [f for f in asked if (drafts.get(f["name"]) or {}).get("parks")]:   # rule 2: a required one is his
        why = (f"{len(yours)} required written question{'s are' if len(yours) > 1 else ' is'} yours to answer: "
               + " ".join(f"{f['label']}." for f in yours))
        raise jobs.NeedsInput(TOPIC_PARK, detail={"why": why, "yours": [f["name"] for f in yours], **result})
    return result


# ---------------------------------------------------------------- the form read and wording m (issue 971)
#
# §2.6, The form questions: the form read and wording m (issue 971; Fable's CHANGES of Dec 6, sections 1 and 2, the
# prompts form_read.md and tailor_answer.md's wording m used as given; Robin's five choices of Dec 6, each reversible).
# Under policy.answer_writer mindset a form's cover letter is drafted first, as policy.letter_writer drafts it today, in
# a call of its own; then each written question is classified and gated as today; the form read (questions.read_form)
# left out of the public code: the working candidate's own material
# left out of the public code: the working candidate's own material
# sentence of his own text word for word against it, as the story bank's are (approved text since issue 986, below). A
# question that asks company_interest alone stays his (choice 4), and every written answer is his after two failed form
# reads (choice 2).
#
# Issue 986 (Robin, Dec 6): rule 5 names the blocks `answer`, `jobigent` and `form_answers` as approved text, so a
# sentence of his own text is checked word for word and no longer held to rule 5's checks. A personal question goes to
# the form read with the gate's "not in his topics" line; one whose plan is one of his `form_answers` texts whole (no
# opening, no say line, no interest, no mention, no closing) is drafted in Python from that text, word for word, with no
# writer call; any other personal question stays his, `own_view`, as ruled Dec 2.

MIND_PARTS = ("opening", "story", "closing")
NOT_PHD = re.compile(r"\bPh\.?\s?D\b|\bdoctora(?:l|te)\b", re.I)   # no PhD in a sentence of the writer's own (Fable 2.2)
MIND_YOURS = "own_view"                              # a personal or company_interest-alone question: his (choice 4)
OWN_TEXT = "own_text"                                # a personal question his form_answers text answers whole (issue 986)
TEXT_STORIES = ("form", "hard", "jobigent", "text")  # a story that is one of his own texts


class MindSentence(BaseModel):
    part: str = "story"                              # opening, story or closing
    source: str = "own"                              # own, or the id of his text the sentence is
    topics: list[str] = []                           # the topics a sentence of the writer's own draws on, or jobigent
    beat: str | None = None
    interest: str | None = None
    job: bool = False                                # it says anything about the job


class MindAnswer(BaseModel):
    key: str
    text: str
    sentences: list[MindSentence]


class MindReply(BaseModel):
    """tailor_answer.md wording m's reply (§3; Fable 2.2): each answer as plain text, then one entry a sentence, its
    part, its source, the topics and beat it draws on, the interest it states, whether it speaks of the job."""
    answers: list[MindAnswer]


def mindset_route(conn: sqlite3.Connection, job_id: int, application: dict, posting: dict, form: dict, asked: list[dict],
                  **args) -> dict:
    """tailor_answer under policy.answer_writer mindset (issue 971): the cover letter first, by the writer
    policy.letter_writer names, in a call of its own (Fable 2.2: in build 1 the letter keeps its own path), the
    mindset letter's reads and letter_write.md under letter_writer mindset (issue 972); then the written questions by the
    form read and wording m. Their drafts are stored together (`joined`), the top level the
    mindset writer's; a writer that parks parks the job once both have run, the drafts that passed kept (rule 8)."""
    letters = [f for f in asked if f["group"] == COVER]
    rest = [f for f in asked if f["group"] != COVER]
    order = [f["name"] for f in asked]
    names = lambda fs: [f["name"] for f in fs]       # noqa: E731
    lw = letter_writer()
    lname = LETTER_WRITER if lw == "mindset" else lw  # the mindset letter's drafts are named apart from wording m's (issue 972)
    writers = ["mindset", lname] if letters and rest else ["mindset"] if rest else [lname]
    results, parked = {}, []

    def step(key, fn, fields, theirs):
        nonlocal application, form
        share = {"order": order, "theirs": names(theirs), "top": "mindset", "writers": writers} if letters and rest else None
        try:
            results[key] = fn(conn, job_id, application, posting, form, fields, **args, share=share)
        except jobs.NeedsInput as e:
            parked.append(e)
            results[key] = {k: v for k, v in (e.detail or {}).items() if k not in ("why", "failed", "yours")}
        application = db.get(conn, "application", application["id"])
        form = application["form"] or form

    if letters:                                      # the letter first: under letter_writer mindset its plan's opening,
        step(lname, {"stories": stories_answer, "topics": topics_answer,   # closing and story are the form read's to keep
                     "mindset": mindset_letter, ONECALL: onecall_letter}[lw], letters, rest)
    if rest:
        step("mindset", mindset_answer, rest, letters)
    if len(results) == 1 and not parked:
        return next(iter(results.values()))
    total = lambda key: sum(r.get(key) or 0 for r in results.values() if isinstance(r.get(key), int))   # noqa: E731
    result = {**args["done"], "drafted": total("drafted"), "passed": total("passed"), "calls": total("calls"),
              "writers": results}
    if parked:
        detail = {"why": " ".join((e.detail or {}).get("why") or e.reason for e in parked),
                  "failed": [q for e in parked for q in (e.detail or {}).get("failed") or []], **result}
        if yours := [k for e in parked for k in (e.detail or {}).get("yours") or []]:
            detail["yours"] = yours
        raise jobs.NeedsInput(parked[0].reason, field=parked[0].field, detail=detail)
    return result


# ------------------------------------------------------------- what the form read reads of the form

def letter_uses(drafts: dict) -> dict | None:
    """What the form's cover letter already uses (Fable 2.1, {letter}). A letter of the mindset writer (issue 972;
    CHANGES 3.4), whatever its text's checks said: what the job is, what should lead, its main story (the spine's
    telling as topic:<id> and the spine's texts of his), what the spine tells, its opening and its closing (none when
    the posting names no field). Before build 2: its main story, the topic a letter by wording p led with, else the
    first topic a letter by wording t told, else none (the story-bank writer's names no topic); no opening and no
    closing. None with no letter drafted or planned."""
    planned = next((d for d in drafts.values() if (d or {}).get("group") == COVER
                    and not (d.get("mindset_letter") or {}).get("failure")
                    and ((d.get("mindset_letter") or {}).get("reply") or {}).get("plan")), None)
    if planned is not None:
        ml = planned["mindset_letter"]
        reply, mm = ml["reply"], mindset_mod()
        plan = reply.get("plan") or {}
        spine = next((p for p in plan.get("paragraphs") or [] if p.get("part") == "spine"), {})
        told = [f"topic:{mm._topic_id(spine['tell_from'])}"] if (spine.get("tell_from") or "").strip() else []
        told += [t for t in (" ".join(str(pt.get("text") or "").split()) for pt in spine.get("points") or []) if t]
        says = [pt["say"] for pt in spine.get("points") or [] if (pt.get("say") or "").strip()]
        if ((spine.get("rest") or {}).get("say") or "").strip():
            says.append(spine["rest"]["say"])
        texts = topics_mod().own_texts(topic_material())
        return {"story": told[0] if told else None, "stories": told, "job": ml.get("job"),
                "should_lead": reply.get("should_lead"), "spine": says, "opening": mm.opening_of(plan) or None,
                "closing": "closing" if mm.closing_said(plan, texts) is not None else None}
    letter_draft = next((d for d in drafts.values() if (d or {}).get("group") == COVER and d.get("text")), None)
    if letter_draft is None:
        return None
    plan = letter_draft.get("plan") or {}
    if plan.get("followed") and plan.get("state") == "planned" and plan.get("lead_topic"):
        story = f"topic:{plan['lead_topic']}"
    else:
        topics_ = list((letter_draft.get("chosen") or {}).get("topics") or [])
        story = f"topic:{topics_[0]}" if topics_ else None
    return {"story": story, "opening": None, "closing": None}


def letter_field(letter_: dict | None) -> str:
    """form_read.md's {letter}: "none" with no cover letter, else what it uses, as Fable's 2.1 writes it for build 1,
    and 3.4 for a letter of the mindset writer (issue 972)."""
    if letter_ is None:
        return "none"
    if "stories" in letter_:
        return "\n".join([f"What the job is: {letter_.get('job') or 'not said'}",
                          f"What should lead: {letter_.get('should_lead') or 'not said'}",
                          f"Main story: {', '.join(letter_['stories']) or 'none'}",
                          f"The spine tells: {'; '.join(letter_.get('spine') or []) or 'nothing'}",
                          f"Opening used: {letter_.get('opening') or 'none'}",
                          f"Closing used: {letter_.get('closing') or 'none'}"])
    return "\n".join([f"Main story: {letter_.get('story') or 'none'}", f"Opening used: {letter_.get('opening') or 'none'}",
                      f"Closing used: {letter_.get('closing') or 'none'}"])


def printed_bullets(conn: sqlite3.Connection, corpus: Corpus, application: dict, posting: dict) -> list[dict]:
    """The bullets on the page tailored for this posting (choice 1), each {id, role, text} as it prints; [] with no
    page, or none whose reply was kept."""
    if not application.get("resume_path"):
        return []
    reply = page_reply(conn, posting["id"], application["resume_path"])
    if not reply:
        return []
    role = printed_role(corpus)
    return [{"id": b["id"], "role": role(b["id"]), "text": printed(corpus, b)}
            for b in reply.get("bullets") or [] if b.get("id") in corpus.bank]


def bullets_field(bullets: list[dict]) -> str:
    return "\n".join(f"- {b['id']} ({b['role']}): {b['text']}" for b in bullets) or "none"


def used_by(drafts: dict) -> dict:
    """The stories, openings and closings of the drafts kept on this form that the form read planned, by key: what a
    redraft of another question may not use again (Fable 2.1, across the form)."""
    out = {}
    for key, d in drafts.items():
        plan = (d or {}).get("form_plan")
        if not plan or plan.get("his"):
            continue
        sid = (plan.get("story") or {}).get("id")
        oid = questions_mod().opening_id((plan.get("opening") or {}).get("id") or "none")
        out[key] = {"stories": [sid] if sid and sid != "none" else [],
                    "openings": [oid] if oid != "none" else [],
                    "closings": [plan["closing"]] if plan.get("closing") not in (None, "", "none") else []}
    return out


def sent_kinds(kinds: list[str]) -> list[str]:
    """A question's kinds as the form read and the writer read them: one with both company_interest and working_there
    is sent as working_there (Fable 2.1)."""
    if "company_interest" in kinds and "working_there" in kinds:
        return [k for k in kinds if k != "company_interest"]
    return list(kinds)


# ------------------------------------------------------------- the writer's brief, from the plan alone (Fable 2.2)

def mind_closing(plan: dict, texts: dict, domain: dict) -> tuple[str | None, str | None]:
    """(the closing's id, its text as said) for a plan, or (None, None): `closing` with its slot filled by the plan's
    domain; dropped, never filled with "your domain", when the posting names no field (Fable's open question 8)."""
    c = plan.get("closing")
    if c not in ("closing", "wants_next") or c not in texts:
        return None, None
    if c == "closing":
        words = " ".join((domain.get("words") or "").split())
        if not words:
            return None, None
        return c, topics_mod().filled(texts[c], words)
    return c, texts[c]["text"]


def mind_brief(entry: dict, texts: dict, mat: dict, domain: dict, parts: dict) -> str:
    """One planned question's block in wording m's {questions} (Fable 2.2): the question, its length and kinds, the
    lines jev_question.md unlocked, and its plan with only the material the plan names."""
    f, plan = entry["field"], entry["form_plan"]
    q = lambda t: json.dumps(" ".join(str(t).split()), ensure_ascii=False)   # noqa: E731
    lines = [f"key: {f['name']}", f"question: {q(f['label'])}"]
    if (f.get("description") or "").strip():
        lines.append(f"help: {q(f['description'][:1500])}")
    lines += [f"length: {limit_words(topic_limit(f, entry))}",
              f"asks: {', '.join(entry['kinds']) or 'nothing in particular'}"]
    if entry.get("allowed_names"):
        lines.append("names: tools and models may be named")
    if entry.get("team"):
        lines.append("team: the answer may say what teammates did")
    part = parts.get(plan.get("job_part") or "")
    lines.append(f"job part: {part['part'] if part else 'none'}")
    oid = questions_mod().opening_id((plan.get("opening") or {}).get("id") or "none")
    lines.append(f"opening: {oid} {q(texts[oid]['text'])}" if oid in texts else "opening: none")
    lines.append(f"say: {(plan.get('opening') or {}).get('say') or 'none'}")
    interests = {i["id"]: i for i in mat["interests"]}
    iid = plan.get("interest")
    lines.append(f"interest: {iid} {q(interests[iid]['text'])}" if iid in interests else "interest: none")
    story = plan.get("story") or {}
    sid = story.get("id") or "none"
    lines.append(f"story: {sid}")
    lines.append(f"  point: {story.get('point') or 'none'}")
    by_topic = {t["id"]: t for t in mat["topics"]}
    if sid.startswith("topic:") and sid[6:] in by_topic:
        t = by_topic[sid[6:]]
        lines += [f"  {b}: {t['beats'][b]}" for b in BEATS if (t.get("beats") or {}).get(b)]
        lines.append(f"  figure: {story.get('figure') or 'none'}")
        lines.append(f"  names: {_quoted(t.get('names') or [])}")
        if entry.get("allowed_names"):
            lines.append(f"  names_when_asked: {_quoted(t.get('names_when_asked') or [])}")
        lines.append(f"  leave_out: {t.get('leave_out') or 'nothing'}")
    elif sid in texts:
        lines.append(f"  {q(texts[sid]['text'])}")
        if texts[sid]["kind"] in ("hard", "jobigent") and sid != "jobigent:why" and "jobigent:why" in texts:
            lines.append(f"  what Jobigent is: jobigent:why {q(texts['jobigent:why']['text'])}")
    mentions = []
    for m in plan.get("mention") or []:
        if m == "jobigent" and "jobigent:why" in texts:
            mentions.append(f"jobigent, what Jobigent is: jobigent:why {q(texts['jobigent:why']['text'])}")
        elif m.startswith("topic:") and m[6:] in by_topic:
            mentions.append(f"{m} {q((by_topic[m[6:]].get('beats') or {}).get('what') or by_topic[m[6:]].get('name'))}")
    lines.append(f"mention: {'; '.join(mentions) or 'none'}")
    cid, said = mind_closing(plan, texts, domain)
    lines.append(f"closing: {cid} {q(said)}" if cid else "closing: none")
    return "\n".join(lines)


def mind_fields(entries: list[dict], ctx: dict, mat: dict, texts: dict, read: dict, revision: str,
                note: str | None) -> dict:
    """wording m's fields, and nothing else (Fable 2.2): his rewrites and voice passages above the mark, the job's name
    and title and each planned question's block below it. Never a topic the plan left out, the posting, the company's
    notes, the printed page, the ledger, the story bank, candidate.md or a profile value."""
    reply = read.get("reply") or {}
    parts = {p["key"]: p for p in reply.get("parts") or []}
    return {"rewrites": rewrites_field(mat), "voice": voice_field(mat), "company": ctx["company"] or "the company",
            "title": ctx["title"],
            "questions": "\n\n".join(mind_brief(e, texts, mat, reply.get("domain") or {}, parts) for e in entries),
            "revision": revision, "note": note_field(note)}


# ------------------------------------------------------------- Python's checks of an answer by wording m (Fable 2.2)

def mind_parts(answer: dict) -> tuple[list[dict], list[str]]:
    """The answer's sentences, split as topic_parts splits, matched in order to its `sentences` list: each {text, part,
    source, topics, beat, interest, job, paragraph}; and the match's failures."""
    said = [(n, x) for n, para in enumerate(paragraphs(answer.get("text") or "")) for x in stories.split(para)]
    listed = answer.get("sentences") or []
    parts, fails = [], []
    for i, (n, x) in enumerate(said):
        if i < len(listed):
            e = listed[i]
            parts.append({"text": x, "part": e.get("part"), "source": e.get("source") or "own",
                          "topics": list(e.get("topics") or []), "beat": e.get("beat"), "interest": e.get("interest"),
                          "job": bool(e.get("job")), "paragraph": n})
        else:
            fails.append(f"sentence {i + 1} ('{x}') has no entry in sentences")
    if len(listed) > len(said):
        fails.append(f"sentences lists {len(listed)} entries for the text's {len(said)} sentences")
    return parts, fails


def mind_allowed(plan: dict, texts: dict, domain: dict) -> dict:
    """The texts of his a planned answer may quote, by id, each as said: its opening, its story when that is a text of
    his, his text on why he built Jobigent beside a Jobigent story or mention, and its closing, its slot filled."""
    out = {}
    oid = questions_mod().opening_id((plan.get("opening") or {}).get("id") or "none")
    if oid in texts:
        out[oid] = texts[oid]["text"]
    sid = (plan.get("story") or {}).get("id") or "none"
    if sid in texts:
        out[sid] = texts[sid]["text"]
    if ((sid in texts and texts[sid]["kind"] in ("hard", "jobigent")) or "jobigent" in (plan.get("mention") or [])) \
            and "jobigent:why" in texts:
        out["jobigent:why"] = texts["jobigent:why"]["text"]
    cid, said = mind_closing(plan, texts, domain)
    if cid:
        out[cid] = said
    return out


def check_mind_answer(entry: dict, answer: dict | None, *, texts: dict, domain: dict, mat: dict, ctx: dict,
                      corpus: Corpus, reader: ledger.Reading | None = None) -> list[str]:
    """Every check Python makes of one answer by wording m (Fable 2.2), its failures in plain words, [] when it passes.
    A sentence with a text's id as its source is word for word a sentence of that text, in its order, and only of a text
    the plan gave; it is approved text (rule 5, issue 986) and held to nothing more. A sentence of
    the writer's own is held as today: its topics' projects (ledger.check_generated), their names, no long dash and the
    tells, no eight words copied from the posting; on `jobigent`, to job-agent with no number; citing nothing, no number
    and no technology. An answer whose plan gave a form: story and no say line holds none of its own; the writer's own
    sentences hold at most one figure, the plan's; none says PhD, doctoral or doctorate. An empty answer is no failure:
    it is his to answer."""
    f, plan = entry["field"], entry["form_plan"]
    text = draft_text(answer or {})
    parts, fails = mind_parts(answer or {})
    allowed = mind_allowed(plan, texts, domain)
    story = plan.get("story") or {}
    sid = story.get("id") or "none"
    told_ok = {m[6:] for m in [sid, *(plan.get("mention") or [])] if m.startswith("topic:")}
    jobigent_ok = sid.split(":", 1)[0] in ("hard", "jobigent") or "jobigent" in (plan.get("mention") or [])
    by_topic = {t["id"]: t for t in mat["topics"]}
    projects = {p["id"]: p for p in corpus.ledger["projects"]}
    masked = (ctx["company"], ctx["title"])
    every = every_tech(corpus)
    known = " ".join([ctx["text"], ctx["company"] or "", ctx["title"] or "",
                      ledger.known_names(list(projects.values()), corpus.ledger, True)]).lower()
    interests = {i["id"] for i in mat["interests"] if i.get("enabled", True) is not False}
    figure = (story.get("figure") or "").strip()
    last: dict[str, int] = {}
    own_figures = 0
    for p in parts:
        x = p["text"]
        if p["part"] not in MIND_PARTS:
            fails.append(f"'{x}' is in the part {p['part']!r}, not one of {', '.join(MIND_PARTS)}")
        if p["source"] != "own":                     # his text: word for word, in his order, only one the plan gave
            src = p["source"]
            if src not in allowed:
                fails.append(f"'{x}' gives {src} as its source, which its plan doesn't give")
                continue
            said = topics_mod().own_sentences({"text": allowed[src]})
            flat = stories.flat(x)
            at = next((i for i, s in enumerate(said) if s == flat and i > last.get(src, -1)), None)
            if at is None:
                fails.append(f"'{x}' is not word for word a sentence of {src}, in its order" if flat in said
                             else f"'{x}' is not word for word a sentence of {src}")
                continue
            last[src] = at                           # approved text (rule 5, issue 986): word for word is the check
            continue
        bare = _masked(x, masked)
        if NOT_PHD.search(x):
            fails.append(f"'{x}' says {NOT_PHD.search(x)[0]}, and his words are \"my research at Tidewater\"")
        if p["interest"] is not None and (p["interest"] not in interests or p["interest"] != plan.get("interest")):
            fails.append(f"'{x}' states the interest {p['interest']}, which its plan doesn't give")
        if p["beat"] is not None and p["beat"] not in BEATS:
            fails.append(f"'{x}' tells the beat {p['beat']!r}, not one of {', '.join(BEATS)}")
        cited = [t for t in p["topics"] if t != "jobigent"]
        if bad := [t for t in cited if t not in told_ok or t not in by_topic]:
            fails.append(f"'{x}' cites {', '.join(bad)}, which its plan doesn't give")
        if "jobigent" in p["topics"] and not jobigent_ok:
            fails.append(f"'{x}' says what Jobigent is, and its plan tells no Jobigent story")
        told = [by_topic[t] for t in cited if t in by_topic and t in told_ok]
        if "jobigent" in p["topics"]:                # held to job-agent, no number
            ja = [projects[questions_mod().JOBIGENT_PROJECT]] if questions_mod().JOBIGENT_PROJECT in projects else []
            fails += [e.split(": ", 1)[-1] for e in ledger.check_generated(
                f["name"], x, ja, ledger=corpus.ledger, inventory=corpus.inventory, waivable=corpus.waivable,
                known_extra=" ".join([*masked, SELF]), reader=reader, answer=True)]
            if left := topics_mod()._numbers(bare, ledger.known_names(ja, corpus.ledger, True)):
                fails.append(f"'{x}' holds '{left[0]}', and a sentence on Jobigent holds no number")
        if told:
            backers = [projects[pid] for t in told for pid in t.get("projects") or [] if pid in projects]
            fails += [e.split(": ", 1)[-1] for e in ledger.check_generated(
                f["name"], x, backers, ledger=corpus.ledger, inventory=corpus.inventory, waivable=corpus.waivable,
                known_extra=" ".join([*masked, SELF, *(n for t in told for n in [*(t.get("names") or []),
                                                                              *(t.get("names_when_asked") or [])])]),
                reader=reader, answer=True)]
            names_known = ledger.known_names(backers, corpus.ledger, True)
            n, rest = figure_hits(bare, [figure] if figure else [])
            own_figures += n
            if left := topics_mod()._numbers(rest, names_known):
                fails.append(f"'{x}' holds '{left[0]}', which is not its plan's figure")
            names = {nm.lower() for t in told for nm in [*(t.get("names") or []),
                                                          *((t.get("names_when_asked") or []) if entry.get("allowed_names") else [])]}
            names |= {term.lower() for t in told for term in tech_in(" ".join((t.get("beats") or {}).values()), every)}
            fails += [f"'{x}' names {term}, which isn't among {', '.join(t['id'] for t in told)}'s names"
                      for term in tech_in(bare, every) if term.lower() not in names]
        elif "jobigent" not in p["topics"]:          # citing nothing: no number and no technology
            if left := topics_mod()._numbers(NOT_TOLD.sub(" ", bare), known):
                fails.append(f"'{x}' holds the number {left[0]} and cites no topic")
            fails += [f"'{x}' names {term} and cites no topic" for term in tech_in(bare, every)]
    own = [p for p in parts if p["source"] == "own"]
    if sid.startswith("form:") and not ((plan.get("opening") or {}).get("say") or "").strip() and own:
        fails.append(f"its story is his text {sid} with no say line, and it holds {len(own)} sentence"
                     f"{'s' if len(own) > 1 else ''} of the writer's own")
    if own_figures > 1:
        fails.append(f"{own_figures} figures in the writer's own sentences, over the one its plan allows")
    own_text = " ".join(p["text"] for p in own)
    uncited = " ".join(p["text"] for p in own if not p["topics"])
    if uncited:
        fails += [f"names {nm}, which neither the job description nor the ledger holds"
                  for nm in unknown_names(uncited, known, reader)]
    if own_text and (copied := echoed(own_text, ctx["text"])):
        fails.append(f"copies {ECHO_WORDS} words in a row from the job description ('{copied}')")
    if own_text:
        fails += [f"{h['rule']} ('{h['token']}')" for h in
                  ai_tells.check_ai_tells([{"where": f["name"], "text": own_text, "kind": "answer"}], kind="answer")["hard"]]
    if text:
        limit = topic_limit(f, entry)
        fails += over_limit({**length_of(text), "sentences": sentence_count(text)}, limit)
    return list(dict.fromkeys(fails))


# ------------------------------------------------------------- the drafts

def mind_draft(entry: dict, answer: dict | None, n: int, *, texts: dict, domain: dict, mat: dict, ctx: dict,
               corpus: Corpus, read) -> dict:
    """One planned question's draft from one reply, checked: its text and counts, each sentence's part, source, topics,
    beat, interest and job, the projects its topics rest on, its voice report, pass and failures, the marks, and the
    plan it was written from (`form_plan`). An empty answer is his to answer, `writer_declined`."""
    f, g = entry["field"], entry.get("gate") or {}
    body = draft_text(answer) if answer else ""
    if not body:
        return {**manual_draft(entry, ctx, DECLINED), "form_plan": entry["form_plan"]}
    failures = ledger.batched(ledger.Reading(read), lambda reader: check_mind_answer(
        entry, answer, texts=texts, domain=domain, mat=mat, ctx=ctx, corpus=corpus, reader=reader))
    parts = mind_parts(answer)[0]
    by_topic = {t["id"]: t for t in mat["topics"]}
    told = sorted({t for p in parts for t in p["topics"] if t in by_topic})
    plan = entry["form_plan"]
    mark = QUESTION_MARKS.get(g.get("mark"))
    sid = (plan.get("story") or {}).get("id") or ""
    interests = {i["id"]: i for i in mat["interests"]}
    view = lambda i, name: {"id": i, "name": name, "section": None, "close": None}   # noqa: E731
    return {"label": f["label"], "group": f["group"], "text": body, "body": body, **length_of(body),
            "sentences": sentence_count(body), "topics": told,
            "projects": sorted({pid for t in told for pid in (by_topic.get(t) or {}).get("projects") or []}),
            "sources": [{k: p[k] for k in ("text", "part", "source", "topics", "beat", "interest", "job")} for p in parts],
            "voice": {**voice_of(body, f), "stock_phrases": ai_tells.stock_phrases(body, ai_tells.load_exempt())},
            "passed": not failures, "failures": failures, "pass": n, "limit": topic_limit(f, entry),
            "state": "drafted", "reason": None, "mark": mark if mark == "part_yours" else None,
            "lacks": g.get("quote") if mark == "part_yours" else None, "asks_link": bool(g.get("link_line")),
            "topic": view(sid[6:], by_topic[sid[6:]].get("name")) if sid.startswith("topic:") and sid[6:] in by_topic
            else None,
            "interest": view(plan["interest"], interests[plan["interest"]]["text"])
            if plan.get("interest") in interests else None,
            "research": research_view(ctx), "notes": [],
            "parks": bool(f.get("required")) and g.get("state") == "partial", **plan_record(entry),
            "form_plan": plan}


def whole_form_text(plan: dict, texts: dict) -> bool:
    """Whether a plan is one of his `form_answers` texts as the whole answer (issue 986): its story `form:<id>`, his,
    and no opening, say line, interest, mention or closing beside it."""
    sid = (plan.get("story") or {}).get("id") or ""
    opening = plan.get("opening") or {}
    return (not plan.get("his") and sid.startswith("form:") and sid in texts
            and (opening.get("id") or "none") == "none" and not (opening.get("say") or "").strip()
            and (plan.get("interest") or "none") == "none" and not plan.get("mention")
            and (plan.get("closing") or "none") == "none")


def own_text_answer(entry: dict, texts: dict) -> dict:
    """A personal question's answer made in Python from his form_answers text the plan names, word for word, each
    sentence's source that text (issue 986): what wording m would return, with no call."""
    sid = entry["form_plan"]["story"]["id"]
    text = texts[sid]["text"]
    return {"key": entry["field"]["name"], "text": text,
            "sentences": [{"part": "story", "source": sid, "topics": [], "beat": None, "interest": None, "job": False}
                          for _ in topics_mod().own_sentences(texts[sid])]}


def his_draft(entry: dict, ctx: dict, reason: str, *, sentence: str | None = None, quote: str | None = None) -> dict:
    """A question left to him under wording m: no text, the card's reason, a required one parking (rule 2)."""
    g = {**(entry.get("gate") or {}), "reason": reason, "parks": bool(entry["field"].get("required"))}
    g.pop("sentence", None)
    if quote and reason == "not_in_material":        # the card's sentence ends with the words lacks quotes (§2.6)
        sentence = f"{reason_sentence(reason)} \"{quote}\""
    if sentence:
        g["sentence"] = sentence
    if quote:
        g["quote"] = quote
    out = manual_draft({**entry, "gate": g}, ctx, reason)
    if quote:
        out["lacks"] = quote
    if entry.get("form_plan") is not None:
        out["form_plan"] = entry["form_plan"]
    return out


def mind_voice(conn: sqlite3.Connection, job_id: int, entry: dict, draft: dict, pol: dict) -> list[str]:
    """His voice rules on the writer's own sentences of a passing draft (§4, His voice rules; jev_rules.md): a sentence
    Jev reads as breaking a rule is a failure, as it is in every written section; his own sentences are his and are not
    read. A call that fails decides nothing for its sentence."""
    own = [s["text"] for s in draft.get("sources") or [] if s.get("source") == "own"]
    if not own:
        return []
    f = entry["field"]
    rules = voice.read_rules(conn, job_id, "\n".join(own), "cover_letter" if f["group"] == COVER else "answer",
                             f["label"], team_asked=bool(entry.get("team")), pol=pol)
    return [f"'{r['text']}' breaks his voice rule: {x['says']}" for r in rules["sentences"] for x in r["failed"]]


def mindset_answer(conn: sqlite3.Connection, job_id: int, application: dict, posting: dict, form: dict,
                   asked: list[dict], *, mode: str, payload: dict, done: dict, company: str, finishing: bool,
                   share: dict | None = None) -> dict:
    """The written questions under policy.answer_writer mindset (issue 971; §2.6, The form questions: the form read and
    wording m): the settings checked before anything is paid; each question classified and gated as today; a personal
    question and one asking company_interest alone left to him (choice 4); the rest read by the form read, two calls at
    most; the planned answers drafted in one call of wording m, checked in Python, and rewritten once, told why (rule 8:
    never a third pass). A draft still failing parks; a required question left to him parks too (rule 2)."""
    q = questions_mod()
    pol = llm.policy()
    if missing := llm.answer_entry_errors(pol) + llm.form_read_entry_errors(pol):
        store_form(conn, application["id"], {**form, "note": MISSING_LINE.format(missing=" or ".join(missing))})
        return {**done, "drafted": 0, "not_drafted": "settings", "missing": missing}
    corpus, mat = Corpus(), topic_material()
    texts = topics_mod().own_texts(mat)
    before = application["form_drafts"] or {}
    note = (payload.get("note") or "")[:NOTE_CHARS] if mode == "one" else None
    others = {k: d for k, d in (before.get("fields") or {}).items() if k not in {f["name"] for f in asked}} \
        if mode == "one" else {}
    drafts: dict = dict(before.get("fields") or {}) if finishing else {}
    calls = list(before.get("llm_call_ids") or []) if finishing else []
    todo = unfinished(before, asked) if finishing else list(asked)
    ctx = {**writer_context(conn, job_id, posting, company), "posting": posting, "fields": form.get("fields") or []}
    level = before.get("level") if finishing and before.get("level") else None
    if level is None:
        early_on = any(t.get("only_for") == "early_career" for t in q.form_topics(mat))
        level = q.level(conn, job_id, {**dict(posting), "title": ctx["title"], "jd_text": ctx["text"]},
                        ctx["sections"]) if early_on and todo else {"early_career": False, "by": "not asked", "p": None}
    early = bool(level.get("early_career"))
    gate_ctx = {"company": ctx["company"], "title": ctx["title"], "sections": ctx["sections"], "notes": ctx["notes"],
                "yc": ctx["yc"], "level": level}
    entries, sending = [], []
    for f in todo:                                   # classified and gated as today (jev_question.md, the gate)
        found = q.classify(conn, job_id, f, company=ctx["company"], title=ctx["title"])
        e = {"field": f, "group": f["group"], "route": found.get("route") or "job", "kinds": list(found["kinds"]),
             "classified": found, "gate": {"state": found.get("state")}, "topic": None, "topics": [], "interest": None,
             "working_interest": None, "allowed_names": bool(found.get("names")),
             "team": bool(found.get("who_did_what")), "form_plan": None}
        entries.append(e)
        if found["state"] != "ask":                  # left by the classifier: a link, a fact, an optional one
            e["gate"] = q.gate(conn, job_id, f, found, gate_ctx, mat)
            e["state"] = "manual"
            continue
        if e["kinds"] == ["company_interest"]:     # choice 4: his
            e["state"], e["yours"] = "his", MIND_YOURS
            continue
        if e["route"] == "personal":                 # issue 986: read, and planned only from his own texts
            e["kinds"], e["passed_gate"], e["state"] = sent_kinds(found["kinds"]), False, "read"
            sending.append(e)
            continue
        g = q.gate(conn, job_id, f, found, gate_ctx, mat)
        e["gate"] = g
        if g["state"] == "left":
            e["state"] = "manual"
            continue
        e["kinds"] = sent_kinds(list(g.get("kinds") or found["kinds"]))
        e["passed_gate"] = g["state"] in ("draft", "partial")
        e["state"] = "read"
        sending.append(e)
    page = printed_bullets(conn, corpus, application, posting)
    letter_ = letter_uses({**(before.get("fields") or {}), **(db.get(conn, "application", application["id"])
                                                              ["form_drafts"] or {}).get("fields", {})})
    kept = used_by({**others, **{k: d for k, d in drafts.items() if k not in {e["field"]["name"] for e in entries}}})
    read: dict = {"reply": None, "llm_call_ids": [], "tries": 0, "problems": [], "by_plan": {}, "his_all": False}
    if sending:
        posting_text = mindset_mod().posting_text(ctx["text"])["text"]
        sent = [{"key": e["field"]["name"], "label": e["field"]["label"], "description": e["field"].get("description"),
                 "length": limit_words(topic_limit(e["field"], e)), "kinds": e["kinds"], "gate_passed": e["passed_gate"],
                 "names": e["allowed_names"], "team": e["team"]} for e in sending]
        fields_ = q.form_read_fields(mat, texts, company=ctx["company"], title=ctx["title"],
                                     level=q.EARLY if early else q.NOT_EARLY, posting=posting_text,
                                     bullets=bullets_field(page), letter=letter_field(letter_),
                                     questions="\n\n".join(q.form_question_lines(x) for x in sent))
        check = lambda reply: q.form_read_problems(   # noqa: E731
            reply, questions=sent, material=mat, texts=texts, posting=posting_text, early=early,
            bullet_ids={b["id"] for b in page}, letter=letter_, used=kept)
        read = q.read_form(conn, job_id, fields_, check)
        calls += read["llm_call_ids"]
    plans = {p["key"]: p for p in (read.get("reply") or {}).get("plans") or []}
    for e in sending:
        key = e["field"]["name"]
        e["form_plan"] = plans.get(key)
        if read["his_all"] or key in read["by_plan"] or e["form_plan"] is None:
            e["state"], e["yours"] = "his", DECLINED  # after two failed form reads, his (choice 2; open question 9)
        elif e["route"] == "personal":               # issue 986: his form_answers text whole, or his (Dec 2)
            e["state"] = OWN_TEXT if whole_form_text(e["form_plan"], texts) else "his"
            e["yours"] = None if e["state"] == OWN_TEXT else MIND_YOURS
        elif e["form_plan"].get("his"):
            e["state"], e["yours"] = "his", "not_in_material"
        else:
            e["state"] = "draft"
    for e in entries:
        key = e["field"]["name"]
        if e["state"] == OWN_TEXT:                   # issue 986: his text, word for word, no writer call
            d = mind_draft(e, own_text_answer(e, texts), 1, texts=texts, domain={}, mat=mat, ctx=ctx, corpus=corpus,
                           read=lambda todo_: read_names(conn, job_id, todo_))
            if d.get("passed"):
                drafts[key] = {**d, "own_text": e["form_plan"]["story"]["id"]}
                continue
            e["state"], e["yours"] = "his", MIND_YOURS   # his text doesn't fit the question's length: his
        if e["state"] == "manual":
            drafts[key] = manual_draft(e, ctx)
        elif e["state"] == "his":
            quote = None
            if e["yours"] == "not_in_material":      # a plan that is his goes on to answer_lacks.md, as a gate refusal does
                g = e["gate"]
                quote = g.get("quote") if g.get("reason") == "not_in_material" else q.lacks(
                    conn, job_id, e["field"], q.gate_state(e["field"], gate_ctx, e["kinds"], mat), pol)
            drafts[key] = his_draft(e, ctx, e["yours"], quote=quote)
    drafting = [e for e in entries if e["state"] == "draft"]
    readn = lambda todo_: read_names(conn, job_id, todo_)   # noqa: E731
    revision = redraft_revision(others) if mode == "one" else "none"
    order = [f["name"] for f in asked]
    domain = (read.get("reply") or {}).get("domain") or {}
    got = None
    unread_why = llm.voice_entry_errors(pol)
    form_record = {k: (read.get("reply") or {}).get(k) for k in ("job", "kinds", "parts", "matches", "domain")} | {
        k: read.get(k) for k in ("model", "prompt_hash", "llm_call_ids", "tries", "problems", "by_plan",
                                 "first_problems", "his_all")}

    def stored() -> dict:
        out = {"page": application["resume_path"], "writer": "mindset",
               "model": got.model if got else before.get("model"),
               "prompt_hash": got.prompt_hash if got else before.get("prompt_hash"), "at": db.now(conn),
               "llm_call_ids": calls, "passes": n, "level": level, "research": research_view(ctx),
               "form_read": form_record if sending else before.get("form_read"),
               "fields": {k: drafts[k] for k in order if k in drafts}}
        return joined(conn, application["id"], redrafted(before, out, note) if mode == "one" else out, "mindset", share)

    n = 0
    for n in range(1, ANSWER_PASSES + 1 if drafting else 1):
        fm = mind_fields(drafting, ctx, mat, texts, read, revision, note)
        got = llm.call(ANSWER_PROMPT, conn=conn, job_id=job_id, reply=MindReply, wording=MIND_WORDING,
                       rewrites=fm["rewrites"], voice=fm["voice"], company=fm["company"], title=fm["title"],
                       questions=fm["questions"], revision=fm["revision"], note=fm["note"])
        calls.append(got.llm_call_id)
        by_key = {a["key"]: a for a in got.fields["answers"]}
        for e in drafting:
            drafts[e["field"]["name"]] = mind_draft(e, by_key.get(e["field"]["name"]), n, texts=texts, domain=domain,
                                                    mat=mat, ctx=ctx, corpus=corpus, read=readn)
        for key, extra in form_failures({**others, **drafts}, [*others, *order]).items():
            if key in drafts and extra:
                drafts[key] = {**drafts[key], "failures": list(dict.fromkeys([*drafts[key]["failures"], *extra])),
                               "passed": False}
        for e in drafting:                           # his voice rules on the writer's own sentences (§4)
            d = drafts[e["field"]["name"]]
            if d.get("passed") and d.get("state") == "drafted" and not unread_why:
                if broken := mind_voice(conn, job_id, e, d, pol):
                    drafts[e["field"]["name"]] = {**d, "failures": broken, "passed": False}
        with db.transaction(conn):                   # each pass stored, so passing drafts stay whatever comes next
            db.update(conn, "application", application["id"], {"form_drafts": stored(), "form": {**form, "note": None}})
        failing = [e for e in drafting if not drafts[e["field"]["name"]]["passed"]]
        if not failing:
            break
        drafting = failing
        revision = topics_revision(drafts, [e["field"]["name"] for e in failing], others)
    if unread_why:
        for e in entries:
            d = drafts.get(e["field"]["name"]) or {}
            if e["state"] == "draft" and d.get("passed") and d.get("state") == "drafted":
                drafts[e["field"]["name"]] = {**d, "second_read": SKIPPED_READ.format(missing=" or ".join(unread_why))}
    with db.transaction(conn):
        db.update(conn, "application", application["id"], {"form_drafts": stored(), "form": {**form, "note": None}})
    left = [f for f in asked if not (drafts.get(f["name"]) or {}).get("passed")]
    result = {**done, "drafted": sum(1 for e in entries if e["state"] in ("draft", OWN_TEXT)),
              "passed": sum(1 for f in asked if (drafts.get(f["name"]) or {}).get("passed")
                            and drafts[f["name"]].get("state") == "drafted"),
              "manual": sum(1 for f in asked if (drafts.get(f["name"]) or {}).get("state") == "manual"),
              "calls": len(calls), "writer": "mindset", "form_read": read.get("tries", 0)}
    if left:                                         # never a third pass: the failing ones wait for him (rule 8)
        listed = [{"name": f["name"], "label": f["label"], "failures": drafts[f["name"]]["failures"]} for f in left]
        why = (f"{len(left)} of {len(asked)} drafts didn't pass after the rewrite; the drafts that passed are stored. "
               + " ".join(f"{x['label']}: {'; '.join(x['failures'])}." for x in listed))
        raise jobs.NeedsInput(CHECKS_FAILED, detail={"why": why, "failed": listed, **result})
    if yours := [f for f in asked if (drafts.get(f["name"]) or {}).get("parks")]:   # rule 2: a required one is his
        why = (f"{len(yours)} required written question{'s are' if len(yours) > 1 else ' is'} yours to answer: "
               + " ".join(f"{f['label']}." for f in yours))
        raise jobs.NeedsInput(TOPIC_PARK, detail={"why": why, "yours": [f["name"] for f in yours], **result})
    return result

# ---------------------------------------------------------------- the mindset letter (issue 972)
#
# §2.6, The mindset writer: the letter (Fable's revision 2 of Dec 6, keys/writer-shape-dec6/CHANGES.md section 3; the
# prompts letter_judgment.md, letter_mindset_judgment.md and letter_write.md used as given). Under policy.letter_writer
# mindset, which only answer_writer mindset takes, a form's cover letter is made from the two reads of the posting (or
# the one call, policy.letter_reads one), their plan held to Python's checks (mindset.plan_problems) with one retry, and
# letter_write.md's one call and one rewrite. The letter opens with his opening and ends on his closing, its slot filled
# from the plan's domain, and tells Jobigent in his own texts, each sentence of his checked word for word in his order;
# the writer's own sentences are held to the facts their paragraph cites (rule 5), the figure and names it allows, the
# tells and his voice rules. The plan's opening, closing and main story are then the letter's on the form: the form read
# is told them (letter_uses) and plans none of them again.

LETTER_WRITE_PROMPT = "letter_write"
LETTER_WRITER = "mindset_letter"                     # the writer's name on its drafts, beside wording m's "mindset"
LETTER_PARTS = ("opening", "spine", "support", "close")


class LetterSentence(BaseModel):
    part: str = "spine"                              # opening, spine, support or close
    source: str = "own"                              # own, or the id of his text the sentence is
    facts: list[str] = []                            # the fact ids a sentence of the writer's own rests on, or jobigent


class LetterReply(BaseModel):
    """letter_write.md's reply (§3; revision 2): the letter as plain paragraphs, then one entry a sentence, its part,
    its source and the facts it rests on."""
    text: str
    sentences: list[LetterSentence]


def letter_entry(f: dict) -> dict:
    """The cover letter as the drafts' helpers read a question: its field, its group, no kinds, no gate."""
    return {"field": f, "group": COVER, "route": "job", "kinds": [], "gate": {}, "classified": None, "topic": None,
            "topics": [], "interest": None, "working_interest": None, "allowed_names": False, "team": False}


def letter_parts(answer: dict) -> tuple[list[dict], list[str]]:
    """The letter's sentences, split as the answers' are, matched in order to its `sentences` list: each {text, part,
    source, facts, paragraph}; and the match's failures."""
    said = [(n, x) for n, para in enumerate(paragraphs(answer.get("text") or "")) for x in stories.split(para)]
    listed = answer.get("sentences") or []
    parts, fails = [], []
    for i, (n, x) in enumerate(said):
        if i < len(listed):
            e = listed[i]
            parts.append({"text": x, "part": e.get("part"), "source": e.get("source") or "own",
                          "facts": list(e.get("facts") or []), "paragraph": n})
        else:
            fails.append(f"sentence {i + 1} ('{x}') has no entry in sentences")
    if len(listed) > len(said):
        fails.append(f"sentences lists {len(listed)} entries for the text's {len(said)} sentences")
    return parts, fails


def _cited(para: dict) -> list[str]:
    ids = [fid for pt in para.get("points") or [] for fid in pt.get("facts") or []]
    return list(dict.fromkeys(ids + list((para.get("rest") or {}).get("facts") or [])))


def check_mind_letter(answer: dict | None, *, reply: dict, texts: dict, sources: dict, field: dict, ctx: dict,
                      corpus: Corpus, reader: ledger.Reading | None = None) -> list[str]:
    """Every check Python makes of a letter by letter_write.md (revision 2, CHANGES 3.3), its failures in plain words,
    [] when it passes. A sentence with a text's id as its source is word for word a sentence of that text, in his order,
    and only of a text the plan gave (`sources`, mindset.letter_sources), and that check is all it is held to: rule 5
    names the three blocks as approved text (issues 986 and 1037). The letter starts with his opening, says all of it and all of his closing,
    which ends it; a text a point gives is said whole or left out whole, and leaving it out is no failure (issue 1061). A sentence of the writer's own cites only facts its paragraph's
    plan cites and is held to them (ledger.check_generated), names only its paragraph's tools, says no number but its
    paragraph's figure, and never PhD, doctoral or doctorate; on `jobigent`, held to job-agent with no number; citing
    nothing, no number and no technology. Then the tells and rule 4, no eight words copied from the posting, the
    length, both its ends, a target with its leeway when the form states none (checked_limit)."""
    plan = reply.get("plan") or {}
    paras: dict[str, dict] = {}
    for para in plan.get("paragraphs") or []:
        paras.setdefault(para.get("part"), para)
    body = draft_text(answer or {})
    parts, fails = letter_parts(answer or {})
    projects = {p["id"]: p for p in corpus.ledger["projects"]}
    index = {f["id"]: p["id"] for p in corpus.ledger["projects"] for f in p.get("facts") or []}
    masked = (ctx["company"], ctx["title"])
    every = every_tech(corpus)
    known = " ".join([ctx["text"], ctx["company"] or "", ctx["title"] or "",
                      ledger.known_names(list(projects.values()), corpus.ledger, True)]).lower()
    last: dict[str, int] = {}
    seen: dict[str, set] = {}
    figures: Counter = Counter()
    for p in parts:
        x, src = p["text"], p["source"]
        if p["part"] not in LETTER_PARTS:
            fails.append(f"'{x}' is in the part {p['part']!r}, not one of {', '.join(LETTER_PARTS)}")
        if src != "own":                             # his text: word for word, in his order, only one the plan gave
            if src not in sources:
                fails.append(f"'{x}' gives {src} as its source, which its plan doesn't give")
                continue
            said = topics_mod().own_sentences({"text": sources[src]})
            flat = stories.flat(x)
            at = next((i for i, t in enumerate(said) if t == flat and i > last.get(src, -1)), None)
            if at is None:
                fails.append(f"'{x}' is not word for word a sentence of {src}, in its order" if flat in said
                             else f"'{x}' is not word for word a sentence of {src}")
                continue
            last[src] = at                           # approved text (rule 5): word for word is all (issue 1037)
            seen.setdefault(src, set()).add(at)
            continue
        bare = _masked(x, masked)
        if NOT_PHD.search(x):
            fails.append(f"'{x}' says {NOT_PHD.search(x)[0]}, and his words are \"my research at Tidewater\"")
        para = paras.get(p["part"]) or {}
        allowed = _cited(para)
        cited = [fid for fid in p["facts"] if fid != "jobigent"]
        if bad := [fid for fid in cited if fid not in allowed]:
            fails.append(f"'{x}' cites {', '.join(bad)}, which its paragraph's plan doesn't cite")
        if "jobigent" in p["facts"]:                 # the one sentence on what Jobigent is: job-agent, no number
            if not any(mindset_mod().letter_text(" ".join(str(pt.get("text") or "").split()), texts)
                       for pt in para.get("points") or []):
                fails.append(f"'{x}' says what Jobigent is, and its paragraph tells none of his texts on Jobigent")
            ja = [projects[topics_mod().JOBIGENT_PROJECT]] if topics_mod().JOBIGENT_PROJECT in projects else []
            fails += [e.split(": ", 1)[-1] for e in ledger.check_generated(
                field["name"], x, ja, ledger=corpus.ledger, inventory=corpus.inventory, waivable=corpus.waivable,
                known_extra=" ".join([*masked, SELF]), reader=reader, answer=True)]
            if left := topics_mod()._numbers(bare, ledger.known_names(ja, corpus.ledger, True)):
                fails.append(f"'{x}' holds '{left[0]}', and a sentence on Jobigent holds no number")
        backers = [projects[pid] for pid in dict.fromkeys(index[fid] for fid in cited if fid in index)]
        if backers:
            names = [str(n) for n in para.get("names") or []]
            fails += [e.split(": ", 1)[-1] for e in ledger.check_generated(
                field["name"], x, backers, ledger=corpus.ledger, inventory=corpus.inventory, waivable=corpus.waivable,
                known_extra=" ".join([*masked, SELF, *names]), reader=reader, answer=True)]
            figure = (para.get("figure") or "").strip()
            n, rest = figure_hits(bare, [figure] if figure else [])
            figures[p["part"]] += n
            if left := topics_mod()._numbers(rest, ledger.known_names(backers, corpus.ledger, True)):
                fails.append(f"'{x}' holds '{left[0]}', which is not its paragraph's figure")
            stated = " ".join(str(f.get("text", "")) for p_ in backers for f in p_.get("facts") or [] if f["id"] in cited)
            allowed_names = {nm.lower() for nm in [*names, *tech_in(stated, every)]}   # its names line, its facts' words
            fails += [f"'{x}' names {term}, which neither its paragraph's names line nor its facts give"
                      for term in tech_in(bare, every) if term.lower() not in allowed_names]
        elif "jobigent" not in p["facts"]:           # citing nothing: no number and no technology
            if left := topics_mod()._numbers(NOT_TOLD.sub(" ", bare), known):
                fails.append(f"'{x}' holds the number {left[0]} and cites no fact")
            fails += [f"'{x}' names {term} and cites no fact" for term in tech_in(bare, every)]
    fails += [f"{n} figures in the {part}, over the one its plan allows" for part, n in figures.items() if n > 1]
    flat_said = [stories.flat(p["text"]) for p in parts]
    oid = mindset_mod().opening_of(plan)
    if oid in sources:                               # all of his opening, first; all of his closing, last
        opening = topics_mod().own_sentences({"text": sources[oid]})
        if flat_said[:len(opening)] != opening:
            fails.append(f"the letter does not start with his opening {oid}, every sentence of it as it stands")
    if "closing" in sources:
        closing = topics_mod().own_sentences({"text": sources["closing"]})
        if flat_said[-len(closing):] != closing:
            fails.append("the letter does not end on his closing, every sentence of it as it stands")
    for tid, at in seen.items():                     # a text of his said whole or left out whole (issue 1061)
        if tid not in (oid, "closing") and len(at) < len(topics_mod().own_sentences({"text": sources[tid]})):
            fails.append(f"says only part of his text {tid}: say it whole, every sentence as it stands, or leave it out whole")
    own = [p for p in parts if p["source"] == "own"]
    own_text = " ".join(p["text"] for p in own)
    uncited = " ".join(p["text"] for p in own if not p["facts"])
    if uncited:
        fails += [f"names {nm}, which neither the job description nor the ledger holds"
                  for nm in unknown_names(uncited, known, reader)]
    if own_text and (copied := echoed(own_text, ctx["text"])):
        fails.append(f"copies {ECHO_WORDS} words in a row from the job description ('{copied}')")
    if own_text:
        fails += [f"{h['rule']} ('{h['token']}')" for h in ai_tells.check_ai_tells(
            [{"where": field["name"], "text": own_text, "kind": "cover_letter"}], kind="cover_letter")["hard"]]
    if body:
        limit = checked_limit(topic_limit(field, letter_entry(field)), field)   # within its length, both ends (issue 1061)
        size = {**length_of(body), "sentences": sentence_count(body)}
        fails += over_limit(size, limit)
        fails += [f"{size[unit]} {unit}, under the cover letter's {cap['min']}" for unit, cap in limit_caps(limit).items()
                  if unit != "sentences" and cap.get("min") and size[unit] < cap["min"]]
    return list(dict.fromkeys(fails))


def letter_reads_record(rec: dict) -> dict:
    """What the letter's draft keeps of the reads (`mindset_letter`): each stage's model, effort, prompt hash, calls,
    tries and failures, the reading's job, and the judgment's reply whole, its ideas, pick and plan."""
    def stage(x):
        return {k: x.get(k) for k in ("prompt", "model", "effort", "prompt_hash", "llm_call_id", "calls", "tries",
                                      "problems", "first_problems")} if x else None
    m, j = rec.get("mindset") or {}, rec.get("judgment") or {}
    return {"reads": rec.get("reads"), "text": rec.get("text"), "ledger_hash": rec.get("ledger_hash"),
            "mindset": stage(m), "judgment": stage(j), "failure": rec.get("failure"),
            "job": (m.get("reply") or {}).get("job"), "reply": j.get("reply")}


def mind_letter_draft(f: dict, answer: dict | None, n: int, name: str, *, reads: dict, sources: dict, texts: dict,
                      ctx: dict, corpus: Corpus, read) -> dict:
    """The letter's draft from one reply, checked: the greeting, its paragraphs, the sign-off and his name; its counts,
    each sentence's part, source and facts, the projects they rest on, its voice report, pass and failures, and what it
    keeps of the reads (`mindset_letter`). An empty letter is his to write, `writer_declined`."""
    entry = letter_entry(f)
    body = draft_text(answer) if answer else ""
    if not body:
        return {**manual_draft(entry, ctx, DECLINED), "mindset_letter": reads}
    reply = reads["reply"] or {}
    text = letter(body, name)
    failures = ledger.batched(ledger.Reading(read), lambda reader: check_mind_letter(
        answer, reply=reply, texts=texts, sources=sources, field=f, ctx=ctx, corpus=corpus, reader=reader))
    parts = letter_parts(answer)[0]
    index = {fc["id"]: p["id"] for p in corpus.ledger["projects"] for fc in p.get("facts") or []}
    limit = topic_limit(f, entry)
    return {"label": f["label"], "group": f["group"], "text": text, "body": body,
            **length_of(text if limit["stated"] else body), "sentences": sentence_count(body), "topics": [],
            "projects": sorted({index[fid] for p in parts for fid in p["facts"] if fid in index}),
            "sources": [{k: p[k] for k in ("text", "part", "source", "facts")} for p in parts],
            "voice": {**voice_of(body, f), "stock_phrases": ai_tells.stock_phrases(body, ai_tells.load_exempt())},
            "passed": not failures, "failures": failures, "pass": n, "limit": limit, "state": "drafted",
            "reason": None, "mark": None, "lacks": None, "asks_link": False, "topic": None, "interest": None,
            "research": research_view(ctx), "notes": [], "parks": False, **standard_mark(f), **plan_record(entry),
            "mindset_letter": reads}


def letter_length(draft: dict) -> str | None:
    """Whether a letter is over its length or under it (issue 1061): "over", "under", or None within it, by the limit it
    is checked against (checked_limit)."""
    limit = checked_limit(draft.get("limit") or {}, {"group": draft.get("group") or COVER})
    for unit, cap in limit_caps(limit).items():
        n = draft.get(unit)
        if n is None:
            continue
        if n > cap["max"]:
            return "over"
        if cap.get("min") and n < cap["min"]:
            return "under"
    return None


LETTER_OVER = ("It runs over its length. Leave out whole points, the ones the job leans on least, and keep the rest as "
               "written. Never shorten the points you keep to make it fit.")
LETTER_UNDER = "It runs under its length. Tell one more point the plan gives, whole, and keep the rest as written."


def letter_revision(draft: dict) -> str:
    """What the letter's rewrite is told: its draft and why it failed; a letter over its length, to leave out whole the
    points the job leans on least and keep the rest as written, and one under it, to tell one more planned point
    (issue 1061)."""
    length = {"over": LETTER_OVER, "under": LETTER_UNDER}.get(letter_length(draft) or "")
    return (f"Your letter failed the checks. Rewrite it, keeping every rule.\n\nyour letter: {draft.get('body') or '(none)'}"
            f"\nwhy it failed: {'; '.join(draft.get('failures') or [])}" + (f"\n{length}" if length else ""))


UNWRITTEN = "The letter isn't written yet: its plan is kept, and Run again writes it from that plan."


def unwritten_letter(f: dict, ctx: dict, reads: dict) -> dict:
    """The letter's draft between its reads and the writer's reply (issue 1061): no text, not passed, the reads kept
    (`mindset_letter`), so a writer call that is refused or fails never loses a paid plan; `unwritten`, so a redraft's
    earlier draft carries past it (redrafted)."""
    entry = letter_entry(f)
    return {"label": f["label"], "group": f["group"], "text": None, "body": "", "words": 0, "characters": 0,
            "sentences": 0, "passed": False, "failures": [UNWRITTEN], "state": "drafted", "unwritten": True,
            "reason": None, "mark": None, "lacks": None, "limit": topic_limit(f, entry), "research": research_view(ctx),
            "parks": False, **standard_mark(f), **plan_record(entry), "mindset_letter": reads}


def reads_calls(reads: dict) -> list[int]:
    """The llm_call ids the letter's reads made, both stages (one call's twice), in order."""
    return list(dict.fromkeys(i for k in ("mindset", "judgment") for i in ((reads.get(k) or {}).get("calls") or [])))


def kept_plan(conn: sqlite3.Connection, job_id: int, reads: dict | None, *, text_hash: str, ledger_hash: str) -> bool:
    """Whether Run again of this letter job writes from the plan its draft keeps and reads nothing (issue 1061): the
    reads are this job's own (every call they made has its job_id: Run again, never a new Redraft or Draft again), their
    plan parsed with no failure, and the posting's text hash and the ledger view's hash are today's."""
    if not reads or reads.get("failure") or not (reads.get("reply") or {}).get("plan"):
        return False
    if (reads.get("text") or {}).get("hash") != text_hash or reads.get("ledger_hash") != ledger_hash:
        return False
    ids = reads_calls(reads)
    if not ids:
        return False
    owners = conn.execute(f"SELECT job_id FROM llm_call WHERE id IN ({', '.join('?' * len(ids))})", ids).fetchall()
    return len(owners) == len(ids) and all(r["job_id"] == job_id for r in owners)


def mindset_letter(conn: sqlite3.Connection, job_id: int, application: dict, posting: dict, form: dict,
                   asked: list[dict], *, mode: str, payload: dict, done: dict, company: str, finishing: bool,
                   share: dict | None = None) -> dict:
    """A form's cover letter under policy.letter_writer mindset (issue 972; §2.6, The mindset writer: the letter): the
    lines it needs checked and his name read before anything is paid; the reads of the posting as policy.letter_reads
    says, their plan held to Python's checks and asked once more told what failed (rule 8: two calls a stage); then
    letter_write.md, one call and one rewrite told why. A plan that fails twice, or a reply that never parses, leaves
    the letter his (`writer_declined`), parking the job when the letter is required (rule 2); a letter still failing
    after the rewrite parks it with the draft kept (rule 8). A failed call (network, refusal, budget) is the job's.
    The reads are stored on the letter's draft as soon as they finish, before the writer's first call, so a call that is
    refused or fails never loses a paid plan; Run again of a parked job, whatever its draft mode, writes from that plan
    when it is this job's, parsed clean, for today's posting text and ledger (kept_plan), and reads again otherwise
    (issue 1061)."""
    pol = llm.policy()
    if missing := llm.letter_entry_errors(pol):
        store_form(conn, application["id"], {**form, "note": MISSING_LINE.format(missing=" or ".join(missing))})
        return {**done, "drafted": 0, "not_drafted": "settings", "missing": missing}
    name, unsigned = signed_name()
    if unsigned:                                     # his name signs the letter: never a default (rule 6)
        raise jobs.NeedsInput("missing_profile_key", detail={
            "why": f"config/profile.yaml has no {' or '.join(unsigned)}, which signs the cover letter."})
    mm = mindset_mod()
    corpus, mat = Corpus(), topic_material()
    texts = topics_mod().own_texts(mat)
    ctx = {**writer_context(conn, job_id, posting, company), "posting": posting}
    before = application["form_drafts"] or {}
    note = (payload.get("note") or "")[:NOTE_CHARS] if mode == "one" else None
    calls = list(before.get("llm_call_ids") or []) if finishing else []
    drafts: dict = {}
    order = [f["name"] for f in asked]

    def stored(got=None, n=0) -> dict:
        out = {"page": application["resume_path"], "writer": LETTER_WRITER,
               "model": got.model if got else None, "prompt_hash": got.prompt_hash if got else None,
               "at": db.now(conn), "llm_call_ids": calls, "passes": n, "fields": {k: drafts[k] for k in order if k in drafts}}
        out = redrafted(before, out, note) if mode == "one" else out
        return joined(conn, application["id"], out, LETTER_WRITER, share)

    sent = mm.posting_text(ctx["text"])
    posting_text = sent["text"]
    today = {"text_hash": sent["hash"], "ledger_hash": mm.ledger_hash(mm.ledger_view(corpus.ledger))}
    parked = []
    for f in asked:
        kept = ((before.get("fields") or {}).get(f["name"]) or {}).get("mindset_letter")
        fresh = not kept_plan(conn, job_id, kept, **today)
        if not fresh:                                # Run again: the plan its letter was written from (rule 8; issue 1061)
            reads = kept
            calls[:] = list(dict.fromkeys([*calls, *reads_calls(reads)]))
        else:
            rec = mm.read(conn, company=ctx["company"] or "the company", title=ctx["title"], jd=ctx["text"],
                          ledger=corpus.ledger, material=mat, reads=pol.get("letter_reads", "two"), note=note or "",
                          check=lambda reply: mm.plan_problems(reply, material=mat, posting=posting_text),
                          job_id=job_id, raises=True)
            calls += [i for k in ("mindset", "judgment") for i in ((rec.get(k) or {}).get("calls") or [])]
            calls[:] = list(dict.fromkeys(calls))
            reads = letter_reads_record(rec)
        if reads["failure"]:                         # a plan that failed twice, or no reply that parsed: his (rule 8)
            drafts[f["name"]] = {**manual_draft(letter_entry(f), ctx, DECLINED), "mindset_letter": reads}
            with db.transaction(conn):
                db.update(conn, "application", application["id"], {"form_drafts": stored(), "form": {**form, "note": None}})
            continue
        if fresh:                                    # the paid plan stored before the writer's first call (issue 1061)
            drafts[f["name"]] = unwritten_letter(f, ctx, reads)
            with db.transaction(conn):
                db.update(conn, "application", application["id"], {"form_drafts": stored(), "form": {**form, "note": None}})
        sources = mm.letter_sources(reads["reply"], mat)
        view = mm.plan_view(reads["reply"], material=mat, ledger=corpus.ledger)
        revision, got = "none", None                 # a redraft's own instruction is his note, which the reads had too
        for n in range(1, ANSWER_PASSES + 1):
            got = llm.call(LETTER_WRITE_PROMPT, conn=conn, job_id=job_id, reply=LetterReply,
                           rewrites=rewrites_field(mat), voice=voice_field(mat), company=ctx["company"] or "the company",
                           title=ctx["title"], plan=view["plan"], record=view["record"], tellings=view["tellings"],
                           length=limit_words(topic_limit(f, letter_entry(f))), revision=revision, note=note_field(note))
            calls.append(got.llm_call_id)
            d = mind_letter_draft(f, got.fields, n, name, reads=reads, sources=sources, texts=texts, ctx=ctx,
                                  corpus=corpus, read=lambda todo: read_names(conn, job_id, todo))
            if d.get("passed") and d.get("state") == "drafted" and not llm.voice_entry_errors(pol):
                if broken := mind_voice(conn, job_id, letter_entry(f), d, pol):   # his voice rules (§4)
                    d = {**d, "failures": broken, "passed": False}
            drafts[f["name"]] = d
            with db.transaction(conn):               # each pass stored, so a passing letter stays whatever comes next
                db.update(conn, "application", application["id"],
                          {"form_drafts": stored(got, n), "form": {**form, "note": None}})
            if d["passed"]:
                break
            revision = letter_revision(d)
        if not drafts[f["name"]]["passed"]:
            parked.append(f)
    result = {**done, "drafted": len(asked), "passed": sum(1 for f in asked if (drafts.get(f["name"]) or {}).get("passed")
                                                           and drafts[f["name"]].get("state") == "drafted"),
              "calls": len(calls), "writer": LETTER_WRITER}
    if parked:                                       # never a third pass: the failing letter waits for him (rule 8)
        listed = [{"name": f["name"], "label": f["label"], "failures": drafts[f["name"]]["failures"]} for f in parked]
        why = ("The cover letter didn't pass after the rewrite; the draft is stored. "
               + " ".join(f"{x['label']}: {'; '.join(x['failures'])}." for x in listed))
        raise jobs.NeedsInput(CHECKS_FAILED, detail={"why": why, "failed": listed, **result})
    if yours := [f for f in asked if (drafts.get(f["name"]) or {}).get("parks")]:   # rule 2: a required one is his
        why = "The cover letter is required and yours to write: its plan didn't pass after the second read."
        raise jobs.NeedsInput(TOPIC_PARK, detail={"why": why, "yours": [f["name"] for f in yours], **result})
    return result


def mindset_mod():
    from jobagent import mindset
    return mindset


# ---------------------------------------------------------------- the whole-text writer's route (issue 1167)
#
# §2.6, The form questions: the whole-text writer (docs/writer/DESIGN.md §18; step 4 of 5). Under policy.answer_writer
# whole, tailor_answer drafts one text a job through writer.run_text: pass 1, the cold reader, the checks and at most two
# mends (rule 8). The first job of a form writes its first text, the cover letter or with none the first written
# question, and with it the division of his material among the form's texts, then queues one tailor_answer job for each
# other text (`draft` "one", its `key`, `of_form` the first job), as Draft again queues one, whether or not its own text
# parks; each of those reads the division the first stored. A cover letter goes to policy.letter_writer's writer, in the
# first job, unless that is whole too. Nothing else in this module changes until the retirement (§17).

WHOLE_WRITER = "whole"                               # result.writer of a job of this route


def queued_texts(conn: sqlite3.Connection, job_id: int) -> bool:
    """Whether this tailor_answer job already queued the form's other texts (issue 1167): Run again of a first job that
    parked, which then drafts its own text again from the division it stored, and queues nothing a second time."""
    return conn.execute("SELECT 1 FROM job WHERE parent_job_id = ? AND kind = 'tailor_answer' "
                        "AND json_extract(payload, '$.of_form') = ?", (job_id, job_id)).fetchone() is not None


def parked_texts(conn: sqlite3.Connection, application_id: int) -> list[int]:
    """The application's queued texts (`of_form`) parked in Needs you, oldest first: each its own job, so one form can
    leave several, and none keeps the form from being drafted again (issue 2179)."""
    return [r[0] for r in conn.execute(
        "SELECT id FROM job WHERE kind = 'tailor_answer' AND state = 'needs_input' "
        "AND json_extract(payload, '$.application_id') = ? AND json_extract(payload, '$.of_form') IS NOT NULL ORDER BY id",
        (application_id,))]


def standing_form_job(conn: sqlite3.Connection, application_id: int) -> dict | None:
    """The application's newest form job still to finish, its parked texts (`parked_texts`) aside, or None: what keeps
    the form from being read or drafted again (issue 2179)."""
    newest = db.pending_form_job(conn, application_id)
    if newest is None or newest["state"] != "needs_input" or (newest["payload"] or {}).get("of_form") is None:
        return newest
    texts = parked_texts(conn, application_id)
    found = conn.execute(f"""SELECT id FROM job WHERE kind = 'tailor_answer' AND state IN ({', '.join('?' * len(db.PENDING))})
                             AND json_extract(payload, '$.application_id') = ?
                             AND id NOT IN ({', '.join('?' * len(texts))}) ORDER BY id DESC LIMIT 1""",
                         (*db.PENDING, application_id, *texts)).fetchone()
    return db.get(conn, "job", found["id"]) if found else None


def whole_notes(conn: sqlite3.Connection, job_id: int, posting: dict) -> tuple[list[dict], dict]:
    """The company's notes from its own site, as the writer reads them (DESIGN.md §3, `{notes}`): the research's notes
    when its state is ok, made here when they aren't current, as the topics writer makes them; none without research.
    Research never blocks a draft. (notes, research_view)."""
    from jobagent import questions, research
    row = db.get(conn, "company", posting["company_id"]) if posting.get("company_id") else None
    found = dict((row or {}).get("research") or {})
    if found.get("state") == "ok" and not research.notes_current(found):
        try:
            found = research.make_notes(conn, row["id"], job_id=job_id)
        except (research.NoNotes, *questions.FAILED):
            pass
    notes = list(found.get("notes") or []) if found.get("state") == "ok" else []
    return notes, research_view({"research": found})


def whole_route(conn: sqlite3.Connection, job_id: int, application: dict, posting: dict, form: dict,
                asked: list[dict], *, mode: str, payload: dict, done: dict, company: str, finishing: bool) -> dict:
    """tailor_answer under policy.answer_writer whole (issue 1167; DESIGN.md §18): one text a job. A Draft again, or a
    landed page's draft, writes the form's first text with the division and queues a job for each other text; a job of
    that form (`of_form`) or a redraft (`draft` "one") writes its one text from the stored division, a redraft keeping
    the draft it replaces as `earlier` and sending his note, any further key it names queued as its own job. A cover
    letter goes to policy.letter_writer's writer, before the first text, unless that is whole. The settings it needs
    and his name, which signs a letter, are checked before anything is paid. A text still failing a check after its two
    mends parks the job, `drafts_failed`; a required question left to him, or holding an open mark, parks it too (rule
    2); the drafts that passed stay stored, and the queued texts run all the same."""
    from jobagent import mindset, writer
    pol = llm.policy()
    lw = letter_writer(pol)
    letters = [f for f in asked if f["group"] == COVER] if lw != WHOLE else []
    texts = sorted([f for f in asked if f not in letters], key=lambda f: f["group"] != COVER)   # the letter first (§4)
    sibling = payload.get("of_form") is not None
    rerun = not sibling and queued_texts(conn, job_id)   # Run again of a job that parked: its own text. One that stopped
    # before it queued the form's other texts starts the form again, its own stored draft or not (issue 2179)
    first_of_form = mode in ("due", "again") and not rerun and not sibling   # writes the division, queues the rest
    fresh = first_of_form and not letters            # the form's earlier drafts go as its first text is stored
    if texts and (missing := llm.writer_entry_errors(pol)):   # checked right before anything is paid (§7)
        store_form(conn, application["id"], {**form, "note": MISSING_LINE.format(missing=" or ".join(missing))})
        return {**done, "drafted": 0, "not_drafted": "settings", "missing": missing}
    name, unsigned = signed_name() if any(f["group"] == COVER for f in texts) else (None, [])
    if unsigned:                                     # his name signs the letter: never a default (rule 6)
        raise jobs.NeedsInput("missing_profile_key", detail={
            "why": f"config/profile.yaml has no {' or '.join(unsigned)}, which signs the cover letter."})
    parked: list[jobs.NeedsInput] = []
    results: dict = {}
    args = {"mode": mode, "payload": payload, "done": done, "company": company, "finishing": finishing}
    if letters:                                      # the letter by its own writer, first, in a call of its own
        order = [f["name"] for f in drafted_fields(form)]
        theirs = [] if first_of_form else [k for k in order if k not in {f["name"] for f in letters}]
        share = {"order": order, "theirs": theirs, "top": WHOLE, "writers": [WHOLE, lw]} \
            if mode in ("due", "again") else None    # a redraft keeps the form's drafts as redrafted() does
        try:
            results[lw] = {"stories": stories_answer, "topics": topics_answer, ONECALL: onecall_letter}[lw](
                conn, job_id, application, posting, form, letters, **args, share=share)
        except jobs.NeedsInput as e:
            parked.append(e)
            results[lw] = {k: v for k, v in (e.detail or {}).items() if k not in ("why", "failed", "yours")}
        application = db.get(conn, "application", application["id"])
    enqueue: list[dict] = []
    entry = None
    if texts:
        first, rest = texts[0], texts[1:]
        before = application["form_drafts"] or {}
        redraft = mode == "one" and not sibling
        note = (payload.get("note") or "")[:NOTE_CHARS] or None if redraft else None
        notes, research_ = whole_notes(conn, job_id, posting)
        topics_ = topic_material()
        reader = ledger.Reading(lambda todo: read_names(conn, job_id, todo))
        entry, _ = writer.run_text(
            conn, first, application_id=application["id"], form=drafted_fields(form),
            material=writer.material(mindset.load_ledger(Path(CONFIG) / "claims.yaml"), topics_), topics=topics_,
            corpus=Corpus(), posting={"company": company, "title": posting.get("title") or "",
                                      "text": posting.get("jd_text") or ""},
            notes=notes, division=None if first_of_form else before.get("division"), page=application["resume_path"],
            note=note, name=name, fresh=fresh,
            earlier=((before.get("fields") or {}).get(first["name"]) or {}) if redraft else None,
            reader=reader, job_id=job_id)
        stored = db.get(conn, "application", application["id"])["form_drafts"] or {}
        with db.transaction(conn):
            db.update(conn, "application", application["id"],
                      {"form_drafts": {**stored, "research": research_}, "form": {**form, "note": None}})
        if not rerun:
            enqueue = [{"kind": "tailor_answer", "payload": {"posting_id": posting["id"], "application_id": application["id"],
                                                             "draft": "one", "key": f["name"], "of_form": job_id}}
                       for f in rest]
        results[WHOLE] = {"key": first["name"], "state": entry.get("state"), "passed": bool(entry.get("passed")),
                          "outcome": entry.get("outcome")}
        try:
            if entry.get("state") == "drafted":
                writer.settle({first["name"]: entry}, [first])
            if entry.get("parks"):
                waits = entry.get("state") == "drafted"
                why = (f"{first['label']}: {'it holds a part only you can give' if waits else 'it is yours to answer'}, "
                       "and the form requires it.")
                raise jobs.NeedsInput(TOPIC_PARK, detail={"why": why, "yours": [first["name"]]})
        except jobs.NeedsInput as e:
            parked.append(e)
    drafted = [r for r in [entry] if r and r.get("state") == "drafted"]
    result = {**done, "drafted": len(drafted), "passed": sum(1 for r in drafted if r.get("passed")),
              "writer": WHOLE_WRITER, "key": texts[0]["name"] if texts else None, "queued": len(enqueue),
              **({"writers": results} if letters else {})}
    if parked:
        detail = {"why": " ".join((e.detail or {}).get("why") or e.reason for e in parked),
                  "failed": [q for e in parked for q in (e.detail or {}).get("failed") or []], **result}
        if yours := [k for e in parked for k in (e.detail or {}).get("yours") or []]:
            detail["yours"] = yours
        raise jobs.NeedsInput(parked[0].reason, field=parked[0].field, detail=detail, enqueue=enqueue)
    return {**result, **({"enqueue": enqueue} if enqueue else {})}


# ---------------------------------------------------------------- the one-call letter (issue 1349)
#
# §2.6, The form questions: the one-call letter. Under policy.letter_writer onecall a form's cover letter is written by
# write_text_onecall.md, read by the fact check and the reading note on the outside model, and revised once where
# either left something, as Robin's round 5e ran it (writer.run_letter_onecall); the form's other texts keep
# policy.answer_writer's writer.

ONECALL_DRAFTED = "The cover letter didn't pass its checks; the draft is stored. "


def onecall_letter(conn: sqlite3.Connection, job_id: int, application: dict, posting: dict, form: dict,
                   asked: list[dict], *, mode: str, payload: dict, done: dict, company: str, finishing: bool,
                   share: dict | None = None) -> dict:
    """A form's cover letter under policy.letter_writer onecall (issue 1349): the lines it needs and his name, which
    signs it, checked before anything is paid; then writer.run_letter_onecall for each letter field, its draft stored
    after pass 1 and again at the end with its reads, beside the form's other drafts (`joined`), a redraft keeping the
    draft it replaces as `earlier`. Run again of a parked job keeps a letter of this writer that passed and writes the
    others. A letter still failing a check, a limit the form stated among them, parks the job, `drafts_failed`, the
    draft kept; a required letter left to him, or holding an open mark, parks it too (rule 2). A failed writer call is
    the job's; a failed read decides nothing."""
    from jobagent import mindset, writer
    pol = llm.policy()
    if missing := llm.writer_entry_errors(pol, writer.ONECALL_LINES):   # checked right before anything is paid (§7)
        store_form(conn, application["id"], {**form, "note": MISSING_LINE.format(missing=" or ".join(missing))})
        return {**done, "drafted": 0, "not_drafted": "settings", "missing": missing}
    name, unsigned = signed_name()
    if unsigned:                                     # his name signs the letter: never a default (rule 6)
        raise jobs.NeedsInput("missing_profile_key", detail={
            "why": f"config/profile.yaml has no {' or '.join(unsigned)}, which signs the cover letter."})
    before = application["form_drafts"] or {}
    stored_fields = before.get("fields") or {}
    kept = {f["name"]: stored_fields[f["name"]] for f in asked if finishing and onecall_passed(stored_fields.get(f["name"]))}
    todo = [f for f in asked if f["name"] not in kept]
    if not todo:
        return {**done, "drafted": 0, "kept": True}
    note = (payload.get("note") or "")[:NOTE_CHARS] or None if mode == "one" else None
    notes, research_ = whole_notes(conn, job_id, posting)
    topics_ = topic_material()
    material = writer.material(mindset.load_ledger(Path(CONFIG) / "claims.yaml"), topics_)
    reader = ledger.Reading(lambda todo_: read_names(conn, job_id, todo_))
    order = [f["name"] for f in asked]
    drafts: dict = dict(kept)
    calls: list = []

    def save(f: dict, entry: dict, rec: dict) -> None:
        drafts[f["name"]] = entry
        calls[:] = list(dict.fromkeys([*calls, *(rec.get("calls") or [])]))
        by = entry.get("drafted_by") or {}
        out = {"page": application["resume_path"], "writer": writer.ONECALL, "model": by.get("model"),
               "prompt_hash": by.get("prompt_hash"), "at": by.get("at") or db.now(conn), "llm_call_ids": list(calls),
               "passes": entry.get("pass") or 0, "fields": {k: drafts[k] for k in order if k in drafts},
               "research": research_}
        out = redrafted(before, out, note) if mode == "one" else out
        with db.transaction(conn):
            db.update(conn, "application", application["id"],
                      {"form_drafts": joined(conn, application["id"], out, writer.ONECALL, share),
                       "form": {**form, "note": None}})

    for f in todo:
        writer.run_letter_onecall(
            conn, f, form=drafted_fields(form), material=material, topics=topics_, corpus=Corpus(),
            posting={"company": company, "title": posting.get("title") or "", "text": posting.get("jd_text") or ""},
            notes=notes, name=name, note=note, reader=reader, job_id=job_id,
            save=lambda entry, rec, f=f: save(f, entry, rec))
    drafted = [f for f in asked if (drafts.get(f["name"]) or {}).get("state") == "drafted"]
    failed = [f for f in drafted if not drafts[f["name"]].get("passed")]
    result = {**done, "drafted": len(drafted), "passed": len(drafted) - len(failed), "calls": len(calls),
              "writer": writer.ONECALL}
    if failed:                                       # no second revise: the failing letter waits for him (rule 8)
        listed = [{"name": f["name"], "label": f["label"], "failures": drafts[f["name"]]["failures"]} for f in failed]
        why = ONECALL_DRAFTED + " ".join(f"{x['label']}: {'; '.join(x['failures'])}." for x in listed)
        raise jobs.NeedsInput(CHECKS_FAILED, detail={"why": why, "failed": listed, **result})
    if yours := [f for f in asked if (drafts.get(f["name"]) or {}).get("parks")]:   # rule 2: a required one is his
        why = " ".join(f"{f['label']}: {'it holds a part only you can give' if drafts[f['name']].get('state') == 'drafted' else 'it is yours to answer'}, "
                       "and the form requires it." for f in yours)
        raise jobs.NeedsInput(TOPIC_PARK, detail={"why": why, "yours": [f["name"] for f in yours], **result})
    return result


def onecall_passed(entry: dict | None) -> bool:
    """A stored letter of the one-call writer that was drafted, read, checked and passed: Run again keeps it (issue
    1349). Pass 1's entry, stored before the reads, the revise and the checks, has no `review`, so a retry after a
    failed revise or a deferred read writes the letter again rather than keep it unchecked."""
    entry = entry or {}
    return ((entry.get("drafted_by") or {}).get("writer") == ONECALL and entry.get("state") == "drafted"
            and bool(entry.get("passed")) and isinstance(entry.get("review"), dict))


LETTER_ROUTES = {"stories": stories_answer, ONECALL: onecall_letter}   # a letter's writer beside the topics writer
