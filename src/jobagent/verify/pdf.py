"""
A compiled CV read the way the checks need it, and the ATS, layout and
accuracy assertions it must pass before it is sent. Implements
docs/architecture.md §2.6.

left out of the public code: the working candidate's own material
"""

import functools
import math
import os
from typing import NamedTuple
import pathlib
import re

from pypdf import PdfReader

from jobagent.yamlio import load_yaml
from jobagent.verify.ai_tells import banned_words


def page_count(path):
    return len(PdfReader(path).pages)


def text(path, layout=False):
    """All pages, in reading order. layout=True keeps columns and spacing,
    like pdftotext -layout; the default is closer to pdftotext -raw."""
    return "\n".join(page_texts(path, layout))


def links(path):
    """Every URI link annotation, in page order, duplicates kept."""
    found = []
    for page in PdfReader(path).pages:
        for ref in page.get("/Annots") or []:
            action = ref.get_object().get("/A")
            if action is None:
                continue
            uri = action.get_object().get("/URI")
            if uri:
                found.append(str(uri))
    return found


LINE_PTS = 12.0                                      # a \\small line's baseline to the next; a wider gap is a new item (§2.6)
LINE_SLACK = 0.5


class Link(NamedTuple):
    """One link as a reader clicks it: its URL, its page (from 0) and the [x0, y0, x1, y1]
    box of each line it covers (§2.6)."""
    url: str
    page: int
    boxes: tuple


def _wraps(prev, box):
    """Does `box` continue `prev`'s link on the next line: one line lower, starting at or left of
    it, so a wrap from a line that starts at the margin joins too (§2.6)?"""
    return 0 < prev[1] - box[1] <= LINE_PTS + LINE_SLACK and box[0] <= prev[0] + LINE_SLACK


def link_runs(path):
    """Every URI link, in page order, a link that wraps across lines counted once: the
    annotation for each line it covers merged into one Link (§2.6)."""
    found = []
    for n, page in enumerate(PdfReader(path).pages):
        for ref in page.get("/Annots") or []:
            annot = ref.get_object()
            action = annot.get("/A")
            uri = action.get_object().get("/URI") if action is not None else None
            if not uri:
                continue
            box = tuple(float(x) for x in annot["/Rect"])
            last = found[-1] if found else None
            if last and last.url == str(uri) and last.page == n and _wraps(last.boxes[-1], box):
                found[-1] = last._replace(boxes=last.boxes + (box,))
            else:
                found.append(Link(str(uri), n, (box,)))
    return found


def _same_citation(paper, code):
    """Does `code` sit in `paper`'s citation: the next link after it, on its page, on its last
    line or the next one (§2.6)?"""
    end, start = paper.boxes[-1], code.boxes[0]
    same_line = abs(end[1] - start[1]) <= LINE_SLACK and start[0] >= end[2] - LINE_SLACK
    return code.page == paper.page and (same_line or _wraps(end, start))


def code_pairs(placed, paper_url, code_url):
    """(paper links, code links, how many of each stand alone): every link to a paper with
    public code must be followed by its code link in the same citation, and every code link
    must follow its paper's (§2.6)."""
    alone, papers, codes = 0, 0, 0
    for i, link in enumerate(placed):
        nxt = placed[i + 1] if i + 1 < len(placed) else None
        prev = placed[i - 1] if i else None
        if link.url == paper_url:
            papers += 1
            alone += not (nxt and nxt.url == code_url and _same_citation(link, nxt))
        elif link.url == code_url:
            codes += 1
            alone += not (prev and prev.url == paper_url and _same_citation(prev, link))
    return papers, codes, alone


def baselines(path):
    """Each page's printed lines, top to bottom: (y, starts with a bullet glyph)."""
    pages = []
    for page in PdfReader(path).pages:
        found = {}

        def visit(chunk, cm, tm, font, size):
            if chunk.strip():
                y = round(tm[5], 1)
                found[y] = found.get(y, False) or chunk.strip().startswith("\u2022")
        page.extract_text(visitor_text=visit)
        pages.append(sorted(found.items(), reverse=True))
    return pages


def line_count(path):
    """How many lines the PDF prints, every page's."""
    return sum(len(lines) for lines in baselines(path))


