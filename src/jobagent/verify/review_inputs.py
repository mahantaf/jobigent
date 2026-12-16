"""
The recruiter review's inputs for one résumé and one posting. Implements
docs/architecture.md §2.6 ("After the layers").

Moved from tools/review_inputs.py in step 8a; that script now wraps this
module and prints the filled prompt through llm.py. This module builds the
fields of the recruiter_review prompt and never reads the prompt file (§3):

  skim_view      what a recruiter takes in first: summary, section headings,
                 each role's title/employer/dates, the first bullet per role,
                 a rewritten bullet's own text and never the bank's
  resume_text    the compiled PDF as an ATS extracts it (pypdf, layout mode), a
                 "--- page 2 ---" line marking the page break
  bank           every unheld bullet NOT on this page, by ID, grouped by the role
                 it prints under, for swaps and adds, a selection marked as one
  selections     the page's lines that are selections, not work
  pinned         the page's lines pinned to its variant (meta.pinned)
  requirements   the posting's one list, numbered: every review of it reads the same items
  target_traits  the variant's through-line traits from cv-rules.md's THE THROUGH-LINE section

The page is read from the .tex that was compiled, so the review sees what
printed. The variant's letter is an argument, because the tailor's file is
always Robin_Vale_Resume.tex, and it never reaches a field.

Functions raise on missing input and never exit or print (§2.6).
"""

import copy
import functools
import pathlib
import re

from jobagent.yamlio import load_yaml
from jobagent.verify import review_score
from jobagent.verify.clarity import ROLE_HEADERS, page_lines, pairs_of, pinned_of, selections_of, versions_of   # ROLE_HEADERS: by page_role
from jobagent.verify.ledger import BULLET_ID, founding_bullets, founding_excluded, load_bank, plain
from jobagent.verify.pdf import ANCHOR, LIST_ON_PAGE_TWO, MIN_LAST_PAGE_LINES_NO_LIST, PAGE_ONE
from jobagent.verify.pdf import marked_text as pdf_text   # pages joined at a "--- page N ---" line (§2.6)


def read_claims(latex_dir):
    """claims.yaml, beside the variants or one folder up: parsed once per file as it stands (cached by its path,
    modification time, change time and size), each caller handed its own copy, so no caller can change another's."""
    latex_dir = pathlib.Path(latex_dir)
    for path in (latex_dir / "claims.yaml", latex_dir.parent / "claims.yaml"):
        if path.exists():
            stat = path.stat()
            return copy.deepcopy(_parsed_claims(str(path.resolve()), stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size))
    raise FileNotFoundError(f"claims.yaml not found in {latex_dir} or {latex_dir.parent}")


@functools.lru_cache(maxsize=16)
def _parsed_claims(path, mtime, ctime, size):
    return load_yaml(pathlib.Path(path).read_text(encoding="utf-8"))


def held_bullets(latex_dir):
    """meta.held_bullets from claims.yaml."""
    meta = read_claims(latex_dir).get("meta") or {}
    return set(meta.get("held_bullets") or [])


def selection_bullets(latex_dir):
    """meta.selection_bullets from claims.yaml."""
    return selections_of(read_claims(latex_dir))


TAKEAWAYS = 3                                        # what a page reader keeps of the summary, and of each role (§2.6)
# Every header a bullet prints under: the three roles, and each Projects entry's \proj...Header (§2.6).
HEADERS = r"graHeader|northwindSeniorHeader|northwindEngHeader|proj[A-Z][A-Za-z]*Header"


def entries_of(ledger):
    """Bullet ID -> the Projects entry header it prints under, from each project's `entry` (§2.6)."""
    return {bid: p["entry"]["header"] for p in ledger.get("projects") or [] if p.get("entry")
            for bid in p["entry"].get("bullets") or []}


def header_of(project, bid, entries):
    """The header a bullet of `project` prints under: its Projects entry's, else by page_role (§2.6)."""
    return entries.get(bid) or ROLE_HEADERS.get(project.get("page_role"), "graHeader")


