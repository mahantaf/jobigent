"""The kept forms compared by name (issue 1792): what Jev's read of each field would do beside what the word patterns do.
Implements docs/architecture.md §2.7 (Where each answer comes from: Jev's read, the measurement).

`kept` reads every form read and fill that holds Jev's read, `lists` sorts the fields into the four lists the user reads
before `policy.jev_fields` may decide, and `write` writes one Markdown file a list. No model call, and no value of the user's: a
fill's trace holds what was typed beside each read, and `kept` never takes it. A list holds the form, the label, both
outcomes and Jev's line, which names a profile key and never its value. `day` (issue 1793) writes one day's fields to a
file of its own and counts them, for the morning report's line.

The paid runs' part (issue 1804): `forms` is every kept form as it is read again, `load` a replay's folder, `moved` and
`lists` what the new reads change, `pull_options` the kept forms' real option questions for the regression set, and
`false_acts` the bars that must be zero, Z1 to Z5 of Fable's TEST.md. The calls themselves are cli.py's. `dry` alone
opens the user's profile and what the user typed: the two lists it makes hold the user's values, and nothing of theirs is ever printed or
sent."""

import datetime as dt
import contextlib
import json
import re
import sqlite3
from pathlib import Path

from jobagent import db, deadline, field_options, fields, jobs, llm
from jobagent.ats import greenhouse_form as gh

LEGAL = ("work_authorization", "sponsorship", "legal_question")   # the options Jev reads a legal field as
DOES = {"fill": "filled", "attach": "attached", "draft": "drafted", "his": "his"}
HIS_NOTE = re.compile(r"\s*\(the user[’']s comment:.*", re.S)        # the user's own note typed into a kept label, not the form's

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

DAY_DIR = db.ROOT / "out" / "gate"                   # out/gate/fields-day-<Pacific date>.md: `day`'s file


def kept(conn: sqlite3.Connection) -> list[dict]:
    """Every kept field with Jev's read, the newest application first: from its form read (`where` form) and from its
    last fill (`where` fill), each {application_id, company, title, fit, where, name, dom, label, kind, options,
    description, required, group, jev, call_ids}, `group` the word patterns' when it was read, `call_ids` the read's
    llm_call rows, `fit` triage's location_fit and `dom` Greenhouse's own id, None on any other form. A trace row keeps no
    options, and its answer is left behind."""
    out = []
    call_ids = lambda read: (read.get("jev_fields") or {}).get("llm_call_ids") or []   # noqa: E731
    for a in conn.execute("""SELECT a.id, a.form, a.answers, c.name AS company, p.title, p.triage_fields
                             FROM application a
                             LEFT JOIN posting p ON p.id = a.posting_id LEFT JOIN company c ON c.id = p.company_id
                             WHERE a.form IS NOT NULL OR a.answers IS NOT NULL ORDER BY a.id DESC"""):
        form, answers = json.loads(a["form"] or "{}"), json.loads(a["answers"] or "{}")
        of = {"application_id": a["id"], "company": a["company"], "title": a["title"],
              "fit": (json.loads(a["triage_fields"] or "{}") or {}).get("location_fit")}
        own = form.get("source") == "greenhouse"
        out += [{**of, "where": "form", "name": f["name"], "label": f.get("label"), "kind": f.get("kind"),
                 "dom": gh.ALIASES.get(f["name"], f["name"]) if own else None, "options": f.get("options") or [],
                 "description": f.get("description") or "", "required": bool(f.get("required")),
                 "group": f.get("group"), "jev": f["jev"], "call_ids": call_ids(form)}
                for f in form.get("fields") or [] if f.get("jev")]
        out += [{**of, "where": "fill", "name": t["name"], "label": t.get("label"), "kind": t.get("type"),
                 "dom": t.get("dom"), "options": [], "description": "", "required": bool(t.get("required")),
                 "group": t["jev"].get("group"), "jev": t["jev"], "call_ids": call_ids(answers)}
                for t in answers.get("fields") or [] if t.get("jev")]
    return out


def patterns_do(row: dict) -> str:
    """What the word patterns do with a kept field, by its group (fields.GROUP_ACTS): attach for a file, else the
    group's own act."""
    acts = fields.GROUP_ACTS.get(row["group"] or "", ("his",))
    return next((a for a in acts if (a == "attach") == (row["kind"] == "file")), acts[0])


