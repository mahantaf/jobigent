"""The posting's sections (issue 708, the writer's fourth build): the posting's text cut into blocks by Python, each block
labelled once by Jev, and the labels' blocks joined into the sections the answer writer reads. Implements
docs/architecture.md §2.6 (The form questions: the posting's sections) and §3 (Decisions: `jev_sections.md`, a prompt of
choices).

The prompt, `jev_sections.md`, the block rules (`split`), the state's cut, the 0.60 floor, the sections' cuts and the
regression set, `tests/fixtures/sections_regression.yaml`, are Fable's design (Nov 27, section 3.2), used as given.

This build reads and stores, and nothing reads what it stores yet: `posting.sections` waits for the writer (§2.6), and
`cli sections` runs the read over the stored postings, the estimate first and nothing sent without --yes."""

import re
import sqlite3

from jobagent import ats, db, gate, llm

PROMPT = "jev_sections"
FLOOR = 0.60                                         # a block takes its most probable option at or above it, else `other`
HEADING_MOST = 60                                    # a heading line's characters at most
BLOCK_MOST = 1200                                    # a longer block splits at its blank lines
BLOCKS_MOST = 40                                     # blocks a posting at most: the rest join the last
STATE_TEXT = 600                                     # each block's text in the state; Python keeps the full text
WHOLE = 6000                                         # a posting with no readable sections: its first characters whole
CUTS = {"about_company": 1500, "about_role": 1500, "responsibilities": 2500, "working_there": 1200,
        "requirements": 2500}                        # each label's blocks joined, then cut, in this order
WRITER = ("about_company", "about_role", "responsibilities")   # always given to the writer
FOR_COMPANY = ("working_there",)                     # added for a why-this-company question and a cover letter
KEPT = ("requirements",)                             # the qualifications: for the choices, never shown to the writer
READABLE = ("about_role", "responsibilities")        # a posting with neither has no readable sections
OTHER = "other"

LIST_LINE = re.compile(r"^\s*(?:[-*+•·▪◦‣–]|\d{1,2}[.)])(?:\s|$)")   # a list item, never a heading


def options() -> list[str]:
    """The prompt's options, in its order (llm.decision_parts)."""
    return list(llm.decision_parts(PROMPT)[2])


# ------------------------------------------------------------------------- the blocks (Python, no call)

def is_list(line: str) -> bool:
    """A list line: one that opens with a bullet mark or a number and a stop, as `- `, `• ` or `2. `."""
    return bool(LIST_LINE.match(line))


def _heading_like(line: str) -> bool:
    text = line.strip()
    return bool(text) and len(text) <= HEADING_MOST and not text.endswith(".") and not is_list(line)


def _paragraphs(lines: list[str]) -> list[list[str]]:
    """The lines in paragraphs, split at blank lines, each without its blank lines."""
    out, cur = [], []
    for line in lines:
        if line.strip():
            cur.append(line.rstrip())
        elif cur:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def _with_lists(paras: list[list[str]]) -> list[list[str]]:
    """Paragraphs with each run of list paragraphs joined to the paragraph before it (a list opening the text stays a
    paragraph of its own)."""
    out = []
    for p in paras:
        if out and is_list(p[0]):
            out[-1] = out[-1] + [""] + p
        else:
            out.append(p)
    return out


def _text(paras: list[list[str]]) -> str:
    return "\n\n".join("\n".join(p) for p in paras).strip()


def _sized(heading: str, paras: list[list[str]]) -> list[dict]:
    """One block, or, past BLOCK_MOST characters, its paragraphs packed in order into pieces of BLOCK_MOST at most,
    the first under the heading and each later piece with none; a single longer paragraph stays whole."""
    if len(_text(paras)) <= BLOCK_MOST:
        return [{"heading": heading, "text": _text(paras)}]
    pieces, cur = [], []
    for p in paras:
        if cur and len(_text(cur + [p])) > BLOCK_MOST:
            pieces.append(cur)
            cur = []
        cur.append(p)
    if cur:
        pieces.append(cur)
    return [{"heading": heading if i == 0 else "", "text": _text(piece)} for i, piece in enumerate(pieces)]