def bullet_lines(path):
    """The printed line count of each bullet, in print order."""
    counts = []
    for lines in baselines(path):
        previous = None
        in_bullet = False
        for y, is_bullet in lines:
            if is_bullet:
                counts.append(1)
                in_bullet = True
            elif in_bullet and previous - y <= LINE_PTS + LINE_SLACK:
                counts[-1] += 1
            else:
                in_bullet = False
            previous = y
    return counts


def overflow_lines(path, pages):
    """How many lines the content runs past `pages` pages: every line printed on a later page.
    Sections flow across the break, so what ran over is what the extra page holds (§2.6)."""
    return sum(len(lines) for lines in baselines(path)[pages:])


TEXT_BOTTOM = 28.8                                   # PDF points from the paper's foot to the text area's: resume-common.sty's
                                                     # geometry on letter paper, 1in + \topmargin + \textheight from the top (issue 952)
PAGE_ONE_EMPTY = 3                                   # body lines page 1 may leave empty at its foot (issue 952, Robin, Dec 5)


def foot_lines(path):
    """Each page's empty space at its foot, in body lines: the distance from its last printed line's baseline to the
    text area's bottom, TEXT_BOTTOM, in LINE_PTS lines, whole lines only, so a full page reads 0 (§2.6, issue 952). A page
    that prints nothing reads None."""
    out = []
    for page in PdfReader(path).pages:
        low = []

        def visit(chunk, cm, tm, font, size):
            if chunk.strip():
                low.append(cm[1] * tm[4] + cm[3] * tm[5] + cm[5])   # the baseline on the page, through the text's matrix
        page.extract_text(visitor_text=visit)
        out.append(max(0, math.floor((min(low) - TEXT_BOTTOM) / LINE_PTS)) if low else None)
    return out


def page_one_empty(path):
    """The body lines page 1 leaves empty at its foot (foot_lines), 0 for a PDF with no page."""
    feet = foot_lines(path)
    return (feet[0] or 0) if feet else 0


PAGES = 2                                            # every variant is two pages (§2.6, 2026-11-03)
MIN_LAST_PAGE_LINES = 15                             # page 2 holds at least this many printed lines: no stub page (§2.6)
MIN_LAST_PAGE_LINES_NO_LIST = 9                      # page 2's floor on a page without the publications list (issue 558;
                                                     # left out of the public code: the working candidate's own material
ANCHOR = {"A": "graHeader", "B": "graHeader", "C": "northwindSeniorHeader",
          "D": "northwindSeniorHeader", "E": "graHeader"}   # the role printed whole on page 1, by variant (§2.6)
LIST_ON_PAGE_TWO = ("C", "D")                        # G10 on page 1, the publications list from page 2, where it prints (§2.6, #558)
PAGE_ONE = {"C": {"G10": "the publications line"},
            "D": {"G10": "the publications line"}}   # bullets that print on page 1, by variant, with their names (§2.6)


def squeezed(text):
    """Text reduced to lowercase letters and digits, so extraction's spacing, quotes and the 5x/5× spelling
    don't decide a match."""
    text = re.sub(r"(?<=\d)x\b", "", text.replace("×", ""))
    return re.sub(r"[^a-z0-9]", "", text.lower())


def page_texts(path, layout=False):
    """Each page's text, in reading order; layout=True as text() reads it. Read once per file as it stands, cached as
    marked_text is, so a page's checks extract it once in each mode (the rf-final2 replay)."""
    stat = pathlib.Path(path).stat()
    return list(_page_texts(str(pathlib.Path(path).resolve()), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, layout))


@functools.lru_cache(maxsize=128)
def _page_texts(path, size, mtime, ctime, layout):
    kw = {"extraction_mode": "layout"} if layout else {}
    return tuple(page.extract_text(**kw) or "" for page in PdfReader(path).pages)


def marked_text(path, layout=False):
    """All pages, each after the first opening with a "--- page N ---" line, so a reader sees the break (§2.6).
    Read once per file as it stands: cached by its path, size, modification time and change time, so an edit that
    keeps the modification time (os.utime, touch -r, copy2) is read again."""
    stat = pathlib.Path(path).stat()
    return _marked_text(str(pathlib.Path(path).resolve()), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, layout)


@functools.lru_cache(maxsize=128)
def _marked_text(path, size, mtime, ctime, layout):
    return "".join(t if i == 0 else f"\n\n--- page {i + 1} ---\n\n{t}" for i, t in enumerate(page_texts(path, layout)))


