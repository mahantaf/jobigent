"""
The tailor's facts mode: bullets written from the ledger's facts, the sections ordered for each posting. Implements
docs/architecture.md §2.6 (The facts mode; Robin, Nov 9).

A second mode beside the bank mode (agents/tailor.py), chosen by policy.tailor_mode and off by default. The model reads
the ledger's page facts per project, the bank's bullets as examples of approved wording, and the frame: the sections,
the role headers as facts, the two-page budget and the cap of 6. It returns the section order with its reason, the
summary, each role's bullets with the project and fact IDs each states, the skills rows and the posting phrases. It
writes no URL and no LaTeX: Python renders the page in the order it gives from the shared blocks, appends each research
bullet's citation and code links from the ledger's exemplars, and bolds the numbers the bank bolds.

Each written bullet passes rule 5 against its cited facts alone, clarity (one achievement, at most 32 words, no
jargon), the lint list and the entailment judge on its cited facts; the summary and the page are checked as the bank
mode checks them. A failing layer feeds back within policy.tailor_passes.
"""

import copy
import re
import shutil
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import BaseModel

from jobagent import db, jobs, llm
from jobagent.agents import review, tailor, tailor_skills
from jobagent.agents.tailor import CITATION, Corpus, Sentence, SkillRow, escape, fail
from jobagent.verify import ai_tells, clarity, ledger, pdf, plain, record, review_inputs

PROMPT = "tailor_facts"
SUMMARY, RESEARCH, INDUSTRY, PROJECTS = "Summary", "Research Experience", "Industry Experience", "Projects"
PUBLICATIONS, EDUCATION, SERVICE, SKILLS = "Publications", "Education", "Peer-Review Service", "Skills"
SECTIONS = (SUMMARY, RESEARCH, INDUSTRY, PROJECTS, PUBLICATIONS, EDUCATION, SERVICE, SKILLS)
REQUIRED = (SUMMARY, RESEARCH, INDUSTRY, PUBLICATIONS, EDUCATION, SKILLS)   # every variant prints these; the rest may go
ROLE_SECTIONS = (RESEARCH, INDUSTRY, PROJECTS)
SHARED = {PUBLICATIONS: "\\pubsAll", SERVICE: "\\serviceAll"}   # fixed blocks the model writes nothing for
BASES = ("E", "A", "B", "C", "D")                    # the exemplar whose preamble, contact line and education the page takes
MAX_WORDS = clarity.WARN_WORDS                       # a written bullet stays at 32 words: past it fails here (Robin, Nov 9)
JOBAGENT = "projJobAgentHeader"
PAPERS_LINE = "G10"                                  # the five-papers line, printed verbatim where the research role summarizes
# A title that says Research: Research leads, Publications right after it (Robin, Nov 9). A company named for research or a
# lab is guidance in the prompt only, never a failure: "... Labs" is often a product company (the checks of ced86aa).
RESEARCH_TITLE = re.compile(r"\bresearch", re.I)
RESEARCH_LAB = re.compile(r"\bresearch\b|\blabs?\b", re.I)
RESULT_KINDS = ("metric", "scale", "outcome", "finding")   # a fact that is a result: one page states it once
# An AI-product role, read from its title and its requirements, never the company's description (Robin, Nov 9).
AI_PRODUCT = re.compile(r"\b(LLMs?|AI|agents?|agentic|generative|GenAI|large language models?|RAG|prompt engineering)\b")
NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*\+?%?x?(?!\w)")
WRITTEN = re.compile(r"https?://|www\.|\\|\{|\}|" + pdf.VENUE_TAG.pattern)   # what Python adds, never the model


class FactBullet(BaseModel):
    text: str
    project: str
    facts: list[str] = []
    bank: str | None = None                          # a bank bullet's ID when it is reused word for word


class Entry(BaseModel):
    header: str
    bullets: list[FactBullet]


class FactsReply(BaseModel):
    """The tailor_facts prompt's reply (§2.6, The facts mode)."""
    order: list[str]
    order_reason: str
    summary: list[Sentence]
    entries: list[Entry]
    skills: list[SkillRow]
    phrases: list[str]


# ---------------------------------------------------------------- what the page is made of


def section_of(header: str) -> str | None:
    """The section a role header prints in."""
    if header == "graHeader":
        return RESEARCH
    if header.startswith("northwind"):
        return INDUSTRY
    if re.fullmatch(r"proj[A-Z]\w*Header", header):
        return PROJECTS
    return None


def headers_for(corpus: Corpus, project: dict) -> list[str]:
    """The role headers a project's bullets may print under: its page role's, its Projects entry's, else the research
    role's (§2.6)."""
    out = []
    if project.get("page_role") in ("senior", "engineer"):
        out.append(tailor.HEADERS[project["page_role"]])
    if project.get("entry"):
        out.append(project["entry"]["header"])
    return [h for h in out or ["graHeader"] if h in corpus.roles]


def base(corpus: Corpus) -> dict:
    """The exemplar the page's preamble, contact line and education come from: E's where it is there."""
    return next(corpus.exemplars[v] for v in BASES if v in corpus.exemplars)


def section_body(src: str, name: str) -> str:
    """left out of the public code: the working candidate's own material"""
    m = re.search(rf"\\section\{{{re.escape(name)}\}}\n", src)
    if not m:
        return ""
    end = tailor.SECTION_START.search(src, m.end())
    return src[m.end():end.start() if end else len(src)].strip("\n")


def is_research(posting: dict) -> bool:
    """A title that says Research (Research Engineer, Research Scientist and the like): the hard rule (Robin, Nov 9)."""
    return bool(RESEARCH_TITLE.search(posting.get("title") or ""))


def research_named(company: str | None) -> bool:
    """A company whose name says research, lab or labs: the model may lead with Research, never required (ced86aa's check)."""
    return bool(RESEARCH_LAB.search(company or ""))


def is_ai_product(posting: dict) -> bool:
    """An AI-product role, by its title and its requirement list's texts; never by the company's description."""
    texts = [posting.get("title") or "", *(str(i.get("text", "")) for i in posting.get("requirement_list") or [])]
    return any(AI_PRODUCT.search(t) for t in texts)


def restricted(project: dict, facts: list[str]) -> dict:
    """The project with only the cited facts: what rule 5 and the judge hold a written bullet to (Robin, Nov 9)."""
    out = copy.deepcopy(project)
    out["facts"] = [f for f in project.get("facts", []) if f.get("id") in facts and ledger.page_fact(f, project)]
    return out


def all_bullets(reply: dict) -> list[tuple[str, int, dict]]:
    """(header, place from 1, bullet) for every bullet, in print order."""
    return [(e["header"], i, b) for e in reply["entries"] for i, b in enumerate(e["bullets"], 1)]


def where(header: str, at: int) -> str:
    return f"{header}[{at}]"