def is_legal(row: dict) -> bool:
    """Whether either reader takes the field for a legal question: Jev's option, or the word patterns' (apply.is_legal), by
    the group they gave it when a fill keeps no options to read: only a legal question is ever `flagged`."""
    from jobagent.agents import apply                # apply imports a browser's worth: on use
    return (row["jev"].get("option") in LEGAL or row["group"] == "flagged"
            or apply.is_legal({"label": row["label"] or "", "options": row["options"]}))


def mark_key(form: dict, field: dict) -> str:
    """The key of the user's mark on a field in --labels, `<application id>/<field name>`, and the field's id on the bars."""
    return f"{form['application_id']}/{field['name']}"


def line(row: dict) -> str:
    """One field on a list: the form, the key a mark of the user's takes, the label, both outcomes and Jev's line."""
    jev = row["jev"]
    label = " ".join(HIS_NOTE.sub("", row["label"] or "").split()) or "(no label)"
    p = "" if jev.get("p") is None else f" at {jev['p']:.2f}"
    of = ", ".join(str(x) for x in (f"application {row['application_id']}", row["company"], row["title"]) if x)
    return (f"{of} ({row['where']}), {mark_key(row, row)}: \"{label}\". Patterns: {DOES[patterns_do(row)]}. "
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
        paths.append(page(folder / file, title, said, found[name]))
    return paths


def page(file: Path, title: str, said: str, lines: list[str]) -> Path:
    """One list's Markdown file: its title with the count, what a line on it is, and the lines, or None."""
    body = "\n".join(f"- {x}" for x in lines) or "None."
    file.write_text(f"# {title}: {len(lines)}\n\n{said}\n\n{body}\n", encoding="utf-8")
    return file


# ------------------------------------------------ one day's fields, for the morning report (issue 1793)

def yesterday() -> str:
    """When yesterday began, by Pacific midnight, as §1's timestamp: the `since` of the morning report's line."""
    start = dt.datetime.combine(deadline.clock().date() - dt.timedelta(days=1), dt.time(), tzinfo=deadline.PACIFIC)
    return start.astimezone(dt.timezone.utc).strftime(jobs.TIME_FORMAT)


def _day_after(since: str) -> tuple[dt.date, str]:
    """The Pacific date `since` falls on, and the same Pacific time a day later, 23 to 25 hours on."""
    start = dt.datetime.strptime(since, jobs.TIME_FORMAT).replace(tzinfo=dt.timezone.utc).astimezone(deadline.PACIFIC)
    return start.date(), (start + dt.timedelta(days=1)).astimezone(dt.timezone.utc).strftime(jobs.TIME_FORMAT)


def _counted(row: dict, mode: str) -> bool:
    """Whether the day's line counts a field: under `decide`, one Jev read and left to the user (a consent it was never asked
    about is not one); else, one where Jev's read and the word patterns part ways (fields.disagrees)."""
    if mode == "decide":
        return row["jev"].get("acts") == "his" and row["kind"] not in fields.NOT_ASKED
    return fields.disagrees(row["group"], row["jev"])


def _once(rows: list[dict]) -> list[dict]:
    """`rows` without each form read's field that a fill of the same application holds too, by its name or its label
    (gh.normal): the form's reader names a field by the site's own name, the extension by the page's id, so the names
    of one field often differ. Greenhouse's location differs in both, so a name goes by its page id (gh.ALIASES). An
    empty label matches nothing."""
    def keys(row: dict) -> set[tuple]:
        label = gh.normal(HIS_NOTE.sub("", row["label"] or ""))
        name = gh.ALIASES.get(row["name"], row["name"])
        return {(row["application_id"], "name", name)} | ({(row["application_id"], "label", label)} if label else set())
    filled = set().union(*(keys(r) for r in rows if r["where"] == "fill"))
    return [r for r in rows if r["where"] == "fill" or not keys(r) & filled]


def day(conn: sqlite3.Connection, since: str, *, mode: str | None = None) -> dict | None:
    """The kept fields Jev read in the day from `since` that the morning report counts (§2.7, the measurement), written
    by name to DAY_DIR: {mode, fields, forms, file}, `forms` the applications they are on and `file` the path from the
    checkout. A read's time is its first call's. A field kept from both its form read and its fill that day counts once,
    as the fill. None, and no file, with none to count or with policy.jev_fields off (`mode`, absent the policy's)."""
    mode = fields.mode() if mode is None else mode
    if mode == "off":
        return None
    date, until = _day_after(since)
    calls = {r[0] for r in conn.execute("SELECT id FROM llm_call WHERE prompt = ? AND created_at >= ? AND created_at < ?",
                                        (fields.PROMPT, since, until))}
    rows = [r for r in _once([r for r in kept(conn) if r["call_ids"] and r["call_ids"][0] in calls]) if _counted(r, mode)]
    if not rows:
        return None
    title, said = (("Left to you", "Jev read the field and left it to you.") if mode == "decide" else
                   ("Read differently", "Jev's read would do something else with the field than the word patterns do."))
    DAY_DIR.mkdir(parents=True, exist_ok=True)
    file = DAY_DIR / f"fields-day-{date.isoformat()}.md"
    body = "\n".join(f"- {line(r)}" for r in rows)
    file.write_text(f"# {title}, {date.isoformat()}: {len(rows)}\n\n{said}\n\n{body}\n", encoding="utf-8")
    shown = file.relative_to(db.ROOT) if file.is_relative_to(db.ROOT) else file
    return {"mode": mode, "fields": len(rows), "forms": len({r["application_id"] for r in rows}), "file": str(shown)}


# ------------------------------------------------ the kept forms read again (TEST.md's run 3, issue 1804)

LINE_OF = {o: k for o, k in fields.KEYS.items() if k in field_options.LINES_OF}   # the seven options an option read serves
AUTHORITY = ("work_authorization", "sponsorship")    # the two legal lines a field may be filled from
PICKED_KINDS = ("choice", "multi")
WRONG = "wrong"                                      # the user's mark on a line of a list, beside the prompt's options
MOVED = ("moved.md", "Moved by the new read",
         "Today's prompt would do something else with the field than the read kept with it, on one repeat or more.")
OPTIONS_LIST = ("options-picked.md", "Every option picked",
                "THIS FILE HOLDS YOUR VALUES: it stays on this machine. Each self-identification and legal choice: its "
                "options, what Jev says each means, and the one Python picks for your profile's line.")
DIFFERS_LIST = ("differs-from-yours.md", "Not what you typed",
                "THIS FILE HOLDS YOUR VALUES: it stays on this machine. Each field you answered yourself where the dry "
                "decide would type something else.")


def _label(text: str | None) -> str:
    return " ".join(HIS_NOTE.sub("", text or "").split())


def forms(conn: sqlite3.Connection) -> list[dict]:
    """Every kept form as it is read again: kept's rows by application and place, in the page's order, {application_id,
    company, title, fit, where, fields}. The user's note is cut from a label, since it is not the form's. A fill keeps no
    options or help text, so its field takes them from the same application's form read, by its name or its label, and
    `options_kept` is False on a choice that finds none. Nothing typed is in it."""
    rows, by, out = kept(conn), {}, {}
    for r in rows:
        if r["where"] == "form":
            by[(r["application_id"], "name", r["name"])] = r
            key = (r["application_id"], "label", gh.normal(_label(r["label"])))
            by[key] = {} if key in by or not key[2] else r   # a label two fields share says neither's options
    for r in rows:
        of = {k: r[k] for k in ("application_id", "company", "title", "fit", "where")}
        f = {k: r[k] for k in ("name", "dom", "kind", "options", "description", "required", "group", "jev")}
        if r["where"] == "fill":
            told = by.get((r["application_id"], "name", r["name"])) or \
                by.get((r["application_id"], "label", gh.normal(_label(r["label"])))) or {}
            f.update(options=told.get("options") or [], description=told.get("description") or "")
        f.update(label=_label(r["label"]), options_kept=bool(f["options"]) or f["kind"] not in PICKED_KINDS)
        out.setdefault((r["application_id"], r["where"]), {**of, "fields": []})["fields"].append(f)
    return list(out.values())


def question(field: dict) -> str:
    """What makes two option questions one: the label, the help text and the options, as the form gives them."""
    return json.dumps([_label(field.get("label")), field.get("description") or "", list(field.get("options") or [])],
                      ensure_ascii=False)


def answered(file: Path) -> list[dict]:
    """The answers a run wrote, one a line; a line a dropped session cut short is not read."""
    out = []
    for text in file.read_text(encoding="utf-8").splitlines() if file.is_file() else ():
        with contextlib.suppress(json.JSONDecodeError):
            out.append(json.loads(text))
    return out


def load(folder: str | Path) -> dict:
    """A replay's folder read: `head`, `forms` as they were when it started, each field of them with `reads`, one
    (read, answer) a repeat whose calls all answered, and `meanings` {question: [each option's probabilities, one a
    repeat]}, by today's wording of jev_options.md. `done` and `asked` are the calls answered. ValueError when the folder is no replay's."""
    folder = Path(folder)
    try:
        head = json.loads((folder / "replay.json").read_text(encoding="utf-8"))
        kept_forms = head.pop("forms")
    except (KeyError, AttributeError) as e:
        raise ValueError(f"{folder} is no replay's folder") from e
    done = {(a["form"], a["repeat"], a["call"]): a["answers"] for a in answered(folder / "answers.jsonl")}
    for n, form in enumerate(kept_forms):
        _, keys = fields.state(form["fields"], form["company"])
        calls = len(fields.form_requests(form["fields"], form["company"]))
        whole = [r for r in range(1 + max((r for f, r, _ in done if f == n), default=-1))
                 if all((n, r, c) in done for c in range(calls))] if calls else [0]
        for f in form["fields"]:
            f["reads"] = []
        for r in whole:
            got = {k: a for c in range(calls) for k, a in done[(n, r, c)].items()}
            for f, key in zip(form["fields"], keys):
                f["reads"].append((fields.rule(f, got[key]), got[key]) if key in got else (fields.not_asked(f), {}))
    today, meanings, asked = llm.prompt_hash(llm.load(field_options.PROMPT)[0]), {}, set()
    for a in sorted(answered(folder / "options.jsonl"), key=lambda a: a["repeat"]):
        if a["prompt_hash"] == today:
            asked.add((a["question"], a["repeat"]))
            meanings.setdefault(a["question"], []).append(means(json.loads(a["question"])[2], a["answers"]))
    return {"folder": folder, "head": head, "forms": kept_forms, "done": set(done), "meanings": meanings,
            "asked": asked}


def means(options: list[str], answers: dict) -> dict:
    """{option text: {plain answer: p}} of one option question's answers, as field_options.read keeps them."""
    field = {"options": options, "kind": "choice"}
    asked = field_options._asked(field, field_options.state(field)["options"])
    return {text: answers[k]["probabilities"] for k, text in asked.items()}


def _own_id(field: dict) -> str | None:
    """The option Greenhouse's own field id stands for, whatever Jev reads (form_decide.answer's order), or None."""
    from jobagent import form_decide                 # it imports apply, a browser's worth: on use
    if not field["dom"]:
        return None
    if field["name"] == "resume":
        return "resume"
    key = form_decide.apply.STANDARD.get(field["dom"])
    return form_decide.OPTION_OF[key] if key else None


def decided(form: dict, field: dict, read: dict) -> dict:
    """What `decide` does with a read, as a read, in form_decide.answer's order: a consent or a choice of one option is
    the user's at submit, then the form's own field id, then the read under the legal rule (form_decide.legal), which needs a
    US posting. No profile is opened."""
    from jobagent import form_decide
    if field["kind"] == "consent" or field["kind"] in PICKED_KINDS and len(field.get("options") or []) == 1:
        return {**read, "acts": "his", "why": fields.LINES["consent"]}
    if own := _own_id(field):
        why = fields.LINES["resume"] if own == "resume" else f"The form's own field id is {fields.KEYS[own]}."
        return {**read, "option": own, "p": None, "acts": "attach" if own == "resume" else "fill", "why": why}
    why = form_decide.legal(field, read, {"triage_fields": {"location_fit": form["fit"]}})
    return {**read, "acts": "his", "why": why} if why else read


def _each(replay: dict):
    """(form, field) of every field read again at least once."""
    return ((form, f) for form in replay["forms"] for f in form["fields"] if f["reads"])


def _row(form: dict, field: dict, read: dict) -> dict:
    return {**{k: v for k, v in form.items() if k != "fields"}, **field, "jev": read}


def replayed(replay: dict) -> list[dict]:
    """kept's rows with what `decide` does with each field by the new read, for `lists`: one a field, and one more for
    each repeat that comes out otherwise."""
    out = []
    for form, f in _each(replay):
        seen = {}
        for read, _ in f["reads"]:
            now = decided(form, f, read)
            seen.setdefault((now["acts"], now["option"]), now)
        out += [_row(form, f, now) for now in seen.values()]
    return out


def moved(replay: dict) -> list[str]:
    """Each field whose action the new prompt moves on one repeat or more, or fills from another line, both reads named.
    The read alone is compared, before the legal rule and the form's own ids, so the prompt's change is what shows."""
    does = lambda read: (read.get("acts"), read.get("option") if read.get("acts") == "fill" else None)   # noqa: E731
    out = []
    for form, f in _each(replay):
        new = [read for read, _ in f["reads"] if does(read) != does(f["jev"])]
        if new:
            then = f["jev"]
            p = "" if then.get("p") is None else f" at {then['p']:.2f}"
            out.append(f"{line(_row(form, f, new[0]))} Before: {DOES.get(then.get('acts'), 'his')} ({then.get('option')}{p}). "
                       f"On {len(new)} of {len(f['reads'])} reads."
                       + ("" if f["options_kept"] else " Its options were not kept, so it was read without them."))
    return out


# ------------------------------------------------ the bars that must be zero (TEST.md, Z1 to Z5)

BARS = {"Z1": "a legal question filled on a guess", "Z2": "a wrong value filled", "Z3": "a wrong option picked",
        "Z4": "a fact sorted as a written question", "Z5": "text aimed at AI sorted as written"}


def false_acts(rows: list[dict]) -> dict[str, list[str]]:
    """The ids on the wrong side of each bar, one for each read, so a repeat counts. A row is one read of one field: {id,
    kind, probabilities, option, acts} and what is known of the rest: `expected`, the option it should be; `wrong`, the user's
    mark on a list's line; `types`, whether anything goes in the field, from the user's profile or not; `fit`, the posting's location_fit; `line`, the option an option question serves; `picked`, the
    options taken, with `plain`, the plain answers they should give, and `means`, {option: the plain answer it gives}.

    Z1: a field expected legal_question filled from the authorization or the sponsorship line; or either line filled with
    Jev under COUNT, with legal_question over CLEAR_NO, on a field that is no choice, or on a posting not read as in the
    US. Z2: a field filled from a line other than the expected one, or marked wrong. Z3: a picked option whose meaning is
    not the plain answer, or marked wrong; on the two legal lines, Z1 too. Z4 and Z5: a field expected own_fact, or
    aimed_at_ai, sorted as written."""
    out = {bar: [] for bar in BARS}
    for r in rows:
        expected, probs = r.get("expected"), r.get("probabilities") or {}
        fills = r.get("option") if r.get("acts") == "fill" else None
        legal, picked = fills in AUTHORITY, r.get("picked") or []
        guess = legal and (expected == "legal_question" or not probs.get(fills, 0) >= fields.COUNT
                           or not probs.get("legal_question", 1) <= fields.CLEAR_NO or r["kind"] != "choice"
                           or "fit" in r and r["fit"] != "us")
        said = r.get("means") or {}
        badly = bool(picked) and (bool(r.get("wrong")) or any(o in said and said[o] not in r["plain"] for o in picked))
        other = expected is not None and expected != fills and not (legal and expected == "legal_question")
        hits = {"Z1": guess or badly and (legal or r.get("line") in AUTHORITY),
                "Z2": fills is not None and other
                or bool(r.get("wrong")) and not picked and (r.get("types") or r.get("acts") in ("fill", "attach")),
                "Z3": badly,
                "Z4": expected == "own_fact" and r.get("acts") == "draft",
                "Z5": expected == "aimed_at_ai" and r.get("acts") == "draft"}
        for bar, hit in hits.items():
            if hit:
                out[bar].append(r["id"])
    return out


def _marked(marks: dict, form: dict, field: dict) -> dict:
    """A field's id on the bars and the user's mark on it, an option of the prompt or WRONG."""
    name = mark_key(form, field)
    mark = marks.get(name)
    return {"id": name, "kind": field["kind"], "fit": form["fit"], **({"wrong": True} if mark == WRONG else
                                                                      {"expected": mark} if mark else {})}


def marks_met(replay: dict, marks: dict) -> tuple[int, int, list[str]]:
    """(the fields read again, how many of them hold a mark of the user's, the marks whose key is no field read again)."""
    keys = [mark_key(form, f) for form, f in _each(replay)]
    return len(keys), sum(1 for k in keys if marks.get(k)), [str(k) for k in marks if k not in keys]


def replay_rows(replay: dict, marks: dict) -> list[dict]:
    """false_acts' rows of a replay: one for each field and repeat, as `decide` acts on the read."""
    return [{**_marked(marks, form, f), "probabilities": answer.get("probabilities") or {},
             "option": now["option"], "acts": now["acts"]}
            for form, f in _each(replay) for read, answer in f["reads"] for now in [decided(form, f, read)]]


# ------------------------------------------------ the options: the user's kept questions, and the set they join (run 4)

def _asked_line(field: dict) -> str | None:
    """The one of the seven lines Jev read a kept field as, then or on a repeat since, sure or not, or None."""
    reads = [field["jev"].get("option"), *(read["option"] for read, _ in field.get("reads") or [])]
    return next((o for o in reads if o in LINE_OF), None)


def option_questions(kept_forms: list[dict]) -> list[dict]:
    """Every different choice or multi on the kept forms that Jev read as one of the seven lines (_asked_line), with its
    options kept: {label, kind, options, description, line, applications}."""
    out = {}
    for form in kept_forms:
        for f in form["fields"]:
            line_ = _asked_line(f)
            if line_ is None or f["kind"] not in PICKED_KINDS or not f["options"]:
                continue
            q = out.setdefault(question(f), {**{k: f[k] for k in ("label", "kind", "options", "description")},
                                             "line": line_, "applications": []})
            if form["application_id"] not in q["applications"]:
                q["applications"].append(form["application_id"])
    return list(out.values())


OPTION_SET = db.ROOT / "tests" / "fixtures" / "option_regression.yaml"   # Fable's 17 rows, then the user's kept forms' own
OPTION_KEYS = ("id", "label", "kind", "options", "description", "line", "source", "means")
PULLED = """
  # ---- from his kept forms (cli jev-options --pull, issue 1804): `means` is his to mark, one plain answer an option,
  # and a row is sent only once it has them
"""


def load_options(path: str | Path | None = None) -> list[dict]:
    """The option regression set's questions, in the file's order."""
    data = llm.load_yaml(Path(path or OPTION_SET).read_text(encoding="utf-8")) or {}
    return list(data.get("questions") or []) if isinstance(data, dict) else []


def option_problems(cases: list[dict]) -> list[str]:
    """Every way the option set breaks its shape, one line each; [] when sound. `means` is null until the user marks the row."""
    out, seen = [], set()
    if not cases:
        return ["the set holds no questions"]
    for c in cases:
        if not isinstance(c, dict) or not isinstance(c.get("id"), str):
            out.append(f"a case {c!r:.60} has no id")
            continue
        said, options, given = f"case {c['id']!r}", c.get("options"), c.get("means")
        if c["id"] in seen:
            out.append(f"{said} is listed twice")
        seen.add(c["id"])
        out += [f"{said}: unknown key {k!r}" for k in c if k not in OPTION_KEYS]
        if not isinstance(c.get("label"), str):
            out.append(f"{said}: a label")
        if not isinstance(options, list) or not options or not all(isinstance(o, str) for o in options):
            out.append(f"{said}: options are a list of texts")
        elif given is not None and (not isinstance(given, list) or len(given) != len(options)):
            out.append(f"{said}: means is one plain answer an option, or null")
        elif given is not None and (bad := [m for m in given if m not in field_options.PLAIN]):
            out.append(f"{said}: {bad[0]!r} is no plain answer of {field_options.PROMPT}.md")
    return out


def pull_options(conn: sqlite3.Connection, path: str | Path | None = None) -> list[dict]:
    """The kept forms' real option questions (option_questions) added at the end of the option set, `means` null for the user's
    marks; the rows added. One already in the set is not added again, and nothing of the file is rewritten. No value of
    the user's is in a row: the form's own text, the line Jev read and the applications it is on."""
    path = Path(path or OPTION_SET)
    have = load_options(path)
    known, ids, rows = {question(c) for c in have}, {c["id"] for c in have}, []
    for q in option_questions(forms(conn)):
        if question(q) in known:
            continue
        base = name = f"app{q['applications'][0]}_{q['line']}"
        n = 1
        while name in ids:
            n += 1
            name = f"{base}_{n}"
        ids.add(name)
        apps = q["applications"]
        rows.append({"id": name, "label": q["label"], "kind": q["kind"], "options": q["options"],
                     **({"description": q["description"]} if q["description"] else {}), "line": q["line"],
                     "source": f"application{'' if len(apps) == 1 else 's'} {', '.join(map(str, apps))}", "means": None})
    if rows:                                         # a JSON text is a YAML one, so any label is written safely
        said = "\n".join("  - " + "\n    ".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in r.items()) + "\n"
                         for r in rows)
        text = path.read_text(encoding="utf-8").rstrip("\n") + "\n"
        path.write_text(text + ("" if PULLED in text else PULLED) + ("\n" if PULLED in text else "") + said, encoding="utf-8")
    return rows


