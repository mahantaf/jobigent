"""
The page functions the plan route, the page fill and `cli refresh-pages` build a page with: the section names, the render
of a page in its order from the shared blocks, its layout and page checks, and the skills rows' order. Implements
docs/architecture.md §2.6 (The facts mode).

They were half of the tailor's facts mode (Robin, Nov 9), which wrote bullets from the ledger's facts and is retired
(issue 1637): no job runs it, whatever policy.tailor_mode says. A page takes its shape here: the sections in order, and
entries, each a role header with its bullets (`tailor.plan_view` puts a plan page's reply in it). Python writes every URL
and all the LaTeX.
"""

import re
from dataclasses import dataclass, field

from pydantic import BaseModel

from jobagent.agents import tailor
from jobagent.agents.tailor import CITATION, Corpus, Sentence, SkillRow, escape, fail
from jobagent.verify import ledger, pdf, review_inputs

SUMMARY, RESEARCH, INDUSTRY, PROJECTS = "Summary", "Research Experience", "Industry Experience", "Projects"
PUBLICATIONS, EDUCATION, SERVICE, SKILLS = "Publications", "Education", "Peer-Review Service", "Skills"
SECTIONS = (SUMMARY, RESEARCH, INDUSTRY, PROJECTS, PUBLICATIONS, EDUCATION, SERVICE, SKILLS)
REQUIRED = (SUMMARY, RESEARCH, INDUSTRY, PUBLICATIONS, EDUCATION, SKILLS)   # every variant prints these; the rest may go
ROLE_SECTIONS = (RESEARCH, INDUSTRY, PROJECTS)
SHARED = {PUBLICATIONS: "\\pubsAll", SERVICE: "\\serviceAll"}   # fixed blocks
BASES = ("E", "A", "B", "C", "D")                    # the exemplar whose preamble, contact line and education the page takes
PAPERS_LINE = "G10"                                  # the five-papers line, printed verbatim where the research role summarizes
RESEARCH_TITLE = re.compile(r"\bresearch", re.I)     # a title that says Research: Research leads (Robin, Nov 9)
NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*\+?%?x?(?!\w)")


class FactBullet(BaseModel):
    text: str
    project: str
    facts: list[str] = []
    bank: str | None = None                          # a bank bullet's ID when it is reused word for word


class Entry(BaseModel):
    header: str
    bullets: list[FactBullet]


class FactsReply(BaseModel):
    """The retired tailor_facts prompt's reply (§2.6, The facts mode), kept while `cli eval` names it."""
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


def all_bullets(reply: dict) -> list[tuple[str, int, dict]]:
    """(header, place from 1, bullet) for every bullet, in print order."""
    return [(e["header"], i, b) for e in reply["entries"] for i, b in enumerate(e["bullets"], 1)]


def written(bullet: dict) -> bool:
    """Written text, not a bank line: a facts bullet with no bank ID, or a plan bullet's rewrite (rf-final2, Nov 10)."""
    return not bullet.get("bank") or bool(bullet.get("rewritten"))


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