def written(bullet: dict) -> bool:
    """Written text, not a bank line: a facts bullet with no bank ID, or a plan bullet's rewrite (rf-final2, Nov 10)."""
    return not bullet.get("bank") or bool(bullet.get("rewritten"))


# ---------------------------------------------------------------- the prompt's fields


def facts_field(corpus: Corpus) -> str:
    """Page projects with their page facts, tech, role, never_say, the headers they print under and their unheld bank
    bullets as examples, each with its printed lines; never a held fact, project or bullet (§2.6, The facts mode)."""
    counts = tailor.line_counts(corpus)["bullets"]
    offered = set(tailor.offered_bullets(corpus))
    keep = ("id", "employer", "period", "paper", "role", "tech", "domain", "plain_terms")
    rows = []
    for p in corpus.page_projects():
        row = {k: p[k] for k in keep if p.get(k)}
        if shown := tailor.shown_never_say(corpus, p.get("never_say") or []):
            row["never_say"] = shown
        row["prints under"] = headers_for(corpus, p)
        row["facts"] = [{k: f[k] for k in ("id", "kind", "text") if f.get(k)} for f in p.get("facts", []) if ledger.page_fact(f, p)]
        if bank := [f"{bid} [{counts.get(bid, '?')} lines]: {corpus.bank[bid][1]}" for bid in p.get("exemplars", []) if bid in offered]:
            row["bank"] = bank
        rows.append(row)
    out = yaml.safe_dump(rows, allow_unicode=True, sort_keys=False, width=1000)
    if skills := record.skills_block(corpus.ledger):
        out += "\n# skills: his own years in each skill; a summary states a skill's years from here only\n" + yaml.safe_dump(
            {"skills": skills}, allow_unicode=True, sort_keys=False, width=1000)
    return out


def frame_field(corpus: Corpus) -> str:
    """The sections, the role headers as facts, the two-page budget in lines and the cap (§2.6, The facts mode)."""
    budget = max(tailor.line_counts(corpus)["variants"].values(), default=0)
    lines = [f"Sections, each at most once: {', '.join(SECTIONS)}. Every page prints {', '.join(REQUIRED)}; "
             f"{PROJECTS} and {SERVICE} are optional.",
             f"{PUBLICATIONS}, {EDUCATION} and {SERVICE} print as fixed blocks: you write nothing for them, only place them.",
             "", "Role headers, as facts: the header, its section, what it prints. Python prints each one; you name it."]
    for header, line in corpus.roles.items():
        if section_of(header):
            lines.append(f"- {header} ({section_of(header)}): {' '.join(line.split())}")
    lines += ["", f"Budget: two pages. The variant pages print about {budget} lines over both pages, header and summary "
                  "included; each bank bullet shows the lines it prints, and a written bullet prints about one line per "
                  "16 words. Page 1 stands on its own, with the first role section whole on it; page 2 holds at least "
                  "left out of the public code: the working candidate's own material",
              "left out of the public code: the working candidate's own material"]
    return "\n".join(lines)


def pinned_field(corpus: Corpus) -> str:
    """The lines that print verbatim and where: J7 and L21, the entry pins (L21 first under Software Engineer since issue 76),
    and the five-papers line (§2.6)."""
    lines = []
    for bid, (header, at) in corpus.entry_pins.items():
        if bid in corpus.bank and bid not in corpus.held:
            lines.append(f"- {bid} prints at place {at} in {header} whenever that entry prints, exactly as written, "
                         f"with `bank` {bid}: \"{corpus.bank[bid][1]}\"{states_said(corpus, bid)}")
    if PAPERS_LINE in corpus.bank and PAPERS_LINE not in corpus.held:
        lines.append(f"- {PAPERS_LINE} prints in {RESEARCH}, exactly as written, with `bank` {PAPERS_LINE}, wherever the research "
                     f"role summarizes the papers rather than the list beside it: whenever {PUBLICATIONS} does not come right "
                     f"after {RESEARCH}. Where it does, {PAPERS_LINE} stays off: \"{corpus.bank[PAPERS_LINE][1]}\""
                     f"{states_said(corpus, PAPERS_LINE)}")
    lines.append("- A held bullet or fact never prints: none is offered here.")
    return "\n".join(lines)


def states_said(corpus: Corpus, bid: str) -> str:
    """What a pinned line states, so a written bullet never cites those facts again (the first A/B run, Nov 9)."""
    facts = sorted(bank_cites(corpus).get(bid, ()))
    return f" It states {', '.join(facts)}: no written bullet cites them." if facts else ""


def prompt_fields(corpus: Corpus) -> dict:
    """The tailor_facts prompt's fields above its cache mark, fixed for every posting."""
    return {"facts": facts_field(corpus), "frame": frame_field(corpus), "pinned": pinned_field(corpus),
            "industry_years": str(ledger.industry_years(corpus.ledger) or "his"), "not_in_inventory": ", ".join(corpus.inventory),
            "working_familiarity": ", ".join(corpus.familiar), "skills_terms": ", ".join(corpus.skill_terms_listed()),
            "skills_labels": ", ".join(sorted(corpus.skill_labels()))}


def posting_fields(corpus: Corpus, posting: dict, company: str | None, revision: str = "none") -> dict:
    """The fields below the cache mark: the posting, its requirement list and the revision."""
    items = posting.get("requirement_list") or []
    core = tailor.core_texts(posting)
    listed = review_inputs.requirements_field(items) if items else "none extracted"
    if core:                                         # what the summary may name its tools from (the summary rule)
        listed += "\n\nCore items, the only ones the summary may name a ledger technology for:\n" + "\n".join(f"- {t}" for t in core)
    return {"company": company or "", "title": posting.get("title") or "", "jd": posting.get("jd_text") or "",
            "requirements": listed, "revision": revision}


# ---------------------------------------------------------------- the checks