def bullet_roles(latex_dir):
    """Bullet ID -> the header it prints under: a Projects entry's, else its first project's page_role,
    as the render places it (§2.6)."""
    claims = read_claims(latex_dir)
    entries, roles = entries_of(claims), {}
    for p in claims.get("projects") or []:
        for bid in p.get("exemplars") or []:
            roles.setdefault(bid, header_of(p, bid, entries))
    return roles


def version_groups(latex_dir):
    """The ledger's version groups, from claims.yaml's `versions` (§2.6)."""
    return versions_of({"projects": read_claims(latex_dir).get("projects") or []})


def paired_bullets(latex_dir):
    """Bullet ID -> the IDs it must print directly under, from claims.yaml's `pairs`."""
    return pairs_of({"projects": read_claims(latex_dir).get("projects") or []})


def arg_after(src, macro):
    """Text of the brace group following \\macro, honoring nested braces and
    skipping an escaped one."""
    i = src.find("\\" + macro + "{")
    if i < 0:
        return ""
    i += len(macro) + 2
    depth, out = 1, []
    while i < len(src) and depth:
        c = src[i]
        if c == "\\" and i + 1 < len(src):
            out.append(src[i:i + 2])
            i += 2
            continue
        depth += (c == "{") - (c == "}")
        if depth:
            out.append(c)
        i += 1
    return "".join(out)


UNESCAPES = {r"\&": "&", r"\#": "#", r"\_": "_", r"\$": "$", r"\{": "{", r"\}": "}",
             r"\textbackslash{}": "\\", r"\textasciicircum{}": "^"}
# A bullet's line in a block: its \cvitem, then the ID in the line's own comment, so a "\%" in a rewrite is never one.
ITEM = re.compile(rf"^[ \t]*(\\cvitem\{{.*\}})[ \t]*(?<!\\)%[ \t]*({BULLET_ID})([ \t]+rewritten)?[ \t]*$", re.M)


def printed_text(tex):
    """LaTeX a page holds as a reader sees it: what tailor.escape wrote, undone."""
    text = plain(tex)
    for escaped, char in UNESCAPES.items():
        text = text.replace(escaped, char)
    return text


def page_items(src):
    """(bullet ID, rewritten, the rewrite's plain text or None) for each \\cvitem printed, in order."""
    return [(m[2], bool(m[3]), printed_text(arg_after(m[1], "cvitem")) if m[3] else None) for m in ITEM.finditer(src)]


def role_lines(bullets_src):
    """header macro name -> 'Title, Employer, Dates (+ italic sub-line)'"""
    roles = {}
    for name in re.findall(rf"\\newcommand\{{\\({HEADERS})\}}", bullets_src):
        body = arg_after(bullets_src, f"newcommand{{\\{name}}}")
        arg = r"\{((?:[^{}]|\{[^{}]*\})*)\}"          # one level of nested braces: a linked title
        m = re.search(rf"\\cvrole{arg}{arg}{arg}", body)
        if not m:
            continue
        title, org, dates = (plain(x).replace("---", "").replace("--", "–").strip() for x in m.groups())
        line = ", ".join(x for x in (title, org.strip(" ,"), dates) if x)   # an entry may print no dates (Driftwood)
        sub = re.search(r"\\cvsub\{\\textit\{(.*)\}\}", body)
        if sub:
            official = plain(sub.group(1)).replace(r"$\cdot$", "·").replace("--", "–")
            line += "\n  (" + official + ")"
        roles[name] = line
    return roles