def skill_breaks(page_texts_, labels, headings=()):
    """How the skills rows wrap (§2.6): {"lone": each wrapped line holding a single item (no comma),
    "split": each item broken across two lines, as "<its first line's end> / <the next line's start>"}. A row
    is its "Label:" line and the lines after it, to the next row, heading or blank line."""
    starts = tuple(f"{squeezed(label)}" for label in labels)
    stops = tuple(squeezed(h) for h in headings if h)
    out, inside, previous = {"lone": [], "split": []}, False, ""
    for text in page_texts_:
        for line in text.splitlines():
            flat, shown = squeezed(line), " ".join(line.split())
            if not flat or (stops and flat in stops):
                inside = False
                continue
            if re.match(r"\s*[^:,]+:", line) and flat.startswith(starts):
                inside = True
            elif inside:
                if "," not in line:
                    out["lone"].append(shown)
                if not previous.endswith(","):
                    out["split"].append(f"{previous.split(',')[-1].strip()} / {shown.split(',')[0].strip()}")
            previous = shown
        inside = False                               # a row never runs across the page break unseen
    return out


def lone_skill_lines(page_texts_, labels, headings=()):
    """Each wrapped line of a skills row that holds a single item (§2.6)."""
    return skill_breaks(page_texts_, labels, headings)["lone"]


def split_starts(page_texts_, starts):
    """Each page after the first whose first printed line is no section heading and no role's heading, as
    "page N starts with <that line>": what ran across the break from the page before (§2.6, issue 555)."""
    heads = [h for h in map(squeezed, starts) if h]
    out = []
    for n, text in enumerate(page_texts_[1:], start=2):
        first = next((line for line in text.splitlines() if line.strip()), None)
        if first is not None and not any(squeezed(first).startswith(h) for h in heads):
            out.append(f"page {n} starts with {' '.join(first.split())}")
    return out


WHOLE = "no section or role splits across the page break"   # layout_checks' label (issue 555)


def layout_checks(path, *, anchor=None, headings=(), starts=None, list_start=None, page_one=(), pages=PAGES,
                  min_last=MIN_LAST_PAGE_LINES, skills=None, skills_split=True):
    """The two-page layout's checks, as (status, label, detail) (§2.6). anchor: (its heading's title, its
    bullets' texts), which print whole on page 1. headings: the section and role heading lines, none of
    which may end a page. starts: the section headings and the roles' title lines, one of which starts every page
    after the first, since no section or role splits across the break (issue 555); None checks nothing. list_start:
    the first publication's title, which prints on page 2. page_one: (name, text)
    of each bullet that prints on page 1. Page 2's length is checked only on a page of exactly `pages` pages: one
    page short or over has its own page-count failure. skills: the skills rows' labels, whose wrapped lines must
    each hold more than one item; with skills_split, as make check asks, no item may break across two lines."""
    expected, pages, printed, out = pages, page_texts(path), baselines(path), []

    def check(ok, label, detail=""):
        out.append(("pass" if ok else "FAIL", label, detail))

    if len(printed) == expected > 1:
        last = len(printed[-1])
        check(last >= min_last, f"page {expected} holds at least {min_last} lines", f"{last} lines")
    ends = [lines[-1] for lines in (p.strip().splitlines() for p in pages[:-1]) if lines]
    stranded = [e for e in ends if any(h and squeezed(e).startswith(h) for h in map(squeezed, headings))]
    check(not stranded, "no page ends on a heading", "; ".join(" ".join(e.split()) for e in stranded))
    if starts is not None:
        cut = split_starts(pages, starts)
        check(not cut, WHOLE, "; ".join(cut))
    first = squeezed(pages[0]) if pages else ""
    if anchor:
        title, bullets = anchor
        missing = [b for b in bullets if squeezed(b)[-40:] not in first]
        whole = squeezed(title) in first and not missing
        check(whole, f"{title} prints whole on page 1",
              f"{len(missing)} bullet(s) past page 1" if squeezed(title) in first else "its heading is past page 1")
    for name, text in page_one:
        ok = squeezed(text)[-40:] in first
        check(ok, f"{name} prints on page 1", "" if ok else "it prints past page 1")
    if list_start:
        on = [i + 1 for i, p in enumerate(pages) if squeezed(list_start) in squeezed(p)]
        check(on[:1] == [2], "left out of the public code: the working candidate's own material", f"on page {on[0] if on else 'none'}")
    if skills is not None:
        breaks = skill_breaks(pages, skills, headings)
        check(not breaks["lone"], "no skills line holds a single item", "; ".join(breaks["lone"]))
        if skills_split:                             # make check's; a model-written row can't tie its words (§2.6)
            check(not breaks["split"], "no skills item breaks across two lines", "; ".join(breaks["split"]))
    return out