def check_structure(corpus: Corpus, reply: dict, *, posting: dict, company: str | None) -> list[dict]:
    """Layer 0: the order and its rules, each entry's header, each bullet's project, facts and bank line, the pins, the
    summary's tags, the skills rows and the phrases (§2.6, The facts mode)."""
    out, order = [], reply["order"]
    unknown = [s for s in order if s not in SECTIONS]
    out += [fail("structure", "order", f"'{s}' is not a section: {', '.join(SECTIONS)}") for s in unknown]
    if len(set(order)) != len(order):
        out.append(fail("structure", "order", "a section is named twice in the order"))
    out += [fail("structure", "order", f"the page needs {s}") for s in REQUIRED if s not in order]
    if order[:1] != [SUMMARY] or order[-1:] != [SKILLS]:
        out.append(fail("structure", "order", f"{SUMMARY} is first and {SKILLS} last"))
    if not reply["order_reason"].strip():
        out.append(fail("structure", "order", "the order needs its reason, one sentence"))
    roles = [s for s in order if s in ROLE_SECTIONS]
    if is_research(posting):                         # Education read past: code places it on page 1 (issue 627)
        if roles[:1] != [RESEARCH] or [s for s in order if s != EDUCATION][1:3] != [RESEARCH, PUBLICATIONS]:
            out.append(fail("structure", "order", f"a research title puts {RESEARCH} first, with {PUBLICATIONS} right after "
                                                  f"it, {EDUCATION} aside"))
    elif roles[:1] != [INDUSTRY] and not (research_named(company) and roles[:1] == [RESEARCH]):
        out.append(fail("structure", "order", f"{INDUSTRY} leads unless the title says research"))
    printed_headers = [e["header"] for e in reply["entries"] if e["bullets"]]
    if is_ai_product(posting) and JOBAGENT in printed_headers and INDUSTRY in order and PROJECTS in order \
            and order.index(PROJECTS) != order.index(INDUSTRY) + 1:
        out.append(fail("structure", "order", f"an AI-product role where Jobigent fits puts {PROJECTS} right after {INDUSTRY}"))
    seen_headers, project_header = set(), {}
    for e in reply["entries"]:
        header, section = e["header"], section_of(e["header"])
        if header not in corpus.roles or section is None:
            out.append(fail("structure", header, f"{header} is not a role header"))
            continue
        if header in seen_headers:
            out.append(fail("structure", header, f"{header} is listed twice"))
        seen_headers.add(header)
        if section not in order and e["bullets"]:
            out.append(fail("structure", header, f"{header} prints in {section}, which the order leaves out"))
    for section in (s for s in order if s in ROLE_SECTIONS):
        if not any(section_of(h) == section for h in printed_headers):
            out.append(fail("structure", section, f"{section} is in the order and has no bullets"))
    texts = set()
    for header, at, b in all_bullets(reply):
        here = where(header, at)
        p = corpus.projects.get(b["project"])
        if p is None:
            out.append(fail("structure", here, f"{here}: '{b['project']}' is not a project in the ledger"))
            continue
        if p.get("audience") != "page":
            out.append(fail("structure", here, f"{here}: {b['project']} is held and never prints"))
            continue
        if header in corpus.roles and header not in headers_for(corpus, p):
            out.append(fail("structure", here, f"{here}: {b['project']} prints under {', '.join(headers_for(corpus, p))}, not {header}"))
        if project_header.setdefault(b["project"], header) != header:
            out.append(fail("structure", here, f"{here}: {b['project']} already prints under {project_header[b['project']]}: "
                                               "one project's bullets print under one header"))
        known = {f["id"]: f for f in p.get("facts", [])}
        for fid in b["facts"]:
            if fid not in known:
                out.append(fail("structure", here, f"{here}: {fid} is not a fact of {b['project']}"))
            elif not ledger.page_fact(known[fid], p):
                out.append(fail("structure", here, f"{here}: {fid} is held and never prints"))
        if b["bank"]:
            out += bank_failures(corpus, here, b)
        elif not b["facts"]:
            out.append(fail("structure", here, f"{here}: a written bullet cites the facts it states, and this one cites none"))
        if written(b) and WRITTEN.search(b["text"]):
            out.append(fail("structure", here, f"{here}: no citation, URL or LaTeX in a bullet: Python adds the links"))
        if (key := tailor.normalized(b["text"])) in texts:
            out.append(fail("structure", here, f"{here}: the same bullet prints twice"))
        texts.add(key)
    out += pin_failures(corpus, reply)
    if not reply["summary"]:
        out.append(fail("structure", "summary", "the summary is empty"))
    pages = {p["id"] for p in corpus.page_projects()}
    for i, s in enumerate(reply["summary"], 1):
        if not s["projects"] or not set(s["projects"]) <= pages:
            out.append(fail("structure", f"summary[{i}]", f"summary sentence {i} is tagged {s['projects']}, not page projects"))
    if not reply["skills"] or not all(r["terms"] for r in reply["skills"]):
        out.append(fail("structure", "skills", "every skills row needs terms"))
    jd = tailor.normalized(posting.get("jd_text") or "")
    for phrase in reply["phrases"]:
        if not phrase.strip() or tailor.normalized(phrase) not in jd:
            out.append(fail("structure", "phrases", f'claimed phrase "{phrase}" is not in the posting'))
    return out


def bank_failures(corpus: Corpus, here: str, bullet: dict) -> list[dict]:
    """A reused bank bullet: in the bank, backed by its project, unheld, word for word (§2.6)."""
    bid = bullet["bank"]
    if bid not in corpus.bank or bid not in corpus.backers:
        return [fail("structure", here, f"{here}: {bid} is not a bullet in the bank")]
    if bid in corpus.held or all(p.get("audience") != "page" for p in corpus.backers[bid]):
        return [fail("structure", here, f"{here}: {bid} is held and never prints")]
    out = []
    if bullet["project"] not in {p["id"] for p in corpus.backers[bid]}:
        out.append(fail("structure", here, f"{here}: {bid} is not a bullet of {bullet['project']}"))
    if tailor.normalized(bullet["text"]) != tailor.normalized(corpus.bank[bid][1]):
        out.append(fail("structure", here, f"{here}: {bid} is reused word for word or not named: print it as the bank has it"))
    return out


def pin_failures(corpus: Corpus, reply: dict) -> list[dict]:
    """J7 second in Jobigent whenever it prints; the five-papers line in the research role wherever Publications doesn't
    follow it, and never where it does (§2.6, The facts mode)."""
    out, order = [], reply["order"]
    by_header = {e["header"]: [b.get("bank") for b in e["bullets"]] for e in reply["entries"] if e["bullets"]}
    for bid, (header, at) in corpus.entry_pins.items():
        if header in by_header and bid not in corpus.held and (len(by_header[header]) < at or by_header[header][at - 1] != bid):
            out.append(fail("structure", header, f"{bid} prints at place {at} in {header} whenever that entry prints, as the bank "
                                                 "has it", pinned=bid))
    if PAPERS_LINE in corpus.bank and PAPERS_LINE not in corpus.held and RESEARCH in order and PUBLICATIONS in order:
        follows = order.index(PUBLICATIONS) == order.index(RESEARCH) + 1
        printed = PAPERS_LINE in by_header.get("graHeader", [])
        if not follows and not printed:
            out.append(fail("structure", "graHeader", f"{PAPERS_LINE} prints in {RESEARCH} when {PUBLICATIONS} doesn't follow it",
                            pinned=PAPERS_LINE))
        elif follows and printed:
            out.append(fail("structure", "graHeader", f"{PAPERS_LINE} stays off when {PUBLICATIONS} follows {RESEARCH}: the list is "
                                                      "right there"))
    return out


