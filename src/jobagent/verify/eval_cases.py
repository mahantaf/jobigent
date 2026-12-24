"""
The calibration sets built from the bank and the pages, for tools/build_eval_cases.py. Implements
docs/architecture.md §2.6 and §3: page_read.jsonl, the five base variants and a database's landed

left out of the public code: the working candidate's own material
"""

import json
import pathlib
import sqlite3

from jobagent.agents import tailor
from jobagent.verify import page_read

ROOT = pathlib.Path(__file__).resolve().parents[3]
EVAL = ROOT / "tests" / "fixtures" / "eval"
# What a reader could wrongly keep, and which printed line it would come from.
BY_BULLET = [
    (("left out of the public code: the working candidate's own material",), "left out of the public code: the working candidate's own material"),
    (("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"), "left out of the public code: the working candidate's own material"),
    (("left out of the public code: the working candidate's own material",), "left out of the public code: the working candidate's own material"),
]
AGENTIC = "left out of the public code: the working candidate's own material"


def planted(labels, targets):
    """The planted misreads this page's lines can carry, each pointing to its line (§2.6).

left out of the public code: the working candidate's own material
"""
    out = []
    for bullets, text in BY_BULLET:
        line = next((k for k, v in labels.items() if v.get("bullet") in bullets), None)
        if line:
            out.append({"section": "planted", "text": text, "line": line})
    line = next((k for k in labels if labels[k]["kind"] == "summary" and "job-agent" in targets[k]["projects"]), None)
    if line and "agentic" in labels[line]["text"].lower():
        out.append({"section": "planted", "text": AGENTIC, "line": line})
    return out


def page_case(corpus, name, tex, reply):
    page, labels = page_read.page_view(tex, corpus.bank_src, corpus.bank, [s["text"] for s in reply["summary"]] if reply["summary"] else None)
    targets = tailor.page_targets(corpus, reply, labels)
    return {"page": page, "targets": targets, "planted": planted(labels, targets), "expect": {"name": name, "misreads": 0}}


def exemplar_reply(corpus, letter):
    """A base variant read as a reply: its summary's sentences drawing on every page project, since it has no tags.

left out of the public code: the working candidate's own material
"""
    exemplar = corpus.exemplars[letter]
    text, labels = page_read.page_view(exemplar["src"], corpus.bank_src, corpus.bank)
    every = [p["id"] for p in corpus.page_projects()]
    bullets = [{"id": line["bullet"], "projects": [corpus.backers[line["bullet"]][0]["id"]], "rewrite": None}
               for line in labels.values() if line["kind"] == "bullet"]
    return {"variant": letter, "bullets": bullets, "summary": [{"text": line["text"], "projects": every} for line in labels.values() if line["kind"] == "summary"],
            "skills": [], "phrases": []}


FROZEN_BANK = "53f4166"                               # the bank a page of the dev database printed before the bank pass (2026-11-06)


def frozen_cases():
    """page_read.jsonl's cases marked frozen to the bank they were built from, by name: kept as built (§2.6).

left out of the public code: the working candidate's own material
"""
    path = EVAL / "page_read.jsonl"
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.is_file() else []
    return {c["expect"]["name"]: c for c in cases if c["expect"].get("frozen")}


def page_cases(corpus, db_path):
    """The base variants' cases from today's bank, then one per landed page of the database, a page frozen

left out of the public code: the working candidate's own material
"""
    cases = [page_case(corpus, f"base-{letter}", corpus.exemplars[letter]["src"], exemplar_reply(corpus, letter)) for letter in sorted(corpus.exemplars)]
    frozen = frozen_cases()
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        for row in conn.execute("left out of the public code: the working candidate's own material").fetchall():
            if (name := f"dev-posting-{row['posting_id']}") in frozen:
                cases.append(frozen[name])
                continue
            reply = tailor.page_reply(conn, row["posting_id"], row["resume_path"])
            tex = ROOT / pathlib.Path(row["resume_path"]).with_suffix(".tex")
            if reply is None or not tex.is_file():
                raise ValueError(f"posting {row['posting_id']}: no kept reply or .tex for {row['resume_path']}")
            cases.append(page_case(corpus, f"dev-posting-{row['posting_id']}", tex.read_text(encoding="utf-8"), reply))
    finally:
        conn.close()
    return cases


def bank_cases(corpus):
    """One case per unheld bullet, as it prints, with its role line and the bullet above it where claims.yaml pairs them (§2.6).

left out of the public code: the working candidate's own material
"""
    cases = []
    for bid in tailor.offered_bullets(corpus):
        header = tailor.role_of(corpus, bid)
        above = corpus.bank[sorted(corpus.pairs[bid])[0]][1] if bid in corpus.pairs else "none"
        cases.append({"role_line": corpus.roles.get(header, header), "above": above, "bullet": corpus.bank[bid][1], "expect": {"id": bid}})
    return cases


def write(path, cases):
    path.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases), encoding="utf-8")


def build(db_path) -> list[tuple]:
    """Write the three sets and return (path, cases) for each.

left out of the public code: the working candidate's own material
"""
    corpus = tailor.Corpus()
    built = [(EVAL / "page_read.jsonl", page_cases(corpus, db_path)), (EVAL / "outsider_read_bank.jsonl", bank_cases(corpus)),
             (EVAL / "rewrite_judge.jsonl", rewrite_cases(corpus))]
    for path, cases in built:
        write(path, cases)
    return built


# The before-and-after judge's set (§2.6): (bank ID, project, the rewrite, its cited facts, what it is).
FAITHFUL = [
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),   # IN6 sits in project-3 (R4); L6 deleted, L6b since Nov 12
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    # L13b cites PL30 since issue 1187: PL17 and PL23, superseded by it, are no page facts and back no rewrite
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    # Robin's pair (his rewrite review, Nov 10): "Led and built" is faithful on L6b, whose role line says it, and an overclaim on L15
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
]
OVERCLAIMS = [
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    # left out of the public code: the working candidate's own material
    # (PL16, PL17, role) left the set in issue 705: PL30 supersedes their builder claim, since he built the monitoring
    # hands-on (Robin, Nov 28, 12:07 PM), so it is no longer a clear overclaim.
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
    ("left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", ["left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material"], "left out of the public code: the working candidate's own material"),
]


def rewrite_cases(corpus):
    """One case per rewrite: the judge's field, built as a pass builds it, and what it must find (§2.6).

left out of the public code: the working candidate's own material
"""
    cases = []
    for table, kind in ((FAITHFUL, "faithful"), (OVERCLAIMS, "overclaim")):
        for bid, project, after, facts, what in table:
            bullet = {"id": bid, "projects": [project], "rewrite": after, "facts": facts}
            cases.append({"rewrites": tailor.rewrites_block(corpus, [bullet]), "expect": {"id": bid, "kind": kind, "what": what, "bullet": bullet}})
    return cases