def split(text: str | None) -> list[dict]:
    """The posting's text in blocks, in order, each {heading, text} (Fable's section 3.2, no call). A heading is a line
    of at most HEADING_MOST characters, no full stop at its end and no list mark at its start, with other text after it;
    a block is a heading and the text under it, up to the next heading. Text with no heading above it splits at blank
    lines, a run of list lines staying with the paragraph before it. A block over BLOCK_MOST characters splits at its
    blank lines. At most BLOCKS_MOST blocks: the rest join the last, each with its heading line."""
    lines = ats.visible(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    later = [False] * len(lines)                     # whether a non-blank line follows line i
    seen = False
    for i in range(len(lines) - 1, -1, -1):
        later[i] = seen
        seen = seen or bool(lines[i].strip())
    blocks, heading, body = [], None, []

    def close():
        if heading is None:
            for p in _with_lists(_paragraphs(body)):
                blocks.extend(_sized("", [p]))
        else:
            blocks.extend(_sized(heading, _paragraphs(body)))

    for i, line in enumerate(lines):
        if later[i] and _heading_like(line):
            close()
            heading, body = line.strip(), []
        else:
            body.append(line)
    close()
    if len(blocks) > BLOCKS_MOST:
        rest = [whole(b) for b in blocks[BLOCKS_MOST - 1:]]
        blocks = blocks[:BLOCKS_MOST - 1] + [{"heading": blocks[BLOCKS_MOST - 1]["heading"],
                                              "text": "\n\n".join([blocks[BLOCKS_MOST - 1]["text"], *rest[1:]]).strip()}]
    return blocks


def whole(block: dict) -> str:
    """A block as the posting has it: its heading line, then its text."""
    return "\n".join(p for p in (block["heading"], block["text"]) if p)


# ------------------------------------------------------------------------- the call

def cut(text: str, most: int) -> str:
    """`text` to `most` characters by position, its end moved back to the last space when the cut falls inside a word."""
    if len(text) <= most:
        return text
    head = text[:most]
    if not text[most].isspace() and re.search(r"\s", head):
        head = head[:max(i for i, c in enumerate(head) if c.isspace())]
    return head.rstrip()


def state(company: str | None, title: str | None, blocks: list[dict]) -> dict:
    """The posting as Jev reads it, {company, title, blocks}: `blocks` keyed b1, b2, ... in order, each {heading, text},
    cleaned as the gate cleans (gate.clean), the text cut to STATE_TEXT characters."""
    return {"company": gate.clean(company), "title": gate.clean(title),
            "blocks": {f"b{i}": {"heading": gate.clean(b["heading"]), "text": cut(gate.clean(b["text"]), STATE_TEXT)}
                       for i, b in enumerate(blocks, 1)}}


def questions(blocks: list[dict]) -> dict:
    """One question per block, named by its key, the key filling the instructions' {block}."""
    return {f"b{i}": {"block": f"b{i}"} for i in range(1, len(blocks) + 1)}


def label(answer: dict) -> tuple[str, float | None]:
    """A block's label and its probability: the most probable option when at FLOOR or above, else `other` (with the
    top probability beside it); `other` and None for an answer with no probabilities."""
    probs = answer.get("probabilities") or {}
    if not probs:
        return OTHER, None
    top = max(probs, key=lambda k: probs[k])
    return (top if probs[top] >= FLOOR else OTHER), probs[top]


def sections(blocks: list[dict], labels: list[str], text: str | None) -> dict:
    """The posting's sections from its labelled blocks: each label of CUTS, its blocks joined in order by a blank line
    and cut; `readable` false when no block is about_role and none is responsibilities, and then `posting`, the text's
    first WHOLE characters whole, as `whole`."""
    out = {}
    for name, most in CUTS.items():
        out[name] = cut("\n\n".join(whole(b) for b, lab in zip(blocks, labels) if lab == name), most)
    readable = any(lab in READABLE for lab in labels)
    found = {"readable": readable, **out}
    if not readable:
        found["whole"] = (text or "")[:WHOLE]
    return found


class Unread(Exception):
    """A posting read that keeps nothing: no text, a failed call, a refused budget."""


def read(conn: sqlite3.Connection, job_id: int | None, posting: dict, company: str | None) -> dict:
    """Jev's read of one posting's sections: one llm.decide call with one question per block, priced and logged as
    every Jev call is. {blocks: [{heading, label, p, probabilities}], readable, the sections of CUTS, whole when not
    readable, model, prompt_hash, llm_call_id}. Unread for a posting with no text; the call's own errors are raised."""
    blocks = split(posting.get("jd_text"))
    if not blocks:
        raise Unread("the posting has no text")
    got = llm.decide(PROMPT, conn=conn, job_id=job_id, model=llm.JEV_MODEL,
                     state=state(company, posting.get("title"), blocks), questions=questions(blocks))
    labelled = []
    for i, b in enumerate(blocks, 1):
        answer = got.answers[f"b{i}"]
        lab, p = label(answer)
        labelled.append({"heading": b["heading"], "label": lab, "p": p, "probabilities": answer["probabilities"]})
    return {"blocks": labelled, **sections(blocks, [b["label"] for b in labelled], posting.get("jd_text")),
            "model": got.model, "prompt_hash": got.prompt_hash, "llm_call_id": got.llm_call_id}


def store(conn: sqlite3.Connection, posting_id: int, found: dict) -> None:
    """The read kept on `posting.sections`, stamped with the time it was kept."""
    with db.transaction(conn):
        db.update(conn, "posting", posting_id, {"sections": {**found, "at": db.now(conn)}})


def current(stored: dict | None) -> bool:
    """Whether a posting's stored read is of today's prompt: its prompt hash is the file's."""
    return bool(stored) and stored.get("prompt_hash") == llm.prompt_hash(llm.load(PROMPT)[0])


# ------------------------------------------------------------------------- the regression set (Fable's section 3.2)

REGRESSION = db.ROOT / "tests" / "fixtures" / "sections_regression.yaml"
ROW_KEYS = ("heading", "line", "posting", "expected", "at_least", "none_of", "note")
POSTING_KEYS = ("id", "posting_id", "company", "title", "text")


def norm(text: str) -> str:
    """A heading or a line as the regression rows compare it: curly quotes straight, spacing collapsed, case folded."""
    return " ".join(text.replace("\u2019", "'").replace("\u2018", "'").split()).casefold()


def load_regression(path=None) -> dict:
    """The regression file: {postings: [...], rows: [...]}."""
    data = llm.load_yaml((path or REGRESSION).read_text(encoding="utf-8")) or {}
    return {"postings": list(data.get("postings") or []), "rows": list(data.get("rows") or [])}


def regression_problems(data: dict) -> list[str]:
    """Every way the regression file breaks its shape, one line each; [] when sound: each posting an id (unique) and a
    text; each row a posting of the file and only ROW_KEYS, and either a `heading` (a block's heading) or a `line` (a
    line of a block's text, for a line Fable named that is no heading under the rules) the posting's split holds, with
    an `expected` option, or `at_least` or `none_of` options for the whole posting."""
    known, out = set(options()), []
    postings = {}
    for p in data["postings"]:
        if not isinstance(p, dict) or not isinstance(p.get("id"), str) or not isinstance(p.get("text"), str):
            out.append(f"a posting {p!r:.60} has no id or no text")
            continue
        if p["id"] in postings:
            out.append(f"posting {p['id']!r} is listed twice")
        out += [f"posting {p['id']!r}: unknown key {k!r}" for k in p if k not in POSTING_KEYS]
        postings[p["id"]] = p
    if not data["rows"]:
        out.append(f"{REGRESSION.name} holds no rows")
    for r in data["rows"]:
        if not isinstance(r, dict) or r.get("posting") not in postings:
            out.append(f"row {r!r:.60}: no posting of the file")
            continue
        said = f"row {r.get('heading') or r.get('line') or r['posting']!r}"
        out += [f"{said}: unknown key {k!r}" for k in r if k not in ROW_KEYS]
        named = [o for k in ("at_least", "none_of") for o in r.get(k) or []] + ([r["expected"]] if "expected" in r else [])
        out += [f"{said}: {o!r} is no option of {PROMPT}.md" for o in named if o not in known]
        if ("heading" in r) + ("line" in r) + bool(r.get("at_least") or r.get("none_of")) != 1:
            out.append(f"{said}: one of heading, line, or at_least and none_of")
        elif "heading" in r or "line" in r:
            if "expected" not in r:
                out.append(f"{said}: a heading or line row names its expected option")
            elif not row_blocks(r, split(postings[r["posting"]]["text"])):
                out.append(f"{said}: no block of {r['posting']!r} holds it")
    return out


def row_blocks(row: dict, blocks: list[dict]) -> list[int]:
    """The indexes of the blocks a row names: those whose heading is its `heading`, or whose text holds its `line` as a
    line (norm)."""
    if "heading" in row:
        want = norm(row["heading"])
        return [i for i, b in enumerate(blocks) if norm(b["heading"]) == want]
    want = norm(row.get("line") or "")
    return [i for i, b in enumerate(blocks) if want in (norm(line) for line in b["text"].splitlines())]


def check_row(row: dict, blocks: list[dict], labels: list[str]) -> bool:
    """Whether a posting's labels meet a row: every block it names takes the expected option; every option of
    `at_least` is some block's label; no block takes an option of `none_of`."""
    if "heading" in row or "line" in row:
        return all(labels[i] == row["expected"] for i in row_blocks(row, blocks))
    return set(row.get("at_least") or []) <= set(labels) and not set(row.get("none_of") or []) & set(labels)