def check_claims(corpus: Corpus, reply: dict, reader: ledger.Reading | None = None) -> list[dict]:
    """Layer 1: rule 5 on each written bullet against its cited facts alone, the bank's own check on a reused one, and
    the summary and skills as the bank mode checks them (§2.6)."""
    out, every_tech = [], ledger.all_tech(corpus.ledger["projects"])
    for header, at, b in all_bullets(reply):
        here = where(header, at)
        if written(b):
            found = ledger.check_generated(here, b["text"], [restricted(corpus.projects[b["project"]], b["facts"])], ledger=corpus.ledger,
                                           inventory=corpus.inventory, waivable=corpus.waivable, reader=reader)
        else:
            found = ledger.check_bullet(b["bank"], corpus.bank[b["bank"]][1], corpus.backers[b["bank"]], all_tech=every_tech,
                                        held_bullet=False)
        out += [fail("claims", here, m) for m in found]
    return out + tailor.check_claims(corpus, {"bullets": [], "summary": reply["summary"], "skills": reply["skills"]}, reader)


def lint_items(reply: dict) -> list[dict]:
    return ([{"where": where(h, at), "text": b["text"], "kind": "bullet"} for h, at, b in all_bullets(reply)]
            + [{"where": f"summary[{i}]", "text": s["text"], "kind": "summary"} for i, s in enumerate(reply["summary"], 1)]
            + [{"where": f"skills {r['label']}", "text": ", ".join(r["terms"]), "kind": "skills"} for r in reply["skills"]])


def check_tells(reply: dict) -> tuple[list[dict], dict]:
    """Layer 2: the lint list on every bullet, the summary and the skills rows."""
    report = ai_tells.check_ai_tells(lint_items(reply))
    return ([fail("ai_tells", h["where"], f"{h['where']}: {h['rule']} '{h['token']}' at offset {h['offset']}")
             for h in report["hard"]], report)


def check_clarity(corpus: Corpus, reply: dict, *, domain: str, core: list[str] | None = None) -> list[dict]:
    """Layer 3's deterministic half: one achievement, at most 32 words and no jargon for a written bullet, the cap of 6, and
    the summary's rules as the bank mode reads them (§2.6)."""
    out = []
    tech, plain_terms, domain_of = corpus.vocabulary
    read = lambda text: clarity.bullet_issues(text, tech=tech, plain=plain_terms, domain_of=domain_of, domain=domain,
                                         standards=corpus.standards)
    for header, at, b in all_bullets(reply):
        if written(b):
            here = where(header, at)
            out += [fail("clarity", here, f"{here}: {issue}") for issue in read(b["text"])]
            if MAX_WORDS < (words := len(b["text"].split())) <= clarity.MAX_WORDS:
                out.append(fail("clarity", here, f"{here}: long ({words} words, over {MAX_WORDS})"))
    out += version_failures(corpus, reply)
    for e in reply["entries"]:
        if clarity.over_cap(e["bullets"]):
            out.append(fail("clarity", e["header"], f"{e['header']} prints {len(e['bullets'])} bullets, over the "
                                                    f"{clarity.MAX_PER_ROLE} a role may print", bullets=len(e["bullets"])))
    sentences = [s["text"] for s in reply["summary"]]
    for i, s in enumerate(sentences, 1):
        out += [fail("clarity", f"summary[{i}]", f"summary[{i}]: {issue}") for issue in read(s) if issue.startswith("jargon")]
    shown = [(where(h, at), b["text"]) for h, at, b in all_bullets(reply)]
    for i, bid, why in clarity.summary_copies(sentences, shown, tech):
        out.append(fail("clarity", f"summary[{i}]", f"summary[{i}] {why}: name the theme, never the bullet's numbers or wording",
                        bullet=bid))
    if core is not None:
        for i, name in clarity.summary_tools(sentences, tech, core, standards=corpus.standards):
            out.append(fail("clarity", f"summary[{i}]", f"summary[{i}] names {name}, a detailed tool no core item asks for: "
                            "name the role's core requirements or the theme", tech=name))
    for i, why in record.summary_years(sentences, corpus.ledger):
        out.append(fail("clarity", f"summary[{i}]", f"summary[{i}] {why}: a skill's years come from the skills block only"))
    return out


def is_result(fact: dict) -> bool:
    """A number or an outcome: what one page states once. A role's period, a project's overview, a mechanism may be cited by
    several bullets (the checks of ced86aa)."""
    return fact.get("kind") in RESULT_KINDS or bool(fact.get("value"))


def stated(corpus: Corpus, bullet: dict) -> set[str]:
    """The result facts a printed bullet states: a written one's cited results; a bank one's, its version groups' facts and
    each result fact of its projects whose value it prints."""
    if written(bullet):
        p = corpus.projects[bullet["project"]]
        return {f["id"] for f in p.get("facts", []) if f["id"] in bullet["facts"] and is_result(f)}
    bid = bullet["bank"]
    out = {f for g in corpus.versions if bid in g["bullets"] for f in g["facts"]}
    text = pdf.squeezed(corpus.bank[bid][1])
    for p in corpus.backers.get(bid, []):
        for f in p.get("facts", []):
            values = [pdf.squeezed(v) for v in str(f.get("value") or "").split(";") if pdf.squeezed(v)]
            if is_result(f) and any(re.search(rf"(?<![0-9]){re.escape(v)}(?![0-9])", text) for v in values):
                out.add(f["id"])
    return out


EXEMPT_KINDS = ("context", "role")                  # a project's one-line overview, and his role and its period: any bullet may cite
                                                     # them (the check of e866f31)


BACKS = re.compile(rf"#\s*backs\s+((?:{ledger.BULLET_ID}|\w+)(?:,\s*(?:{ledger.BULLET_ID}|\w+))*)")
FOR_BULLETS = re.compile(rf"\bfor ((?:{ledger.BULLET_ID})(?:,\s*{ledger.BULLET_ID})*)\)")


def bank_cites(corpus: Corpus) -> dict[str, set[str]]:
    """Bank bullet ID -> the facts it cites, as the ledger records them: a fact whose line says "# backs L3, L3b", a fact
    whose text says "(... for G1, G1c)", and each result fact whose value the bullet prints (stated). Read once per corpus
    (the check of 1391ed6)."""
    if (cached := getattr(corpus, "_bank_cites", None)) is not None:
        return cached
    out: dict[str, set[str]] = {}
    for line in (corpus.config / "claims.yaml").read_text(encoding="utf-8").splitlines():
        if (fid := re.search(r"\bid:\s*([A-Z]+\d+)", line)) and (backs := BACKS.search(line)):
            for bid in re.split(r",\s*", backs[1]):
                out.setdefault(bid, set()).add(fid[1])
    for p in corpus.ledger["projects"]:
        for f in p.get("facts", []):
            for m in FOR_BULLETS.finditer(f.get("text", "")):
                for bid in re.split(r",\s*", m[1]):
                    out.setdefault(bid, set()).add(f["id"])
    for bid in corpus.bank:
        if bid in corpus.backers:
            out.setdefault(bid, set()).update(stated(corpus, {"bank": bid}))
    corpus._bank_cites = out
    return out