def skim_view(variant_src, bullets_src, bank):
    roles = role_lines(bullets_src)
    out = ["SUMMARY: " + printed_text(arg_after(variant_src, "cvsummary")), ""]
    body = variant_src.split("\\begin{document}", 1)[1]
    tokens = re.finditer(
        rf"\\section\{{([^}}]*)\}}|\\({HEADERS})\b"
        r"|\\begin\{cvbullets\}(.*?)\\end\{cvbullets\}|\\(edu(?:Tidewater|LanternfishMS|LanternfishBS))\b(?!thesis)",
        body, re.S)
    for t in tokens:
        if t.group(4):                           # an education line
            m = re.search(r"\\cvline\{(.*)\}\{(.*)\}", arg_after(bullets_src, f"newcommand{{\\{t.group(4)}}}"))
            if m:
                school = plain(m.group(1)).replace(" --- ", ", ").replace("--", "–")
                out.append(f"{school}, {plain(m.group(2)).replace('$|$', '|').replace('--', '–')}")
        elif t.group(1):
            out.append(f"\n== {t.group(1).upper()} ==")
        elif t.group(2):
            out.append(roles.get(t.group(2), t.group(2)))
        elif t.group(3):
            items = page_items(t.group(3))
            if items:
                bid, changed, text = items[0]
                out.append(f"  • {text if changed else bank[bid][1]}")
                if len(items) > 1:
                    out.append(f"  [{len(items) - 1} more bullet(s) not seen in the skim]")
    # A heading with nothing under it in the skim (Skills, Publications) was
    # passed over, not empty. Say so, or the reviewer reports it as missing.
    text = "\n".join(out).strip()
    return re.sub(r"(== [^=\n]+ ==)(?=\n*(?:\n== |\Z))", r"\1 (headings only; not read in the skim)", text)


def role_title(line):
    """A role line's title: what its heading prints first."""
    return line.splitlines()[0].split(", ")[0]


def founding_allowed(tex, latex_dir):
    """The printed text of each founding bullet (claims.yaml meta.founding_bullets) the page in `tex` prints as the bank

left out of the public code: the working candidate's own material
"""
    d = pathlib.Path(latex_dir)
    founding, bank = founding_bullets(read_claims(d)), load_bank(str(d / "bullets.tex"))
    return tuple(bank[bid][1] for bid, changed, _ in page_items(tex) if bid in founding and bid in bank and not changed)


EDUCATION = "Education"                               # the section every page prints on page 1 (issue 627)


def education_target(tex, bullets_src):
    """layout_checks' page_one target for the Education section on the page in `tex` (issue 627): (its name, its heading
    and the first school its first entry prints in bold, as page 1 reads them), or None for a page with no Education
    section. The section prints in one box (issue 555), so its first entry on page 1 is the whole section there."""
    m = re.search(r"\\section\{Education\}\s*\n(.*?)(?=\\section\{|\\end\{document\}|\Z)", tex, re.S)
    first = m and re.search(r"\\(\w+)", m[1])
    school = first and re.search(r"\\textbf\{([^}]*)\}", arg_after(bullets_src, f"newcommand{{\\{first[1]}}}") or m[1])
    return (EDUCATION, f"{EDUCATION} {plain(school[1])}") if school else None


