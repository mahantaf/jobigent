"""The kept forms compared by name (issue 1792): what Jev's read of each field would do beside what the word patterns do.
Implements docs/architecture.md §2.7 (Where each answer comes from: Jev's read, the measurement).

`kept` reads every form read and fill that holds Jev's read, `lists` sorts the fields into the four lists Robin reads
before `policy.jev_fields` may decide, and `write` writes one Markdown file a list. No model call, and no value of his: a
fill's trace holds what was typed beside each read, and `kept` never takes it. A list holds the form, the label, both
outcomes and Jev's line, which names a profile key and never its value."""

import json
import re
import sqlite3
from pathlib import Path

from jobagent import fields

LEGAL = ("work_authorization", "sponsorship", "legal_question")   # the options Jev reads a legal field as
DOES = {"fill": "filled", "attach": "attached", "draft": "drafted", "his": "his"}
HIS_NOTE = re.compile(r"\s*\(Robin[’']s comment:.*", re.S)        # his own note typed into a kept label, not the form's

# Each list: its file, its title and what a line on it is.
LISTS = {
    "newly_filled": ("newly-filled.md", "Newly filled",
                     "The word patterns leave the field to you, and Jev's read would fill it or attach a file."),
    "newly_drafted": ("newly-drafted.md", "Newly drafted",
                      "The word patterns leave the question to you, and Jev's read would draft an answer."),
    "newly_his": ("newly-his.md", "Newly his",
                  "The word patterns fill, attach or draft the field, and Jev's read would leave it to you."),
    "legal": ("legal.md", "Every legal field",
              "Jev or the word patterns read a legal question, whichever way each decides it."),
}


def kept(conn: sqlite3.Connection) -> list[dict]:
    """Every kept field with Jev's read, the newest application first: from its form read (`where` form) and from its
    last fill (`where` fill), each {application_id, company, title, where, name, label, kind, options, group, jev},
    `group` the word patterns' when it was read. A trace row keeps no options, and its answer is left behind."""
    out = []
    for a in conn.execute("""SELECT a.id, a.form, a.answers, c.name AS company, p.title FROM application a
                             LEFT JOIN posting p ON p.id = a.posting_id LEFT JOIN company c ON c.id = p.company_id
                             WHERE a.form IS NOT NULL OR a.answers IS NOT NULL ORDER BY a.id DESC"""):
        form, answers = json.loads(a["form"] or "{}"), json.loads(a["answers"] or "{}")
        of = {"application_id": a["id"], "company": a["company"], "title": a["title"]}
        out += [{**of, "where": "form", "name": f["name"], "label": f.get("label"), "kind": f.get("kind"),
                 "options": f.get("options") or [], "group": f.get("group"), "jev": f["jev"]}
                for f in form.get("fields") or [] if f.get("jev")]
        out += [{**of, "where": "fill", "name": t["name"], "label": t.get("label"), "kind": t.get("type"),
                 "options": [], "group": t["jev"].get("group"), "jev": t["jev"]}
                for t in answers.get("fields") or [] if t.get("jev")]
    return out


def patterns_do(row: dict) -> str:
    """What the word patterns do with a kept field, by its group (fields.GROUP_ACTS): attach for a file, else the
    group's own act."""
    acts = fields.GROUP_ACTS.get(row["group"] or "", ("his",))
    return next((a for a in acts if (a == "attach") == (row["kind"] == "file")), acts[0])


def is_legal(row: dict) -> bool:
    """Whether either reader takes the field for a legal question: Jev's option, or the word patterns' (apply.is_legal)."""
    from jobagent.agents import apply                # apply imports a browser's worth: on use
    return row["jev"].get("option") in LEGAL or apply.is_legal({"label": row["label"] or "", "options": row["options"]})


def line(row: dict) -> str:
    """One field on a list: the form, the label, both outcomes and Jev's line."""
    jev = row["jev"]
    label = " ".join(HIS_NOTE.sub("", row["label"] or "").split()) or "(no label)"
    p = "" if jev.get("p") is None else f" at {jev['p']:.2f}"
    of = ", ".join(str(x) for x in (f"application {row['application_id']}", row["company"], row["title"]) if x)
    return (f"{of} ({row['where']}): \"{label}\". Patterns: {DOES[patterns_do(row)]}. "
            f"Jev: {DOES.get(jev.get('acts'), 'his')} ({jev.get('option')}{p}). {jev.get('why') or ''}").rstrip()


def lists(rows: list[dict]) -> dict[str, list[str]]:
    """The four lists (LISTS) over kept's rows, each a list of lines in the rows' order. A legal field is on `legal` and
    on the list its change puts it on, if any."""
    out = {name: [] for name in LISTS}
    for row in rows:
        now, then = patterns_do(row), row["jev"].get("acts")
        if now == "his" and then in ("fill", "attach"):
            out["newly_filled"].append(line(row))
        elif now == "his" and then == "draft":
            out["newly_drafted"].append(line(row))
        elif now != "his" and then == "his":
            out["newly_his"].append(line(row))
        if is_legal(row):
            out["legal"].append(line(row))
    return out


def write(found: dict[str, list[str]], folder: str | Path) -> list[Path]:
    """One Markdown file a list in `folder`, made if there is none; an empty list's file says None."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, (file, title, said) in LISTS.items():
        body = "\n".join(f"- {x}" for x in found[name]) or "None."
        (folder / file).write_text(f"# {title}: {len(found[name])}\n\n{said}\n\n{body}\n", encoding="utf-8")
        paths.append(folder / file)
    return paths