def group_facts(corpus: Corpus, group: dict) -> set[str]:
    """A version group's facts: those it lists, and every fact its bank bullets cite, an overview or role fact aside, so a
    written bullet citing CH12 can't print beside L3 (the check of 1391ed6)."""
    kinds = {f["id"]: f.get("kind") for f in corpus.projects[group["project"]].get("facts", [])}
    cited = {f for b in group["bullets"] for f in bank_cites(corpus).get(b, ())}
    return set(group["facts"]) | {f for f in cited if f in kinds and kinds[f] not in EXEMPT_KINDS}


def groups_of(corpus: Corpus, bullet: dict) -> set[int]:
    """The version groups a printed bullet falls in, by index in corpus.versions: a bank bullet's by its ID; a written
    one's, every group of its project whose facts include a fact it cites, an overview or role fact aside. Problem and mechanism
    facts count (the check of e866f31)."""
    if not written(bullet):
        return {i for i, g in enumerate(corpus.versions) if bullet["bank"] in g["bullets"]}
    kinds = {f["id"]: f.get("kind") for f in corpus.projects[bullet["project"]].get("facts", [])}
    cited = {f for f in bullet["facts"] if kinds.get(f) not in EXEMPT_KINDS}
    return {i for i, g in enumerate(corpus.versions) if g["project"] == bullet["project"] and cited & group_facts(corpus, g)}


def version_failures(corpus: Corpus, reply: dict) -> list[dict]:
    """One version of a piece of work a page: two printed bullets, bank or written, in one version group fail, the later
    one told (the check of e866f31); and a written bullet citing a result fact another printed bullet already states
    (the checks of ced86aa)."""
    out, bullets = [], all_bullets(reply)
    groups = [groups_of(corpus, b) for _, _, b in bullets]
    states = [stated(corpus, b) for _, _, b in bullets]
    for i, (header, at, b) in enumerate(bullets):
        here = where(header, at)
        label = b["bank"] if b.get("bank") else here
        clash = next(((j, g) for j in range(i) for g in sorted(groups[i] & groups[j])), None)
        if clash:
            j, g = clash
            h2, at2, other = bullets[j]
            out.append(fail("clarity", here, f"{here}: {label} and {other.get('bank') or where(h2, at2)} at {where(h2, at2)} are "
                                             f"versions of one piece of work ({corpus.versions[g]['states']}): a page prints one",
                            group=corpus.versions[g]["states"]))
            continue
        if b.get("bank"):
            continue
        for j, (h2, at2, other) in enumerate(bullets):
            if j == i or (j > i and written(other)) or groups[i] & groups[j]:   # the later one told; a group is told once
                continue
            if shared := sorted(states[i] & states[j]):
                out.append(fail("clarity", here, f"{here}: cites {', '.join(shared)}, a result {where(h2, at2)} already states: "
                                                 "a page prints one version of a piece of work", facts=shared))
                break
    return out


def judged(corpus: Corpus, reply: dict, readers: tailor.Readers) -> list[dict]:
    """Layer 4: the entailment judge on each written bullet against its cited facts alone, then on the summary as the
    bank mode asks it (§2.6). A reused bank bullet was judged when it was approved."""
    out = []
    for header, at, b in all_bullets(reply):
        if written(b):
            verdict = readers.entailment_judge(project_facts=cited_facts(corpus, b), text=b["text"], restatement="none")
            out += tailor.judge_failures(where(header, at), verdict)
    failures, _, _ = tailor.check_readers(corpus, {"summary": reply["summary"]}, readers)
    return out + failures


def cited_facts(corpus: Corpus, bullet: dict) -> str:
    """The judge's field for a written bullet: its project's employer, dates, paper and role, and its cited facts only."""
    return tailor.facts_block(corpus, [restricted(corpus.projects[bullet["project"]], bullet["facts"])])


# ---------------------------------------------------------------- the render


@dataclass
class Marks:
    """What Python puts on a written bullet from its project's exemplars: links outside the citation, the bank's bold
    phrases and the numbers inside them, and the citation itself (§2.6, The facts mode)."""
    links: dict = field(default_factory=dict)        # plain words -> URL
    bold: set = field(default_factory=set)           # phrases the bank bolds
    numbers: set = field(default_factory=set)        # numbers inside them
    citation: str = ""                               # left out of the public code: the working candidate's own material


def marks(corpus: Corpus, project_id: str) -> Marks:
    found = Marks()
    project = corpus.projects[project_id]
    for bid in project.get("exemplars", []):
        if bid not in corpus.bank:
            continue
        raw = corpus.raw_macro(corpus.bank[bid][0])
        cite = CITATION.search(raw)
        if project.get("paper") and cite and "\\href" in cite[1] and not found.citation:
            found.citation = cite[0].rstrip(". ")
        for m in re.finditer(r"\\href\{([^}]*)\}\{([^}]*)\}", raw):
            if not (cite and m.start() >= cite.start()):
                found.links.setdefault(ledger.plain(m[2]), m[1])
        for m in re.finditer(r"\\textbf\{([^{}]*)\}", raw):
            words = ledger.plain(m[1])
            found.bold.add(words)
            found.numbers |= set(NUMBER.findall(words))
    return found


def render_bullet(text: str, mark: Marks) -> str:
    """A written bullet as LaTeX: its project's links and bold where the same words recur, the bank's bolded numbers bold,
    each at its first whole-word occurrence, then the citation Python appends (§2.6, The facts mode)."""
    text = " ".join(text.split()).rstrip(".")
    kept: list[str] = []

    def hold(m, tex):
        kept.append(tex)
        return f"\0{len(kept) - 1}\0"

    spans = [(w, rf"\href{{{u}}}{{{escape(w)}}}") for w, u in mark.links.items()]
    spans += [(w, rf"\textbf{{{escape(w)}}}") for w in mark.bold]
    for words, tex in sorted(spans, key=lambda s: -len(s[0])):
        if words:
            text = re.sub(rf"(?<![\w\0]){re.escape(words)}(?![\w\0])", lambda m, t=tex: hold(m, t), text, count=1)
    text = NUMBER.sub(lambda m: hold(m, rf"\textbf{{{escape(m[0])}}}") if m[0] in mark.numbers else m[0], text)
    pieces = re.split(r"\0(\d+)\0", text)
    body = "".join(kept[int(p)] if i % 2 else escape(p) for i, p in enumerate(pieces))
    return f"{body} {mark.citation}." if mark.citation else f"{body}."


def printed_text(corpus: Corpus, bullet: dict) -> str:
    """A bullet as a reader sees it: the bank's text, or the written text with its citation (§2.6)."""
    if not written(bullet):
        return corpus.bank[bullet["bank"]][1]
    if bullet.get("rewritten") and marks(corpus, bullet["project"]).citation:   # a paper's plan rewrite: its own citation (0238)
        return " ".join(bullet["text"].split())
    cite = marks(corpus, bullet["project"]).citation
    return " ".join(bullet["text"].split()).rstrip(".") + (f" {ledger.plain(cite)}." if cite else ".")