def layout_targets(tex, bullets_src, bank, letter, *, skills=False):
    """pdf.layout_checks' targets for the page in `tex`, variant `letter` (§2.6): the anchor role's title
    and its bullets as printed, every section and role heading the page prints (with a role's italic
    titles), the section headings and role titles a page may start with (issue 555), on C and D the first
    publication's title, and each bullet pdf.PAGE_ONE names for the variant with
    its printed text (G10 on C and D). With `skills`, as validate.py and so make check ask, each skills row's
    label too, so a row's wrapped line holding a single item fails."""
    roles, out = role_lines(bullets_src), {"headings": [], "starts": []}
    if skills:
        out["skills"] = [plain(label) for label in re.findall(r"\\cvskill\{([^}]*)\}", tex)]
    out["headings"] += re.findall(r"\\section\{([^}]*)\}", tex)
    out["starts"] += out["headings"]
    for header in re.findall(rf"\\({HEADERS})\b", tex.split("\\begin{document}", 1)[-1]):
        if header in roles:
            out["headings"] += [role_title(roles[header]), *(l.strip(" ()") for l in roles[header].splitlines()[1:])]
            out["starts"].append(role_title(roles[header]))
    header = ANCHOR.get(letter)
    block = re.search(rf"\\{header}\s*\n\s*\\begin\{{cvbullets\}}(.*?)\\end\{{cvbullets\}}", tex, re.S) if header else None
    if block and header in roles:
        out["anchor"] = (role_title(roles[header]), [rewrite if changed else bank[bid][1] for bid, changed, rewrite in page_items(block[1])])
    printed = {bid: (rewrite if changed else bank[bid][1]) for bid, changed, rewrite in page_items(tex) if bid in bank}
    one = [(name, printed[bid]) for bid, name in PAGE_ONE.get(letter, {}).items() if bid in printed]
    if one and re.search(r"\\pubsAll\b", tex):         # only beside the list: a page without it has no pairing (issue 558)
        out["page_one"] = one
    if education := education_target(tex, bullets_src):   # left out of the public code: the working candidate's own material
        out["page_one"] = [*out.get("page_one", []), education]
    if not re.search(r"\\pubsAll\b", tex):       # no publications list: page 2 may run shorter (issue 558)
        out["min_last"] = MIN_LAST_PAGE_LINES_NO_LIST
    if letter in LIST_ON_PAGE_TWO and re.search(r"\\pubsAll\b", tex):
        first = re.search(r"\\(pub\w+)", arg_after(bullets_src, "newcommand{\\pubsAll}"))
        if first:
            title = re.search(r"\\cvpub\s*(?:\[[^\]]*\])?\s*\{([^}]*)\}", arg_after(bullets_src, f"newcommand{{\\{first[1]}}}"))
            out["list_start"] = plain(title[1]) if title else ""
    return out


def through_line(rules_text):
    """The body of cv-rules.md's one THE THROUGH-LINE section, to the next '# ' or '## ' heading (§2.6)."""
    found = re.findall(r"^## THE THROUGH-LINE\b[^\n]*\n(.*?)(?=^#{1,2} |\Z)", rules_text, re.M | re.S)
    if not found:
        raise ValueError("cv-rules.md has no THE THROUGH-LINE section")
    if len(found) > 1:
        raise ValueError("cv-rules.md has two THE THROUGH-LINE sections")
    return found[0]


def traits_for(letter, rules_text):
    """The through-line traits of variant `letter` (A to E), one '- trait' line each, read only from
    THE THROUGH-LINE: other tables in cv-rules.md reuse T-numbers for bullets (§2.6)."""
    section = through_line(rules_text)
    names = {}
    for tid, name in re.findall(r"^\|\s*(T\d+)\s*★?\s*\|\s*([^|]+?)\s*\|", section, re.M):
        if tid in names:
            raise ValueError(f"trait {tid} is defined twice in THE THROUGH-LINE")
        names[tid] = name
    targets = {}
    for v, row in re.findall(r"^\|\s*([A-Z])\s*\|\s*((?:T\d+\s*)+)\|", section, re.M):
        if v in targets:
            raise ValueError(f"variant {v}'s row appears twice in THE THROUGH-LINE")
        ids = row.split()
        twice = sorted({t for t in ids if ids.count(t) > 1})
        if twice:
            raise ValueError(f"variant {v} names {', '.join(twice)} twice")
        undefined = [t for t in ids if t not in names]
        if undefined:
            raise ValueError(f"variant {v} names {', '.join(undefined)}, which THE THROUGH-LINE doesn't define")
        targets[v] = ids
    if letter not in targets:
        raise ValueError(f"no trait row for variant {letter} in cv-rules.md")
    ids = targets[letter]
    return "\n".join(f"- {names[t]}" for t in ids)


def printed_selections(variant_src, bank, selections):
    """The page's lines that are selections, not work, one each, or "none"."""
    found = [bank[bid][1] for bid, _, _ in page_items(variant_src) if bid in selections]
    return "\n".join(found) or "none"


