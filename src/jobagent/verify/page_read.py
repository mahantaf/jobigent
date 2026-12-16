"""
The page reader's inputs, and what its replies come to. Implements
docs/architecture.md §2.6 (layer 3, the page read).

A principal engineer, engineering manager or team lead receives the CV for their
team and reads the whole page as printed: never the posting, the facts or the bank.
`page_view` numbers every printed line from the .tex that compiled, so a takeaway can
point to one. The judge then holds each takeaway against the facts of every project on
the page, since a reader combines lines, and `classify` decides what each finding is, in
Python, by the line it points to.

`targets` maps a line's label to {kind, where, new, projects}: what the line is, where it is
on the page, whether it is text the model wrote, and the projects behind it. agents/tailor.py
builds it; this module knows nothing of the ledger. A takeaway, term or question pointing at
anything else, a section's name say, is about the page. Functions raise ValueError on a
reply whose sections aren't the page's, or a finding that names no takeaway, and never exit or
print (§2.6).
"""

import re

from jobagent.verify.ledger import plain
from jobagent.verify.review_inputs import HEADERS, arg_after, page_items, printed_text, role_lines
TOKEN = re.compile(rf"\\section\{{([^}}]*)\}}|\\({HEADERS})\b|\\begin\{{cvbullets\}}(.*?)\\end\{{cvbullets\}}"
                   r"|\\cvskill\{([^}]*)\}\{([^}]*)\}|\\((?:edu|pubs?|service)\w*)\b", re.S)
SENTENCE = re.compile(r"(?<=[.!?])\s+")
MACRO_USE = re.compile(r"\\(\w+)")
PAGE = {"kind": "page", "where": "page", "new": False, "projects": []}   # what a line no label names comes to (§2.6)
SUMMARY = "Summary"                                  # the reply's section for the summary; a role's is its heading's label (§2.6)


def expanded(macro, src, depth=0):
    """A macro of bullets.tex as its printed text, the macros inside it expanded."""
    body = re.sub(r"^\s*%.*$", "", arg_after(src, f"newcommand{{\\{macro}}}"), flags=re.M)   # a commented-out line never prints
    if depth > 3:
        return body
    return MACRO_USE.sub(lambda m: expanded(m[1], src, depth + 1) if f"newcommand{{\\{m[1]}}}" in src else m[0], body)


def printed_macro(body):
    """An education or publication macro as lines of print: its layout commands and links gone, its arguments joined."""
    lines = []
    for block in re.split(r"\\cv(?:line|pub|sub)\b", body):
        code = re.match(r"\s*\[[^\]]*\]", block)          # left out of the public code: the working candidate's own material
        block = block[code.end():] if code else block
        text = printed_text(re.sub(r"https?://\S+?(?=\})", "", block))
        text = re.sub(r"\}\s*\{\}?", " | ", text).replace("$|$", "|").replace(" --- ", ", ").replace("--", "–")
        text = " ".join(re.sub(r"[{}%]|\\\w+", "", text).split()).strip(" |")
        if text and code:
            title, _, rest = text.partition(" | ")
            text = f"{title} (code)" + (f" | {rest}" if rest else "")
        if text:
            lines.append(text)
    return lines


def page_view(tex, bullets_src, bank, summary=None):
    """(the whole page as lines, {label: line}) from the .tex that compiled, in print order and
    without the contact line. Every printed line has a label: `S1` a summary sentence, `H1` a role's
    heading, `B1` a bullet, `K1` a skills row and `E1` an education, publication or service line; a
    section's name is printed and has none. `summary` is the page's sentences when a reply gives them.
    A line is {kind, text}, and for a bullet its `bullet` ID and `rewritten`, for a heading its `header` macro."""
    roles = role_lines(bullets_src)
    sentences = summary or [s for s in SENTENCE.split(printed_text(arg_after(tex, "cvsummary"))) if s]
    labels, out = {}, ["== SUMMARY =="]
    for i, text in enumerate(sentences, 1):
        labels[f"S{i}"] = {"kind": "summary", "text": text, "sentence": i}
        out.append(f"[S{i}] {text}")
    headings = bullets = skills = others = 0
    current = None
    for t in TOKEN.finditer(tex.split("\\begin{document}", 1)[1]):
        if t[1]:
            out.append(f"== {t[1].upper()} ==")
        elif t[2]:
            headings += 1
            current = t[2]
            text = " ".join(roles.get(t[2], t[2]).split())
            labels[f"H{headings}"] = {"kind": "heading", "text": text, "header": t[2]}
            out.append(f"[H{headings}] {text}")
        elif t[3] is not None:
            for bid, changed, rewrite in page_items(t[3]):
                bullets += 1
                text = rewrite if changed else bank[bid][1]
                labels[f"B{bullets}"] = {"kind": "bullet", "text": text, "bullet": bid, "rewritten": changed, "header": current}
                out.append(f"[B{bullets}] {text}")
        elif t[4]:
            skills += 1
            text = f"{plain(t[4])}: {printed_text(t[5])}"
            labels[f"K{skills}"] = {"kind": "skills", "text": text}
            out.append(f"[K{skills}] {text}")
        elif t[6]:
            for text in printed_macro(expanded(t[6], bullets_src)):
                others += 1
                labels[f"E{others}"] = {"kind": "education", "text": text}
                out.append(f"[E{others}] {text}")
    return "\n".join(out), labels