def page_ids(corpus: Corpus, reply: dict) -> list[str]:
    """An ID for each bullet on the page, in print order, so the page reads as the review and the page read expect:
    a reused bullet's own, a written one an unused bank ID of its project, else of its header, else any (§2.6)."""
    used = {b["bank"] for _, _, b in all_bullets(reply) if b.get("bank")}
    out = []
    for header, _, b in all_bullets(reply):
        if b.get("bank"):
            out.append(b["bank"])
            continue
        own = [bid for bid in corpus.projects.get(b["project"], {}).get("exemplars", []) if bid in corpus.bank]
        near = [bid for bid in corpus.bank if bid in corpus.backers and tailor.role_of(corpus, bid) == header]
        pick = next((bid for bid in [*own, *near, *corpus.bank] if bid not in used and re.fullmatch(ledger.BULLET_ID, bid)), "")
        used.add(pick)
        out.append(pick)
    return out


def render(corpus: Corpus, reply: dict, letter: str | None = None) -> str:
    """The .tex: the base exemplar's preamble and contact line (variant `letter`'s, the bank mode's plan; else E's), the
    summary, then each section in the reply's order from
    the shared blocks and the reply's entries, and the skills rows last (§2.6, The facts mode)."""
    first = corpus.exemplars[letter] if letter in corpus.exemplars else base(corpus)
    src = first["src"]
    head = src[:src.index("\\cvsummary")]
    summary = tailor.render_text(" ".join(s["text"] for s in reply["summary"]), first["summary"])
    parts = [head, f"\\cvsummary{{{summary}}}\n"]
    ids = {(h, at): bid for (h, at, _), bid in zip(all_bullets(reply), page_ids(corpus, reply))}   # by place: sections reorder
    by_section: dict[str, list[dict]] = {}
    for e in reply["entries"]:
        if e["bullets"] and (section := section_of(e["header"])):
            by_section.setdefault(section, []).append(e)
    for name in reply["order"][1:-1]:
        if name in ROLE_SECTIONS:
            blocks = []
            for e in by_section.get(name, []):
                items = []
                for at, b in enumerate(e["bullets"], 1):
                    bid = ids[(e["header"], at)]
                    if b.get("rewritten") and marks(corpus, b["project"]).citation:   # a paper's plan rewrite keeps its
                        # own citation (citation_lost), linked as its bank line links it, never a second appended (0238)
                        items.append(f"  \\cvitem{{{tailor.render_text(b['text'], corpus.raw_macro(corpus.bank[b['bank']][0]))}}}  % {bid} rewritten")
                    elif written(b):
                        items.append(f"  \\cvitem{{{render_bullet(b['text'], marks(corpus, b['project']))}}}  % {bid} rewritten")
                    else:
                        items.append(f"  \\cvitem{{\\{corpus.bank[b['bank']][0]}}}  % {bid}")
                blocks.append("\\%s\n\\begin{cvbullets}\n%s\n\\end{cvbullets}\n" % (e["header"], "\n".join(items)))
            body = "\n".join(blocks)
        elif name == EDUCATION:
            body = section_body(src, EDUCATION) or "\\eduTidewater"
        else:
            body = SHARED.get(name, "")
        parts.append(f"\n%---------------------------------------------------------------\n\\section{{{name}}}\n{body.rstrip()}\n")
    term = lambda t: corpus.tied_terms.get(t) or escape(t)
    rows = "\n".join(f"\\cvskill{{{escape(r['label'])}}}{{{', '.join(map(term, r['terms']))}}}" for r in reply["skills"])
    parts.append(f"\n%---------------------------------------------------------------\n\\section{{{SKILLS}}}\n\\vspace{{2pt}}\n{rows}\n")
    parts.append("\n\\end{document}\n")
    return tailor.raised_tex("".join(parts), reply.get(tailor.RAISED))   # sections moved up to page 1's foot (issue 994)


def layout(corpus: Corpus, reply: dict) -> dict:
    """pdf.layout_checks' targets: the first role section whole on page 1, Education on page 1 (issue 627), no page ending
    on a heading, every page after the first starting with a section heading or a role's title (issue 555), the skills
    rows' labels (§2.6, The facts mode)."""
    headings = [s for s in reply["order"] if s != SUMMARY]
    starts = list(headings)
    printed_entries = [e for e in reply["entries"] if e["bullets"] and section_of(e["header"]) in reply["order"]]
    for e in printed_entries:
        if line := corpus.roles.get(e["header"]):
            headings += [review_inputs.role_title(line), *(l.strip(" ()") for l in line.splitlines()[1:])]
            starts.append(review_inputs.role_title(line))
    out = {"headings": headings, "starts": starts, "skills": [r["label"] for r in reply["skills"]], "skills_split": False}
    if PUBLICATIONS not in reply["order"]:           # no publications list: page 2 may run shorter (issue 558)
        out["min_last"] = pdf.MIN_LAST_PAGE_LINES_NO_LIST
    exemplar = corpus.exemplars.get(reply.get("variant")) or base(corpus)
    if EDUCATION in reply["order"] and (education := review_inputs.education_target(exemplar["src"], corpus.bank_src)):
        out["page_one"] = [education]               # left out of the public code: the working candidate's own material
    anchor = next((s for s in reply["order"] if s in ROLE_SECTIONS), None)
    entries = [e for e in printed_entries if section_of(e["header"]) == anchor]
    if entries and entries[0]["header"] in corpus.roles:
        out["anchor"] = (review_inputs.role_title(corpus.roles[entries[0]["header"]]),
                         [printed_text(corpus, b) for e in entries for b in e["bullets"]])
    return out


def check_page(corpus: Corpus, compiled: tailor.Compiled, reply: dict, allowed: tuple) -> list[dict]:
    """The compile, then every FAIL line of the page's checks: two pages, page 2 at least 15 lines, the anchor whole on
    page 1, no page ending on a heading, the links and the omit list (§2.6, The facts mode). The Jobigent entry prints on
    any page since issue 556, so nothing here reads it."""
    if compiled.errors:
        return [fail("compile", "latex", line) for line in compiled.errors]
    failures = []
    for status, label, detail in validate_pdf(compiled, reply, corpus, allowed):
        if status == "pass":
            continue
        message, data = f"{label}{f' ({detail})' if detail else ''}", {}
        if label.startswith("page count") and pdf.page_count(compiled.pdf) > tailor.PAGES:
            over = pdf.overflow_lines(compiled.pdf, tailor.PAGES)
            message, data = f"{message}: over by about {over} lines, the lines printed past page {tailor.PAGES}", {"over": over}
        elif label.startswith("page count") and (got := re.search(r"got (\d+)", detail or "")) and int(got[1]) < tailor.PAGES:
            message, data = f"{message}: too short, it ends on page 1; add length", {"short": True}
        failures.append(fail("pdf", label, message, **data))
    return failures