def printed_pins(variant_src, bank, pinned):
    """The page's pinned lines (claims.yaml meta.pinned for its variant), one each, or "none" (§2.6)."""
    found = [bank[bid][1] for bid, _, _ in page_items(variant_src) if bid in pinned]
    return "\n".join(found) or "none"


def spare_bullets(variant_src, bank, held, pairs=None, selections=(), roles=None, versions=(), exclusive=()):
    """Every unheld bullet the page doesn't print, rewritten or not, one 'ID: text'
    line each, a selection marked 'ID [selection]: text', without a paired bullet whose
    partner isn't printed: it couldn't go in. A version of one printed bullet X (`versions`)
    is marked 'ID [only as a swap for X]: text'; one that shares groups with two printed
    bullets, or with a line the page prints (the publications line), is left out, since
    no one swap keeps the page to one version. Given `roles`, {bullet ID: (header macro, role
    line)}, they are grouped under an '== role ==' line in print order, and a bullet of a
    role the page doesn't print is left out, since it couldn't go in either, except a Projects
    entry the page lacks: its group follows the page's roles, marked '(a Projects entry not on
    this page)', since an add brings the entry in with it. `exclusive` holds pairs that never print on one page (a
    founding bullet and one it excludes; none since L20 retired, 2026-11-06): where both are offered, each is marked '[not with <the other>]' (§2.6, build 7.3)."""
    on_page = {bid for bid, _, _ in page_items(variant_src)}
    pairs = pairs or {}
    lines = page_lines(variant_src, versions)
    clashes = lambda bid: {x for g in versions if bid in g["bullets"] for x in [*g["bullets"], *g["lines"]]
                           if x != bid and (x in on_page or x in lines)}
    offered = {bid for bid in bank if bid not in on_page and bid not in held}
    rival = lambda bid: sorted(x for pair in exclusive if bid in pair for x in pair if x != bid and x in offered)
    mark = lambda bid: (f"{' [selection]' if bid in selections else ''}"
                        f"{f' [only as a swap for {next(iter(clashes(bid)))}]' if clashes(bid) else ''}"
                        f"{''.join(f' [not with {x}]' for x in rival(bid))}")
    spare = [(bid, f"{bid}{mark(bid)}: {text}") for bid, (_, text) in sorted(bank.items())
             if bid not in on_page and bid not in held and re.fullmatch(BULLET_ID, bid) and (bid not in pairs or pairs[bid] & on_page)
             and len(clashes(bid)) < 2 and not clashes(bid) & lines]
    if roles is None:
        return "\n".join(line for _, line in spare)
    out = []
    present = re.findall(rf"\\({HEADERS})\s*\n\s*\\begin\{{cvbullets\}}", variant_src)
    absent = [h for h in dict.fromkeys(r[0] for r in roles.values()) if h.startswith("proj") and h not in present]
    for header in [*present, *absent]:
        group = [line for bid, line in spare if bid in roles and roles[bid][0] == header]
        if group:
            note = " (a Projects entry not on this page)" if header in absent else ""
            out += [f"== {next(r[1] for r in roles.values() if r[0] == header)}{note} ==", *group]
    return "\n".join(out)


def spare_roles(latex_dir, bullets_src):
    """{bullet ID: (header macro, its role's first line)}, for spare_bullets."""
    lines = role_lines(bullets_src)
    return {bid: (header, lines.get(header, header).splitlines()[0]) for bid, header in bullet_roles(latex_dir).items()}


PAGE_BULLET = re.compile(r"^(B\d+) \[([^\]]*)\] (.*)$")


def page_bullets(tex, bullets_src, bank):
    """Every bullet the page prints, in print order, each {key, id, role, text}: B1, B2, ... its bank ID, its role's
    title and employer, and its text as printed, a rewrite's own (§2.6). The review reads each one, by its key."""
    roles, out = role_lines(bullets_src), []
    body = tex.split("\\begin{document}", 1)[-1]
    for m in re.finditer(rf"\\({HEADERS})\s*\n\s*\\begin\{{cvbullets\}}(.*?)\\end\{{cvbullets\}}", body, re.S):
        role = roles.get(m[1], m[1]).splitlines()[0]
        for bid, changed, rewrite in page_items(m[2]):
            out.append({"key": f"B{len(out) + 1}", "id": bid, "role": role, "text": rewrite if changed else bank[bid][1]})
    return out