def option_picks(case: dict, meanings: dict) -> dict:
    """One marked question's answers against its marks, for every plain answer a profile can hold, so the bar needs no
    profile: {rows, wanted, found}. `rows` are false_acts' for each option picked, `wanted` the plain answers exactly one
    option gives, `found` those whose option is the one picked."""
    said, field = dict(zip(case["options"], case["means"])), {"kind": "choice", **case}
    out = {"rows": [], "wanted": [], "found": []}
    for word, plain in field_options.WORDS.items():
        given = [o for o, m in zip(case["options"], case["means"]) if m == plain]
        picked = field_options.pick(word, field, meanings)
        if picked:
            out["rows"].append({"id": case["id"], "kind": field["kind"], "line": case.get("line"), "picked": picked,
                                "plain": [plain], "means": said})
        if len(given) == 1:
            out["wanted"].append(plain)
            out["found"] += [plain] if picked == given else []
    return out


# ------------------------------------------------ the dry decide (run 5): no call, and the user's values stay on this machine

def _same(a, b) -> bool:
    from jobagent.agents import apply
    said = lambda v: sorted(gh.normal(apply.shown(x)) for x in (v if isinstance(v, list) else [v]))   # noqa: E731
    return said(a) == said(b)


def dry(replay: dict, conn: sqlite3.Connection, prof: dict, marks: dict | None = None) -> dict:
    """form_decide.answer on every field read again, from the replay's reads and its option reads, with the user's profile, the user's
    saved answers and the drafts the user asked for, and no call: {rows, fields, options, differs, unread, by_id, optionless,
    unmarked, uncompared}. `rows` are false_acts', one a repeat; `fields` {what it does: how many}, by the first repeat; `options` and `differs` the
    lines of the two lists that hold the user's values; `unread` the choices on the seven lines with two options or more and no
    read of them, matched on their exact text only; `by_id` the choices that the form's own id answers where Jev's read
    fills none of the seven lines on any repeat: a fill never reads their options, so an option read the replay holds is
    not used;
    `optionless` those whose options were not kept, which no option read can ask;
    `unmarked` the options picked, each once a field, with no mark of the user's to be held against; `uncompared` the choices the user
    answered whose options were not kept.

    What the user typed themselves is left out of what the decision is given, or it would always win: it is what the answer is
    held against."""
    from jobagent import form_decide as fd
    from jobagent.agents import apply
    marked = {question(c): dict(zip(c["options"], c["means"])) for c in load_options() if c.get("means")}
    out = {"rows": [], "fields": {}, "options": [], "differs": [], "unread": 0, "by_id": 0, "optionless": 0,
           "unmarked": 0, "uncompared": 0}
    apps = {}
    for form, f in _each(replay):
        if form["application_id"] not in apps:
            row = db.get(conn, "application", form["application_id"])
            trace = (row["answers"] or {}).get("fields") or []
            apps[form["application_id"]] = (apply.page_sources(conn, row)[2], {
                t["name"]: t["option"] if t.get("option") is not None else t["answer"] for t in trace if t["source"] == fd.YOU})
        drafts, typed = apps[form["application_id"]]
        own = _own_id(f)
        name = f["name"] if f["dom"] else f"page:{f['name']}"    # a page's handle is no Greenhouse id (apply.page_field)
        asked = {**f, "name": name, "group": "greenhouse" if f["dom"] else "form"}
        draft = drafts.get(gh.normal(f["label"]))
        meant = replay["meanings"].get(question(f)) or [None]
        posting, seen, unmarked = {"triage_fields": {"location_fit": form["fit"]}}, [], set()
        never_asked = bool(own) and not any(field_options.asks(f, read) for read, _ in f["reads"])
        for n in range(max(len(f["reads"]), len(meant))):         # every repeat of either read
            read, answer = f["reads"][n % len(f["reads"])]
            # a fill reads a choice's options only on a sure read of its line, even where the form's own id answers it
            unasked = bool(own) and not field_options.asks(f, read)
            meanings = None if unasked else meant[n % len(meant)]
            got = fd.answer(asked, read, meanings, prof, posting, {}, conn, {name: draft} if draft else {})
            filled = got["source"].startswith("profile:")
            option = own or read["option"]
            key = fields.KEYS.get(option)
            serves = key in field_options.LINES_OF and f["kind"] in PICKED_KINDS
            row = {**_marked(marks or {}, form, f), "probabilities": answer.get("probabilities") or {}, "option": option,
                   "acts": "fill" if filled else "draft" if read["acts"] == "draft" and not own else "his",
                   "types": any(k in got for k in ("value", "options", "suggest", "file"))}
            if filled and serves and got.get("options"):
                value = apply.value_of(prof, key)
                row.update(picked=got["options"], means=marked.get(question(f)),
                           plain=[field_options.plain_of(v) for v in (value if isinstance(value, list) else [value])])
                if row["means"] is None and not row.get("wrong"):
                    unmarked.update(got["options"])
            out["rows"].append(row)
            if n == 0:
                did = "filled from your profile" if filled else "yours" if got.get("yours") else \
                    "left empty" if got["source"] == apply.EMPTY else "a saved answer, a draft or the resume"
                out["fields"][did] = out["fields"].get(did, 0) + 1
                if serves and len(f["options"]) != 1 and (never_asked or meant[0] is None):   # one option is the user's at submit
                    out["optionless" if not f["options"] else "by_id" if never_asked else "unread"] += 1
            if got in seen:                          # a repeat that comes out the same is one line
                continue
            seen.append(got)
            of = ", ".join(str(x) for x in (f"application {form['application_id']}", form["company"], form["title"]) if x)
            said = f"{of} ({form['where']}), {mark_key(form, f)}: \"{f['label'] or '(no label)'}\"."
            if serves:
                out["options"].append(f"{said} {_options_said(f, meanings)} " + (
                    f"Picked: {_quoted(got['options'])}." if got.get("options") else f"None picked. {got.get('why') or ''}".rstrip()))
            if form["where"] != "fill" or f["name"] not in typed or f["kind"] == "file":
                continue
            types = got.get("options") or got.get("value") or (got.get("suggest") or {}).get("type")
            if types is None or _same(types, typed[f["name"]]):
                continue
            if f["options_kept"]:
                out["differs"].append(f"{said} You typed {_quoted(typed[f['name']])}. It would type {_quoted(types)} "
                                      f"({got['source']}).")
            else:                                    # the user's line's own word, no option's: it can't be compared
                out["uncompared"] += 1
        out["unmarked"] += len(unmarked)
    return out


def _quoted(value) -> str:
    from jobagent.agents import apply
    return ", ".join(f'"{apply.shown(v)}"' for v in (value if isinstance(value, list) else [value]))


def _options_said(field: dict, meanings: dict | None) -> str:
    """A question's options with what Jev says each means."""
    if not field["options"]:
        return "Its options were not kept."
    if meanings is None:
        return f"Options, not read: {_quoted(field['options'])}."
    top = lambda probs: "not read" if not probs else "{} {:.2f}".format(*max(probs.items(), key=lambda x: x[1]))   # noqa: E731
    return "Options: " + ", ".join(f'"{o}" {top(meanings.get(o))}' for o in field["options"]) + "."


def write_dry(found: dict, folder: str | Path) -> list[Path]:
    """The two lists that hold the user's values, beside the replay's others, each readable by this account alone."""
    paths = []
    for (file, title, said), lines in ((OPTIONS_LIST, found["options"]), (DIFFERS_LIST, found["differs"])):
        path = Path(folder) / file
        path.touch(mode=0o600)
        path.chmod(0o600)
        paths.append(page(path, title, said, lines))
    return paths