def validate_pdf(compiled: tailor.Compiled, reply: dict, corpus: Corpus, allowed: tuple) -> list[tuple[str, str, str]]:
    return pdf.validate(str(compiled.pdf), pages=tailor.PAGES, keywords=[" ".join(p.split()) for p in reply["phrases"]],
                        layout=layout(corpus, reply), **({"allowed": allowed} if allowed else {}))


SKILLS_LONE = "no skills line holds a single item"   # pdf.layout_checks' label, which the render answers by ordering (Nov 9)
SKILL_ORDERS = 4                                     # the orders tried beside the model's: each one compile


def lone_rows(texts: list[str], labels: list[str], headings=()) -> dict[str, str]:
    """{row label: its last printed line} for each skills row with a wrapped line holding a single item (no comma), read
    from the page's text as pdf.skill_breaks reads it, row by row (the first A/B run, Nov 9)."""
    starts = {pdf.squeezed(label): label for label in labels}
    stops = {pdf.squeezed(h) for h in headings if h}
    rows: dict[str, list[str]] = {}
    for text in texts:
        row = None
        for line in text.splitlines():
            flat, shown = pdf.squeezed(line), " ".join(line.split())
            if not flat or flat in stops:
                row = None
                continue
            head = next((label for key, label in starts.items() if flat.startswith(key)), None)
            if head and re.match(r"\s*[^:,]+:", line):
                row = head
                rows[row] = []
            elif row:
                rows[row].append(shown)
    return {label: lines[-1] for label, lines in rows.items() if any("," not in l for l in lines)}