def exclusive_pairs(ledger):
    """The pairs of bullets that never print on one page: each founding bullet with each it excludes (meta.founding_bullets,
    meta.founding_excludes, empty since L20 retired on 2026-11-06), so no review offers both (§2.6, build 7.3)."""
    return {frozenset((f, e)) for f in founding_bullets(ledger) for e in founding_excluded(ledger)}


def page_bullets_field(bullets):
    """The page's bullets as the review reads them, one 'B1 [role] text' line each (§2.6)."""
    return "\n".join(f"{b['key']} [{b['role']}] {b['text']}" for b in bullets)


def resolve_bullets(page, bullets_path):
    """The page's bullets each with its bank ID, found by its text, case, spacing and punctuation aside, in the bank
    at `bullets_path`, the page's own bank snapshot; and how many matched no bank text, which keep their page key
    as their ID. A text two bank bullets share matches neither (§1, §2.6)."""
    squash = lambda text: re.sub(r"[^0-9a-z]+", "", text.replace("×", "x").casefold())
    by_text = {}
    for bid, (_, text) in load_bank(str(bullets_path)).items():
        by_text.setdefault(squash(text), []).append(bid)
    resolved, unmatched = [], 0
    for b in page:
        found = by_text.get(squash(b["text"]), [])
        unmatched += len(found) != 1
        resolved.append({**b, "id": found[0] if len(found) == 1 else b["key"]})
    return resolved, unmatched


def page_bullets_at(tex_path, latex_dir):
    """page_bullets() for the page at `tex_path`, with the bank in `latex_dir`: what the review's reply is joined against."""
    d = pathlib.Path(latex_dir)
    return page_bullets(pathlib.Path(tex_path).read_text(encoding="utf-8"), (d / "bullets.tex").read_text(encoding="utf-8"),
                        load_bank(str(d / "bullets.tex")))


def parse_page_bullets(field):
    """The page_bullets field back into {key, id, role, text}, the ID unknown: a calibration case keeps only the field."""
    return [{"key": m[1], "id": "", "role": m[2], "text": m[3]} for m in map(PAGE_BULLET.match, field.splitlines()) if m]


def requirements_field(items):
    """The posting's list as the review reads it, one 'R1 [required] text' line each, keyed by each item's stored ID
    (build 7.5), else its place (§2.6)."""
    return "\n".join(f"{item.get('id') or f'R{i}'} [{item['section']}] {' '.join(review_score.item_text(item).split())}"
                     for i, item in enumerate(items, 1))           # one line an item: a line break in its text is a space (0151)


def spares(variant_src, latex_dir, requirements=()):
    """The prompt's `bank` field for a page's .tex source: its spare bullets, as `fields` gives them. It reads only the
    bank's spares and the page's IDs, so a page printing a bullet the bank has since deleted still has its spares, which
    a Revise of it reads (§2.6; issue #65)."""
    d = pathlib.Path(latex_dir)
    bank, claims = load_bank(str(d / "bullets.tex")), read_claims(d)
    founding, excluded = founding_bullets(claims), founding_excluded(claims)
    printed = {bid for bid, _, _ in page_items(variant_src)}
    kept_back = held_bullets(d) | founding           # L21 is its role's pin, never a fix's (issue 76)
    kept_back |= (excluded if printed & founding else set()) | (founding if printed & excluded else set())   # never one beside the other (§2.6)
    return spare_bullets(variant_src, bank, kept_back, paired_bullets(d), selection_bullets(d),
                         spare_roles(d, (d / "bullets.tex").read_text(encoding="utf-8")), version_groups(d), exclusive_pairs(claims))