# left out of the public code: the working candidate's own material
# left out of the public code: the working candidate's own material
# "classifier" while the PDF looked perfect. On TeX Live 2024+ the CM fonts
# carry mappings regardless, so this check rarely fires, but older installs
# and non-poppler extractors still break, and Overleaf lets you pick the TeX
# Live version. Cheap insurance; keep the directive in the preamble.
LIGATURE_ROT = re.compile(
    r"classi er|pro ling|pro led|pro le|identi ed|identi er|signi cant|"
    r"e ciency|e cient|con rm|speci c|o ce|bene t|di erent|veri ed|"
    r" rst|noti cation|con guration",
    re.IGNORECASE,
)

VENUE_TAG = re.compile(r"\((?:ICSE|MSR|ISSTA|TOSEM) 20\d\d")

CHECKS_PATH = pathlib.Path(__file__).resolve().parents[3] / "config" / "resume-checks.yaml"


def load_checks(path=None):
    """The contact, link, paper, omit and correction lists from config/ (rule 6,
    docs/architecture.md §2.6). A missing file raises FileNotFoundError."""
    path = pathlib.Path(path or CHECKS_PATH)
    if not path.is_file():
        raise FileNotFoundError(f"no such file: {path}")
    return load_yaml(path.read_text(encoding="utf-8"))


LINE_END_HYPHEN = re.compile(r"(?<=[a-z])-\n\s*(?=[a-z])", re.I)


def line_end_readings(text):
    """`text` read both ways a word broken at a line's end may be meant: the hyphen kept ("co-\nfounded" is
    co-founded) and dropped ("found-\ning" is founding). A forbidden rule fails when either reading holds it (§2.6)."""
    return [LINE_END_HYPHEN.sub("-", text), LINE_END_HYPHEN.sub("", text)]


def spaced_out(text, sentence):
    """`text` with each occurrence of `sentence` cut out, any run of whitespace matching between its words, and a
    hyphen optional between any two of a word's letters, its own hyphens included, so either line-end reading of
    it is cut (§2.6)."""
    words = sentence.split()
    if not words:
        return text
    word = lambda w: "-?".join(re.escape(c) for c in w if c != "-")
    return re.sub(r"\s+".join(word(w) for w in words), " ", text, flags=re.IGNORECASE)