def skill_orders(terms: list[str]) -> list[list[str]]:
    """The orders a row is tried in, the model's first item first in every one (the posting's stack leads; the check of
    7b35b3d): the rest longest first, so the row's last line takes the short ones; the two shortest moved to the end;
    the rest shortest first; the rest long and short in turn."""
    head, rest = terms[:1], terms[1:]
    shortest = sorted(rest, key=len)[:2]
    by_length = sorted(rest, key=len, reverse=True)
    turns = [by_length[k // 2] if k % 2 == 0 else by_length[-(k // 2) - 1] for k in range(len(by_length))]
    candidates = [head + by_length, head + [t for t in rest if t not in shortest] + shortest,
                  head + sorted(rest, key=len), head + turns]
    out = []
    for c in candidates:
        if c != terms and c not in out:
            out.append(c)
    return out[:SKILL_ORDERS]


def settle_skills(skills: list[dict], lone_of) -> tuple[list[dict], dict[str, str]]:
    """The skills rows ordered so no wrapped line holds a single item (the first A/B run, Nov 9): `lone_of(rows)` builds a
    page with those rows and returns {label: last line} for each row that still has one. The model's order first; then
    each candidate order applied to every row that fails, the first that clears them all kept. (rows, what still
    fails), the rows the fewest failures came from when no order clears them."""
    bad = lone_of(skills)
    best = (skills, bad)
    for k in range(SKILL_ORDERS):
        if not best[1]:
            break
        tried = [{**r, "terms": (skill_orders(r["terms"]) + [r["terms"]] * SKILL_ORDERS)[k]} if r["label"] in bad else r
                 for r in skills]
        if tried == best[0]:
            continue
        found = lone_of(tried)
        if len(found) < len(best[1]):
            best = (tried, found)
    return best


def lone_failure(label: str, last: str) -> dict:
    return fail("pdf", SKILLS_LONE, f"{SKILLS_LONE}: no order of the {label} row keeps every line to two items or more; its "
                                    f"last line is \"{last}\": shorten the row or move an item to another", row=label, last=last)


def founding_printed(corpus: Corpus, reply: dict) -> tuple:
    """The printed text of each founding bullet the page reuses from the bank, word for word: what the omit list's
    founding rules are lifted for, on every page since issue 76 (§2.6)."""
    return tuple(corpus.bank[b["bank"]][1] for _, _, b in all_bullets(reply) if b.get("bank") in corpus.founding)


# ---------------------------------------------------------------- the loop


class Run:
    """What one job's facts passes share (§2.6, The facts mode)."""

    def __init__(self, conn: sqlite3.Connection, job_id: int, posting: dict):
        self.conn, self.job_id, self.posting = conn, job_id, posting
        self.names = tailor.names_reader(conn, job_id)   # the name reader's answers, kept across the job's passes (#72)
        self.corpus = Corpus()
        self.company = db.posting_company(conn, posting["id"])
        self.domain = "travel" if tailor.TRAVEL.search(posting["jd_text"] or "") else ""
        self.fixed = prompt_fields(self.corpus)
        self.readers = tailor.Readers(conn, job_id)
        self.history: list[dict] = []
        self.revision = "none"
        self.last_reply: dict | None = None


def bullets_view(corpus: Corpus, reply: dict) -> list[dict]:
    """Each bullet with its place, project, cited facts and bank line, as the result and the bench keep them."""
    ids = page_ids(corpus, reply) if all(b["project"] in corpus.projects for _, _, b in all_bullets(reply)) else []
    return [{"where": where(h, at), "header": h, "text": b["text"], "project": b["project"], "facts": b["facts"],
             "bank": b.get("bank"), **({"page_id": ids[i]} if ids else {})}
            for i, (h, at, b) in enumerate(all_bullets(reply))]


def run_pass(run: Run, n: int) -> tailor.Page | None:
    """One facts pass: the reply, its layers, its page built and checked, the judges on a page that could be sent. The
    Page, or None when a layer failed, whose failures the next pass reads (§2.6, The facts mode). A job you cancelled
    starts no pass (§2.1, Cancelling)."""
    jobs.stop_point(run.conn, run.job_id)
    corpus = run.corpus
    fixed, below = run.fixed, posting_fields(corpus, run.posting, run.company, run.revision)
    reads = {"research": tailor.page_research(run), "degree": tailor.page_degree(run)}   # before the paid call (issue 627)
    got = llm.call(PROMPT, conn=run.conn, job_id=run.job_id, reply=FactsReply, facts=fixed["facts"], frame=fixed["frame"],
                   pinned=fixed["pinned"], industry_years=fixed["industry_years"], not_in_inventory=fixed["not_in_inventory"],
                   working_familiarity=fixed["working_familiarity"], skills_terms=fixed["skills_terms"],
                   skills_labels=fixed["skills_labels"], company=below["company"], title=below["title"], jd=below["jd"],
                   requirements=below["requirements"], revision=below["revision"])
    reply = run.last_reply = got.fields
    reply["research"], reply["degree"] = reads["research"], reads["degree"]   # kept on the page: a rebuild never asks twice
    first = tailor.education_first(reads)            # Education on page 1, placed by code, first where it leads (issue 627)
    placed_order = tailor.education_placed(reply["order"], first is not None)
    education = [] if placed_order == reply["order"] else [{
        "what": f"moved {EDUCATION} " + (f"directly after {SUMMARY}" if first else "directly after the first work section"),
        "why": tailor.EDUCATION_FIRST[first] if first else "Education prints on page 1 of every page"}]
    reply["order"] = placed_order
    if reads["degree"].get("failed"):
        education.append({"what": "read the posting as asking for no master's or doctorate", "why": "Jev's degree read failed",
                          "said": reads["degree"].get("said") or tailor.DEGREE_FAILED_SAID})
    failures = check_structure(corpus, reply, posting=run.posting, company=run.company)
    compiled, report, warnings, added = None, {"contraction_rate": None, "warn": []}, [], []
    if not failures:
        added = tailor_skills.add(corpus, reply, run.posting or {})   # the posting's skills, by Python (issue 364)
        failures = ledger.batched(run.names, lambda reader: check_claims(corpus, reply, reader))   # one name call a pass (#72)
        tells, report = check_tells(reply)
        failures += tells + check_clarity(corpus, reply, domain=run.domain, core=tailor.core_texts(run.posting))
        warnings = [f"{w['where']}: {w['rule']}" + (f" '{w['token']}'" if w["token"] else "") for w in report["warn"]]
        if len(reply["phrases"]) < tailor.MIN_PHRASES:
            warnings.append(f"phrases: only {len(reply['phrases'])} claimed from the posting, fewer than {tailor.MIN_PHRASES}")
        while True:                                  # an added term that overflows the page goes, the last first (issue 364)
            compiled = tailor.compile_latex(tailor.write_tex(corpus, render(corpus, reply), run.job_id, n))
            page = check_page(corpus, compiled, reply, founding_printed(corpus, reply))
            if any(f["where"] == SKILLS_LONE for f in page):  # the render orders the rows; the model can't see where they wrap
                compiled, page = skills_settled(run, n, reply, compiled, page)
            if not added or not tailor.skills_overflow(page, compiled):
                break
            tailor_skills.drop_last(reply, added)
        failures += page
    if not failures:                                 # the paid judges only on a page that could be sent
        failures = judged(corpus, reply, run.readers)
    run.history.append({"pass": n, "failures": failures, "warnings": warnings, "order": reply["order"],
                        "order_reason": reply["order_reason"], "bullets": bullets_view(corpus, reply),
                        **({"applied": education + tailor_skills.applied(added)} if added or education else {})})
    plain.annotate(run.history[-1], tailor.view_names(corpus))   # each line's sentence, stored beside it (§2.6)
    if failures:
        run.revision = tailor.revision_field(reply, failures)
        return None
    return tailor.Page(n, compiled, got, report, [], warnings, None)


def skills_settled(run: Run, n: int, reply: dict, compiled: tailor.Compiled, page: list[dict]) -> tuple[tailor.Compiled, list[dict]]:
    """Order the skills rows until no wrapped line holds a single item, each order compiled; the reply takes the order
    that printed, so `last_reply` is the page. What still fails names its row and last line (the first A/B run)."""
    corpus, built = run.corpus, {}
    labels, headings = [r["label"] for r in reply["skills"]], layout(corpus, reply)["headings"]

    def lone_of(rows):
        key = repr(rows)
        if key not in built:
            if rows == reply["skills"] and not built:
                built[key] = compiled
            else:
                tried = {**reply, "skills": rows}
                built[key] = tailor.compile_latex(tailor.write_tex(corpus, render(corpus, tried), run.job_id, f"{n}-skills{len(built)}"))
        found = built[key]
        return lone_rows(pdf.page_texts(str(found.pdf)), labels, headings) if not found.errors else {}

    rows, still = settle_skills(reply["skills"], lone_of)
    if rows != reply["skills"]:
        reply["skills"] = rows
        compiled = built[repr(rows)]
        page = check_page(corpus, compiled, reply, founding_printed(corpus, reply))
    if still:
        page = [f for f in page if f["where"] != SKILLS_LONE] + [lone_failure(label, last) for label, last in still.items()]
    return compiled, page


def review_letter(posting: dict, reply: dict) -> str:
    """The variant whose traits a review of this page reads: the posting's own, else E for a page Research leads, else C."""
    if posting.get("variant"):
        return posting["variant"]
    return "E" if next((s for s in reply["order"] if s in ROLE_SECTIONS), None) == RESEARCH else "C"


def facts_loop(conn: sqlite3.Connection, job_id: int, posting: dict) -> dict:
    """At most policy.tailor_passes facts passes; the first page that passes every layer lands, its review a scorecard
    when policy.review_in_tailor is on, never a revise or a park. Otherwise it parks as the bank mode does (§2.6)."""
    run = Run(conn, job_id, posting)
    try:
        for n in range(1, llm.policy()["tailor_passes"] + 1):
            page = run_pass(run, n)
            if page is None:
                continue
            reply, columns = page.got.fields, review.NO_REVIEW
            letter = review_letter(posting, reply)
            if tailor.review_in_tailor():
                read = tailor.recruiter_review_hook(page.compiled, posting=posting, variant=letter, corpus=run.corpus, conn=conn, job_id=job_id)
                run.history[-1]["review"] = read.stored
                columns, page = read.columns, tailor.Page(page.n, page.compiled, page.got, page.report, [], page.warnings, read)
            application_id, path = tailor.land(conn, posting, job_id, page.compiled, page.got, posting.get("variant"), columns)
            shutil.rmtree(tailor.work_dir(job_id), ignore_errors=True)
            return {"posting_id": posting["id"], "application_id": application_id, "mode": "facts", "variant": None,
                    "review_letter": letter, "order": reply["order"], "order_reason": reply["order_reason"], "passes": len(run.history),
                    "landed_pass": page.n, "review_score": page.review.score if page.review else None,
                    "review_verdict": page.review.verdict if page.review else None, "bullets": bullets_view(run.corpus, reply),
                    "summary": reply["summary"], "skills": reply["skills"], "phrases": reply["phrases"], "warnings": list(page.warnings),
                    "contraction_rate": page.report["contraction_rate"],
                    "models": {PROMPT: {"model": page.got.model, "prompt_hash": page.got.prompt_hash}, **run.readers.models},
                    "resume_path": path, "tex_path": str(Path(path).with_suffix(".tex")), "last_reply": reply,
                    "layers": run.history}
        raise jobs.NeedsInput("tailor_passes", detail={"last_reply": run.last_reply})
    except jobs.NeedsInput as parked:
        parked.detail = {"last_reply": run.last_reply, **(parked.detail or {}), "mode": "facts", "passes": run.history,
                         "work_dir": tailor.relative(tailor.work_dir(job_id))}
        raise
    except jobs.Cancelled:                           # you cancelled it: no page, and no folder kept for one (§2.1, Cancelling)
        shutil.rmtree(tailor.work_dir(job_id), ignore_errors=True)
        raise