def fields(letter, tex_path, pdf_path, jd_text, latex_dir, rules_path=None, *, with_text=True, requirements=(), plan=False):
    """The prompt's fields for the page at `tex_path`, variant `letter`, with the
    bank and rules in `latex_dir`: jd, skim_view, page_bullets, resume_text, bank, selections, pinned, target_traits.
    The letter finds the variant's traits and its pinned bullets, and nothing else (§2.6). `plan`, a requirement-first
    page: its pins are the entry pins only, as `Corpus.pins_of` gives them, since its order and not its variant decides
    the rest, so G10 on an older C or D plan page is a fix the review may offer (Nov 12, issue #26). A founding
    bullet (meta.founding_bullets) is never a spare: it prints as its role's pin, first under Software Engineer (issue 76).
    with_text=False leaves out resume_text, so the compiled PDF isn't needed; with
    it, a missing PDF raises FileNotFoundError."""
    d = pathlib.Path(latex_dir)
    variant_src = pathlib.Path(tex_path).read_text(encoding="utf-8")
    bullets_src = (d / "bullets.tex").read_text(encoding="utf-8")
    bank = load_bank(str(d / "bullets.tex"))
    rules = pathlib.Path(rules_path or d / "cv-rules.md").read_text(encoding="utf-8")
    selections = selection_bullets(d)
    claims = read_claims(d)
    out = {"jd": jd_text.strip(), "skim_view": skim_view(variant_src, bullets_src, bank),
           "page_bullets": page_bullets_field(page_bullets(variant_src, bullets_src, bank)),
           "bank": spares(variant_src, d, requirements),
           "selections": printed_selections(variant_src, bank, selections),
           "pinned": printed_pins(variant_src, bank, (set() if plan else set(pinned_of(claims).get(letter or "", [])))
                                  | set((claims.get("meta") or {}).get("entry_pins") or {})),   # J7 too (rule R6)
           "requirements": requirements_field(requirements),
           "target_traits": traits_for(letter, rules)}
    if with_text:
        pdf = pathlib.Path(pdf_path)
        if not pdf.exists():
            raise FileNotFoundError(f"{pdf} not found: build it first")
        out["resume_text"] = pdf_text(str(pdf), layout=True).strip()   # "--- page 2 ---" marks the break (§2.6)
    return out


# ---------------------------------------------------------------- the v2 review's blocks (§2.6, The review, v2; build 7.3)

KEY_OF = {"summary": "S", "heading": "H", "bullet": "B", "education": "E", "publication": "P", "skills": "K"}


def keyed_items(fields, page):
    """The page as printed, item by item in print order, each with the key the v2 prompts name it by: S1.. a summary
    sentence, H1.. a role line, B1.. a bullet (its page key), E1.. an education line, P1.. a publications line, K1.. a
    skills line; the header and other lines left out. Each {key, kind, text, at, section, role}: `at` the index of its
    printed item (review_checks.items_of), `role` a bullet's role line."""
    from jobagent.verify import review_checks
    items = review_checks.items_of(fields, page)
    roles = {b["key"]: b["role"] for b in page}
    counts, out = {}, []

    def key(kind):
        counts[kind] = counts.get(kind, 0) + 1
        return f"{KEY_OF[kind]}{counts[kind]}"

    for at, item in enumerate(items):
        kind, body = item["kind"], review_checks.flat(item["body"])
        if kind not in KEY_OF or not body:
            continue
        if kind == "summary":
            for sentence in review_checks.SENTENCE.split(body):
                if sentence.strip():
                    out.append({"key": key("summary"), "kind": "summary", "text": sentence.strip(), "at": at, "section": item["section"], "role": "Summary"})
        elif kind == "bullet" and item["key"]:
            out.append({"key": item["key"], "kind": "bullet", "text": body, "at": at, "section": item["section"], "role": roles.get(item["key"], "")})
        elif kind == "bullet":
            out.append({"key": key("bullet").replace("B", "X", 1), "kind": "bullet", "text": body, "at": at, "section": item["section"], "role": ""})
        else:
            out.append({"key": key(kind), "kind": kind, "text": body, "at": at, "section": item["section"], "role": ""})
    return out