def target_of(line, targets):
    """What a label points to: its line, or the page for a section's name or a label this page hasn't (§2.6)."""
    return targets.get(line, PAGE)


ABOUT_THE_PAGE = ("K", "E")                          # a section named by these labels holds takeaways about the page (§2.6)


def check_sections(reply, targets):
    """Exactly one section for the summary, named Summary or S, and one for each role on the page, a role named
    by its heading's label or its heading as printed, or H when one role is left unnamed; a section named K or
    E is allowed beside them, its takeaways about the page. Anything else raises ValueError (§2.6)."""
    headings = {label: " ".join(t["where"].split()) for label, t in targets.items() if t["kind"] == "heading"}
    named = {text: label for label, text in headings.items()}
    got = [" ".join(s["section"].split()) for s in reply["sections"]]
    keys = [SUMMARY if name.casefold() in (SUMMARY.casefold(), "s") else named.get(name, name)
            for name in got if name.upper() not in ABOUT_THE_PAGE]
    unnamed = [label for label in headings if label not in keys]
    if keys.count("H") == 1 and len(unnamed) == 1:   # a bare H stands for the one role no other section names
        keys[keys.index("H")] = unnamed[0]
    if sorted(keys) != sorted([SUMMARY, *headings]):
        raise ValueError(f"the reply must have one section each for {[SUMMARY, *headings]}, and has {got}")


def takeaway_rows(reply, targets, planted=()):
    """Every takeaway as a row {id, section, text, line, where}, with any `planted` {section, text, line}
    after the reader's: the judge's input and classify's. Sections that aren't the page's raise ValueError (§2.6)."""
    check_sections(reply, targets)
    rows = []
    for section in reply["sections"]:
        rows += [{"section": section["section"], "text": t["text"], "line": t["line"]} for t in section["takeaways"]]
    rows += [dict(p) for p in planted]
    for i, row in enumerate(rows, 1):
        row.update(id=f"T{i}", where=target_of(row["line"], targets)["where"])
    return rows


def takeaways_field(rows):
    """The judge's `{takeaways}`: one 'T1 text' line each, never the page's line itself (§2.6)."""
    return "\n".join(f"{r['id']} {r['text']}" for r in rows)


def classify(rows, reader, judge, targets):
    """What the reading came to (§2.6). A takeaway the facts don't support is a misread, and so is a
    term the reader says stopped it from saying what was done. By the line it points to: a misread of new
    text, a summary sentence or a rewrite, `fails`; a misread of approved text, a bank bullet, a heading,
    a skills row, an education line or the page, is a note and never fails. Any other term is a note. A
    term or question on no line of the page is about the page. A judge's finding that names no takeaway
    raises ValueError."""
    by_id = {r["id"]: r for r in rows}
    misreads = []
    for found in judge["misreads"]:
        if found["takeaway"] not in by_id:
            raise ValueError(f"the judge names {found['takeaway']!r}, not a takeaway")
        row = by_id[found["takeaway"]]
        misreads.append({"where": row["where"], "line": row["line"], "text": row["text"], "because": found["claim"],
                         "nearest_fact": found.get("nearest_fact"), "source": "takeaway", "fails": target_of(row["line"], targets)["new"]})
    notes = []
    for term in reader["terms"]:
        target = target_of(term["line"], targets)
        if term["stopped"]:
            misreads.append({"where": target["where"], "line": term["line"], "text": term["term"], "because": "the reader couldn't say what was done",
                             "nearest_fact": None, "source": "term", "fails": target["new"]})
        else:
            notes.append({"where": target["where"], "term": term["term"]})
    questions = [{"where": target_of(q["line"], targets)["where"], "question": q["question"]} for q in reader["questions"]]
    return {"takeaways": [{k: r[k] for k in ("id", "section", "text", "line", "where")} for r in rows], "misreads": misreads,
            "notes": notes, "questions": questions, "fails": sum(m["fails"] for m in misreads)}