def checks(*, pages, expected_pages, log_lines, raw, layout, urls, keywords=(), facts=None, allowed=(), public=False):
    """Every check, in order, as (status, label, detail): status is "pass",
    "FAIL" or "skip". log_lines is None when there is no .log beside the PDF.
    facts: load_checks()'s dict, by default config/resume-checks.yaml. urls: the page's
    links as link_runs reads them, each a Link with its page and boxes. allowed: the printed
    text of each founding bullet the page may print (claims.yaml meta.founding_bullets, its
    posting asking for founding experience): a `forbidden` rule marked `allow: founding` is
    searched with those sentences cut out, so it still fails anywhere else on the page (§2.6).
    The Jobigent entry prints on any page since issue 556 (Robin, Nov 23), so no check reads it
    (rule R2's, Nov 12, is gone). public: the public build of E, whose
    contact line has no phone; every other page must print the phone (`phone`, issue 76)."""
    facts = facts if facts is not None else load_checks()
    placed = list(urls)                          # Links, as link_runs reads them: each with its page and boxes
    if not all(isinstance(link, Link) for link in placed):
        raise TypeError("checks reads positioned links: pass link_runs(pdf), not bare URLs")
    urls = [link.url for link in placed]
    papers = {p["url"] for p in facts["papers"]}
    code = {p["url"]: p["code"] for p in facts["papers"] if p.get("code")}   # a paper's public repository (§2.6)
    known_links = {*facts["contact_links"], facts["scholar"], facts["Driftwood"], *papers, *code.values()}
    out = []

    def check(ok, label, detail=""):
        out.append(("pass" if ok else "FAIL", label, detail))

    # 1. page count
    check(pages == expected_pages, f"page count == {expected_pages}", f"got {pages}")

    # 2. compile log clean
    if log_lines is not None:
        errs = [l for l in log_lines if l.startswith("!")]
        check(not errs, "zero LaTeX errors",
              f"{len(errs)}: {errs[0].strip() if errs else ''}")
        tall = [l for l in log_lines if l.startswith("Overfull \\vbox")]
        check(not tall, "nothing taller than a page",
              f"{len(tall)} Overfull \\vbox: a kept-together block cannot fit")
    else:
        out.append(("skip", "zero LaTeX errors", "no .log beside the PDF"))

    flat = re.sub(r"\s+", " ", layout)          # phrases can wrap across lines

    # 3. ligatures survive extraction: the silent killer
    hits = LIGATURE_ROT.findall(raw)
    check(not hits, "ligatures extract intact",
          f"corrupted: {sorted(set(h.strip() for h in hits))[:5]}")

    # 4. contact line reachable by a parser
    check(facts["contact"] in layout, "contact extracts")
    if facts.get("phone"):                       # a public page never prints it, every other page does (issue 76)
        if public:
            check(facts["phone"] not in flat, "no phone on a public page")
        else:
            check(facts["phone"] in flat, "phone extracts")

    # 5. omit list
    readings = line_end_readings(layout)          # every rule, strict or not, reads a word broken at a line's end whole
    for rule in facts["forbidden"]:
        wheres = readings
        if rule.get("allow") == "founding":
            for sentence in allowed:
                wheres = [spaced_out(where, sentence) for where in wheres]
        elif rule.get("allow") is not None:
            raise ValueError(f"forbidden rule {rule['label']!r}: allow must be founding, not {rule['allow']!r}")
        found = next((m for where in wheres if (m := re.search(rule["pattern"], where, re.IGNORECASE | re.MULTILINE))), None)
        check(not found, f"omitted: {rule['label']}")

    # 6. corrections stay corrected
    for rule in facts["corrections"]:
        found = re.search(rule["pattern"], flat, re.IGNORECASE)
        check(not found, f"corrected: {rule['label']}",
              f"found '{found.group(0)}'" if found else "")

    # 7. no machine-prose vocabulary
    vocab = banned_words(flat)
    check(not vocab, "no banned vocabulary", ", ".join(vocab))

    # 8. links: clickable, known, and where the text promises them
    unknown = sorted(set(urls) - known_links)
    check(not unknown, "every link points somewhere known", ", ".join(unknown))
    for u in facts["contact_links"]:
        check(u in urls, f"contact link: {u.split(':', 1)[1].lstrip('/')}")
    if "Scholar" in flat:
        check(facts["scholar"] in urls, "Google Scholar is a link")
    if "Driftwood" in flat:
        check(facts["Driftwood"] in urls, "Driftwood is a link")
    tags = len(VENUE_TAG.findall(flat))
    paper_links = sum(1 for u in urls if u in papers)
    check(paper_links >= tags, "every venue tag links to its paper",
          f"{tags} tags, {paper_links} paper links")
    for p in facts["papers"]:
        if p.get("code"):
            cited, linked, alone = code_pairs(placed, p["url"], p["code"])
            check(not alone, f"every {p['paper'].split(',')[0]} citation links its code",
                  f"{cited} paper links, {linked} code links, {alone} not in one citation with the other")

    # 9. posting keywords present verbatim
    for kw in keywords:
        check(kw.lower() in flat.lower(), f'keyword: "{kw}"')
    return out


def validate(pdf, *, pages=PAGES, keywords=(), layout=None, allowed=(), public=False):
    """checks() on a compiled PDF and the .log beside it, then layout_checks() when `layout`
    gives its targets (layout_checks' keyword arguments); `allowed` and `public` as checks() reads them.
    A missing PDF raises FileNotFoundError."""
    if not os.path.exists(pdf):
        raise FileNotFoundError(f"no such file: {pdf}")
    log = os.path.splitext(pdf)[0] + ".log"
    log_lines = open(log, errors="ignore").read().splitlines() if os.path.exists(log) else None
    out = checks(pages=page_count(pdf), expected_pages=pages, log_lines=log_lines,
                 raw=text(pdf), layout=text(pdf, layout=True), urls=link_runs(pdf), keywords=keywords,
                 allowed=allowed, public=public)
    if layout is not None:
        out += layout_checks(pdf, pages=pages, **layout)
    return out