def page_block(fields, keyed):
    """The block every v2 page prompt puts above its cache mark, byte-identical across prompts and votes: the posting,
    its requirement list, and the page's items keyed in print order under their sections (§2.6, The review, v2)."""
    lines, section = [], None
    for item in keyed:
        if item["section"] != section:
            section = item["section"]
            lines.append(f"\n== {section.title() if section else 'Summary'} ==")
        label = f" [{item['role']}]" if item["kind"] == "bullet" and item["role"] else f" [{item['kind']}]" if item["kind"] != "bullet" else ""
        lines.append(f"{item['key']}{label} {item['text']}")
    return ("== The posting ==\n" + fields["jd"].strip() + "\n\n== The posting's requirement list ==\n" + fields["requirements"].strip()
            + "\n\n== The page's items, keyed, in print order ==" + "\n".join(lines) + "\n")


def role_block(groups):
    """What a v2 item prompt reads above its mark: each role the asked items print under, with all of that role's printed
    items, 'KEY: text', so an item is judged with its role's other bullets in view and no posting, score or variant;
    `groups` is [(role, entries)] in print order (§2.6, The review, v2)."""
    return "\n".join(f"== {role or 'Summary'} ==\n" + "\n".join(f"{e['key']}: {e['text']}" for e in entries) for role, entries in groups) + "\n"


def traits_keyed(target_traits):
    """The variant's target traits, T1.. in their order, from the field's '- trait' lines (§2.6)."""
    traits = [line.strip()[1:].strip() if line.strip().startswith("-") else line.strip() for line in target_traits.splitlines() if line.strip()]
    return [{"key": f"T{i}", "trait": t} for i, t in enumerate(traits, 1)]


VARIANT_HEADING = re.compile(r"^## VARIANT ([A-E]) [—-] (.+?)\s*$", re.M)


def variant_family(letter, *dirs):
    """The job family a variant targets, from cv-variants.md's "## VARIANT C — Backend / Platform / Infrastructure"
    (build 7.6, §2.6: the clarity reader hires for it): the first of `dirs` holding the file; ValueError with no
    variant or no heading for it, never a default (rule 6)."""
    for d in dirs:
        path = pathlib.Path(d) / "cv-variants.md"
        if path.is_file():
            found = dict(VARIANT_HEADING.findall(path.read_text(encoding="utf-8")))
            if letter in found:
                return found[letter]
            raise ValueError(f"cv-variants.md names no variant {letter!r} (§2.6)")
    raise ValueError("no cv-variants.md beside the bank: the typed review's clarity reader needs the variant's family (§2.6)")


def family_block(family, block):
    """A clarity context with the family the reader hires for on its first line, so the bank's verdicts are cached per
    family (their context's hash differs) and a page's are read the same way (build 7.6)."""
    return f"== Hiring for: {family} ==\n" + block


def bank_block(latex_dir):
    """The fixed context a v2 bullet question judges a bank bullet in, the same for every page: each role the bank
    prints under, its line, and its unheld bullets in bank order, 'ID: text' (§2.6, The review, v2). A verdict cached
    by a bullet's text was given in this context, never a page's."""
    d = pathlib.Path(latex_dir)
    src = (d / "bullets.tex").read_text(encoding="utf-8")
    bank, lines, roles = load_bank(str(d / "bullets.tex")), role_lines(src), bullet_roles(d)
    held = held_bullets(d)
    groups: dict = {}
    for bid, (_, text) in bank.items():
        if bid in held or bid not in roles:
            continue
        groups.setdefault(roles[bid], []).append({"key": bid, "text": text})
    return role_block([(lines.get(header, header).splitlines()[0], entries) for header, entries in groups.items()])
