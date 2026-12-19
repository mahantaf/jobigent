"""
The deadline read: the last day to apply, found in a posting's own description, kept on the posting, and a posting whose
deadline has passed archived. Implements docs/architecture.md §2.3 (The deadline, issue 1377; Fable's design of Dec 17,
docs/deadline/dec17/DESIGN.md) and §7 (policy.jev_deadline).

Jev answers a choice and writes no text (llm.decide), so Python cuts each date out of the description with its sentence
(`cut`, at most MAX_LINES), Jev says what each date is for (jev_deadline.md: apply_by, not_final, start_or_event or
other), and Python reads the date from the words it cut (`read_date`). A line counts at apply_by AT or above; from UNSURE
to AT it is recorded as unsure and decides nothing. No line that counts is no deadline; every counting line dated, the
latest; any counting line undated, none. No date in the description, or an ATS closing date, makes no call; a failed
call decides nothing and stores nothing, so the posting is read again.

policy.jev_deadline, absent `off` (§7): off reads nothing and archives nothing; report reads and stores and archives
nothing; decide archives a posting whose stored deadline is before today, Pacific, with the reason "deadline passed
(<date>, <its words>)": at the read, and each night in the open check (`archive_passed`, no model call). The read
runs at triage, in the triage lane (`at_triage`; Robin, Dec 19), and by `cli deadlines --read` for the postings stored
before it did. Never an
applied posting or one with a sent application, a null deadline, a deadline earlier than the board's own published date
(the employer posted after it, so the words are old), or a posting brought back by hand after a deadline archive for
that same deadline: any lift of that archive, Restore's or Add's, which sets no kept_at (issue 237).
"""

import calendar
import datetime as dt
import json
import re
import sqlite3
from zoneinfo import ZoneInfo

from jobagent import ats, db, llm

PROMPT = "jev_deadline"
OPTIONS = ("apply_by", "not_final", "start_or_event", "other")
MODES = ("off", "report", "decide")                  # policy.jev_deadline; absent is off (§7)
AT = 0.90                                            # apply_by at or above counts: the gate's clear yes, since it archives
UNSURE = 0.60                                        # apply_by from here to AT is recorded as unsure, deciding nothing
FLOOR = 0.80                                         # AT never goes under this, whatever his marks show (Robin, Dec 18)
MAX_LINES = 12
WORDS_MAX, CONTEXT_MAX, REASON_MAX = 300, 160, 160   # characters: a line's words, its above and below, a reason's words
YEARLESS_DAYS = 183                                  # a date with no year further than this from its anchor: none
AHEAD_DAYS = 366                                     # a date further than this after its anchor: none
PACIFIC = ZoneInfo("America/Los_Angeles")
DESCRIPTION, ATS_SOURCE = "description", "ats"
clock = lambda: dt.datetime.now(PACIFIC)             # noqa: E731  tests replace it

MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})
MONTHS["sept"] = 9
WEEKDAYS = {d.lower(): i for i, d in enumerate(calendar.day_name)}
_MONTH = r"(?P<{n}>" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?"
_DAY = r"(?P<{n}>\d{{1,2}})(?:st|nd|rd|th)?"
# Each date form the cut takes, in the order it is tried; a span one form took is never taken by another.
FORMS = [
    ("iso", re.compile(r"(?<![\d/.-])(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})(?![\d/-])")),
    ("month_day", re.compile(r"(?<!\w)" + _MONTH.format(n="mon") + r"\s+" + _DAY.format(n="d")
                             + r"(?:,?\s+(?P<y>\d{4}))?(?![\w/])", re.I)),
    ("day_month", re.compile(r"(?<![\w/.])" + _DAY.format(n="d") + r"\s+(?:of\s+)?" + _MONTH.format(n="mon")
                             + r"(?:,?\s+(?P<y>\d{4}))?(?!\w)", re.I)),
    ("numeric", re.compile(r"(?<![\w/.,-])(?P<a>\d{1,2})(?P<sep>[/.])(?P<b>\d{1,2})(?:(?P=sep)(?P<y>\d{4}|\d{2}))?"
                           r"(?![\w/-]|\.\d)")),
    ("end_of", re.compile(r"(?<!\w)end\s+of\s+" + _MONTH.format(n="mon") + r"(?:,?\s+(?P<y>\d{4}))?(?!\w)", re.I)),
    ("weekday", re.compile(r"(?<!\w)(?P<wd>" + "|".join(WEEKDAYS) + r")(?!\w)", re.I)),
    ("within", re.compile(r"(?<!\w)within\s+(?P<n>\d{1,3})\s+(?:calendar\s+|business\s+)?days?(?!\w)", re.I)),
]
NEEDS_APPLYING = ("end_of", "weekday", "within")     # cut only when their sentence holds a word about applying
APPLYING = re.compile(r"\b(?:apply|applying|application|applications|deadline|close|closes|closing|submit|submitted|"
                      r"submission|due|accepted|open\s+until|open\s+through)\b", re.I)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[\"'(A-Z0-9])")
_ABBREV = re.compile(r"(?:\b(?:" + "|".join(m for m in MONTHS if len(m) <= 4) + r"|e\.g|i\.e|etc|approx|no|st|jr|sr|"
                     r"inc|co|vs|mr|ms|dr)\.)$", re.I)


# ---------------------------------------------------------------- the policy (§7)


def mode_errors(pol: dict) -> list[str]:
    """policy.jev_deadline's error in the start check's words, [] when absent or one of MODES (issue 1377)."""
    value = pol.get("jev_deadline")
    if value is None or value in MODES:
        return []
    return [f"jev_deadline ({value!r}, not one of {', '.join(MODES)}; absent is off)"]


def mode(pol: dict | None = None) -> str:
    """policy.jev_deadline, absent being off. A value that is not one raises, naming it: never a default for a value
    that is wrong (rule 6)."""
    pol = llm.policy() if pol is None else pol
    if errors := mode_errors(pol):
        raise ValueError(errors[0])
    return pol.get("jev_deadline") or "off"


# ---------------------------------------------------------------- the cut (DESIGN.md, Inputs)


def units(text: str) -> list[str]:
    """The description's lines, each split into its sentences, blank ones dropped: the cut's units, in order."""
    out = []
    for line in (text or "").splitlines():
        line = " ".join(line.split())
        if not line:
            continue
        pieces, start = [], 0
        for m in _SENTENCE_END.finditer(line):
            if _ABBREV.search(line[start:m.start()]):
                continue                             # "Jan. 15", "e.g. 3": no sentence ends there
            pieces.append(line[start:m.start()])
            start = m.end()
        pieces.append(line[start:])
        out += [p.strip() for p in pieces if p.strip()]
    return out


def _clip(text: str, most: int, at: int = 0, length: int = 0) -> str:
    """At most `most` characters of `text`, whole words only, keeping [at, at + length), the date, inside."""
    if len(text) <= most:
        return text
    start = max(0, min(at - (most - length) // 2, len(text) - most))
    end = start + most
    if start > 0 and text[start - 1] != " ":         # a cut word at either end is left out
        start = min(text.find(" ", start) + 1 or at, at)
    if end < len(text) and text[end] != " ":
        space = text.rfind(" ", at + length, end)
        end = space if space != -1 else end
    return text[start:end].strip()


def _found(unit: str) -> list[dict]:
    """Each date form found in one unit, in order, a span taken once."""
    taken, found = [], []
    applying = APPLYING.search(unit) is not None
    for form, pattern in FORMS:
        if form in NEEDS_APPLYING and not applying:
            continue
        for m in pattern.finditer(unit):
            if any(m.start() < e and s < m.end() for s, e in taken):
                continue
            if form == "numeric" and not _numeric_possible(m):
                continue
            taken.append((m.start(), m.end()))
            found.append({"form": form, "start": m.start(), "end": m.end(), "date": m[0], "match": m.groupdict()})
    return sorted(found, key=lambda f: f["start"])


def _numeric_possible(m: re.Match) -> bool:
    """An all-number date some order of whose numbers is a month and a day; "24/7" never."""
    a, b = int(m["a"]), int(m["b"])
    if m[0] == "24/7" or (m["sep"] == "." and not m["y"]):   # "3.11" and "2.5" are numbers: a dotted date has its year
        return False
    return (1 <= a <= 12 and 1 <= b <= 31) or (1 <= b <= 12 and 1 <= a <= 31)


def cut(text: str) -> dict:
    """{lines, left_out}: each place the description gives a date, `{key, date, words, above, below, form, match}`, keyed
    d1 to d12 in the posting's order; past MAX_LINES the lines whose sentence holds a word about applying first, then the
    posting's order, and `left_out` how many were not kept (DESIGN.md, Inputs)."""
    parts = units(text)
    lines = []
    for i, unit in enumerate(parts):
        for f in _found(unit):
            words, offset, above_i = unit, 0, i - 1
            besides = sum(any(c.isalnum() for c in w) for w in (unit[:f["start"]] + " " + unit[f["end"]:]).split())
            if besides < 4 and i > 0:                # a short line takes the line above into its words
                words, offset, above_i = parts[i - 1] + " " + unit, len(parts[i - 1]) + 1, i - 2
            lines.append({"date": f["date"], "words": _clip(words, WORDS_MAX, f["start"] + offset, len(f["date"])),
                          "above": _clip(parts[above_i], CONTEXT_MAX) if above_i >= 0 else "",
                          "below": _clip(parts[i + 1], CONTEXT_MAX) if i + 1 < len(parts) else "",
                          "form": f["form"], "match": f["match"], "applying": APPLYING.search(unit) is not None,
                          "order": len(lines)})
    kept = lines
    if len(lines) > MAX_LINES:
        kept = sorted(sorted(lines, key=lambda x: (not x["applying"], x["order"]))[:MAX_LINES], key=lambda x: x["order"])
    for n, line in enumerate(kept, 1):
        line["key"] = f"d{n}"
        del line["applying"], line["order"]
    return {"lines": kept, "left_out": len(lines) - len(kept)}


def state(title: str, lines: list[dict]) -> dict:
    """The state sent to Jev: {title, lines}, each line {date, words, above, below} under its key."""
    return {"title": title or "", "lines": {x["key"]: {k: x[k] for k in ("date", "words", "above", "below")}
                                            for x in lines}}


# ---------------------------------------------------------------- Python reads the date (DESIGN.md, What Python checks)


def _iso(value: str | None) -> dt.date | None:
    try:
        return dt.date.fromisoformat((value or "")[:10]) if value else None
    except ValueError:
        return None


def _make(y: int, m: int, d: int) -> dt.date | None:
    try:
        return dt.date(y, m, d)
    except ValueError:
        return None


def _next_on_or_after(anchor: dt.date, m: int, d: int) -> dt.date | None:
    """The first m/d on or after the anchor, within YEARLESS_DAYS of it, else None (an old cycle's text)."""
    for y in (anchor.year, anchor.year + 1, anchor.year + 2):
        if (day := _make(y, m, d)) is not None and day >= anchor:
            return day if (day - anchor).days <= YEARLESS_DAYS else None
    return None


def _year(raw: str | None) -> int | None:
    if not raw:
        return None
    y = int(raw)
    return 2000 + y if y < 100 else y


def in_us(location: str | None) -> bool:
    """Is the posting's place read as in the US: a US place named and no place outside it (gate 1's patterns, §2.4)."""
    from jobagent.agents import triage                # on use: triage loads its prompts' models
    text = ats.visible(location or "")
    return any(p.search(text) for p in triage.US_PLACE) and not any(p.search(text) for p in triage.NON_US_PLACE)


def day_first_elsewhere(text: str) -> bool:
    """Does another all-number date in the description plainly put the day first (its first number over 12)?"""
    pattern = dict(FORMS)["numeric"]
    return any(_numeric_possible(m) and int(m["a"]) > 12 and int(m["b"]) <= 12 for m in pattern.finditer(text or ""))


def read_date(line: dict, *, published: str | None, first_seen: str | None, location: str | None,
              text: str) -> tuple[str | None, str | None]:
    """(the ISO date, None) Python reads from one cut line, or (None, why not). The anchor is the board's published
    date, else first_seen; a weekday or "within N days" only from the published date."""
    form, g = line["form"], line["match"]
    pub = _iso(published)
    anchor = pub or _iso(first_seen)
    if form in ("weekday", "within"):
        if pub is None:
            return None, "no published date"
        if form == "within":
            day = pub + dt.timedelta(days=int(g["n"]))
        else:
            day = pub + dt.timedelta(days=(WEEKDAYS[g["wd"].lower()] - pub.weekday()) % 7)
    else:
        if form == "iso":
            y, m, d = int(g["y"]), int(g["m"]), int(g["d"])
        elif form in ("month_day", "day_month", "end_of"):
            y, m = _year(g.get("y")), MONTHS[g["mon"].lower().rstrip(".")]
            d = calendar.monthrange(y or (anchor.year if anchor else 2000), m)[1] if form == "end_of" else int(g["d"])
        else:                                        # numeric: the order from the numbers, the dots, the text or the place
            a, b, y = int(g["a"]), int(g["b"]), _year(g.get("y"))
            if a > 12:
                d, m = a, b
            elif b > 12:
                m, d = a, b
            elif g["sep"] == "." or day_first_elsewhere(text):
                d, m = a, b
            elif in_us(location):
                m, d = a, b
            else:
                return None, "date order open"
        if y is None:
            if anchor is None:
                return None, "no year"
            if form == "end_of":
                d = None
            day = (_next_on_or_after(anchor, m, d) if d is not None
                   else _next_on_or_after(anchor, m, calendar.monthrange(anchor.year, m)[1])
                   or _next_on_or_after(anchor, m, calendar.monthrange(anchor.year + 1, m)[1]))
            if day is None:
                return None, f"no year, and the next one is more than {YEARLESS_DAYS} days after {anchor}"
        else:
            day = _make(y, m, d)
            if day is None:
                return None, "no such day"
    if anchor is not None and (day - anchor).days > AHEAD_DAYS:
        return None, f"more than {AHEAD_DAYS} days after {anchor}"
    return day.isoformat(), None


# ---------------------------------------------------------------- the read


UNREAD = f"""user_id = 1 AND state NOT IN ('rejected', 'expired') AND archived_at IS NULL
              AND TRIM(COALESCE(jd_text, '')) != '' AND deadline_source IS NOT '{ATS_SOURCE}'
              AND json_extract(deadline_read, '$.at') IS NULL"""


def due(conn: sqlite3.Connection, *, limit: int | None = None) -> list:
    """The postings not yet read (§2.3, The deadline): live (neither rejected nor expired, not archived), with a
    description, no ATS deadline, and no read in deadline_read; applied ones included, read and shown."""
    return conn.execute(
        f"""SELECT id, title, jd_text, location, published, first_seen, state, kept_at FROM posting WHERE {UNREAD}
            ORDER BY id{f' LIMIT {int(limit)}' if limit else ''}""").fetchall()


def unread(conn: sqlite3.Connection) -> int:
    """How many postings `due` would read."""
    return conn.execute(f"SELECT COUNT(*) FROM posting WHERE {UNREAD}").fetchone()[0]


def combine(lines: list[dict]) -> str | None:
    """The deadline from the read lines: none counting, null; every counting line dated, the latest; any undated, null."""
    counting = [x for x in lines if x.get("counts")]
    if not counting or any(x.get("resolved") is None for x in counting):
        return None
    return max(x["resolved"] for x in counting)


def judge(lines: list[dict], answers: dict, posting: dict) -> list[dict]:
    """Each cut line with Jev's answer laid on it: its choice and probabilities, whether it counts (apply_by at AT or
    above) or is unsure, and, for a counting or unsure one, the date Python reads or why it reads none."""
    out = []
    for line in lines:
        a = answers.get(line["key"]) or {}
        probs = a.get("probabilities") or {}
        p = probs.get("apply_by", 0.0)
        row = {k: line[k] for k in ("key", "date", "words", "above", "below")}
        row.update({"choice": a.get("choice"), "probabilities": probs, "counts": p >= AT, "unsure": UNSURE <= p < AT})
        if row["counts"] or row["unsure"]:
            row["resolved"], row["why"] = read_date(line, published=posting.get("published"),
                                                    first_seen=posting.get("first_seen"),
                                                    location=posting.get("location"), text=posting.get("jd_text") or "")
        out.append(row)
    return out


def read_posting(conn: sqlite3.Connection, posting_id: int, *, job_id: int | None = None,
                 pol: dict | None = None, archive: bool = True) -> dict:
    """One posting read (§2.3, The deadline) under policy.jev_deadline report or decide: the cut, Jev's call when there is
    a line, the deadline read and stored with the read on the posting, and under decide a passed one archived. No line
    stores a null deadline with no call. A failed call raises and stores nothing. The read as stored, with `archived`
    when this read archived the posting. `archive` false stores the read and archives nothing, whatever the mode."""
    from jobagent import mindset                     # quote_found: the words are checked as a quote is (rule 3)
    pol = llm.policy() if pol is None else pol
    if mode(pol) == "off":
        raise ValueError("policy.jev_deadline is off: nothing is read (§7)")
    posting = dict(db.get(conn, "posting", posting_id))
    if posting.get("deadline_source") == ATS_SOURCE:
        return {"skipped": "ats deadline"}
    text = posting.get("jd_text") or ""
    found = cut(text)
    errors = [f"{x['key']}: its words are not in the description" for x in found["lines"]
              if not mindset.quote_found(x["words"], text)]
    asked = [x for x in found["lines"] if mindset.quote_found(x["words"], text)]
    read = {"at": db.now(conn), "lines": [], "left_out": found["left_out"], **({"errors": errors} if errors else {})}
    if asked:
        decision = llm.decide(PROMPT, conn=conn, job_id=job_id, model=llm.JEV_MODEL, state=state(posting["title"], asked),
                              questions={x["key"]: {"line": x["key"]} for x in asked})
        read["lines"] = judge(asked, decision.answers, posting)
        read.update({"model": decision.model, "prompt_hash": decision.prompt_hash, "llm_call_id": decision.llm_call_id})
    deadline = combine(read["lines"])
    read["deadline"] = deadline
    with db.transaction(conn):
        db.update(conn, "posting", posting_id, {"deadline": deadline, "deadline_source": DESCRIPTION,
                                                "deadline_read": read})
        if archive and mode(pol) == "decide" and (made := archive_one(conn, posting_id)):
            read = {**read, "archived": made}
    return read


TRIAGE_SKIP = "deadline passed"                      # a triage the deadline read archived ends with this `skipped`


def at_triage(conn: sqlite3.Connection, posting: dict, job_id: int, *, overridden: bool = False) -> dict | None:
    """The read at triage (§2.3, The deadline: where it runs; Robin, Dec 19, option b), in the triage lane, after gate
    1's Python rules and before Jev's gate and Claude's call: once for a posting not yet read, under policy.jev_deadline
    report or decide. None when nothing is read (off, read already, an ATS deadline, no description). A failed call
    stores nothing and the triage goes on: {error}. Otherwise the read as stored, with `archived` when decide archived
    the posting, which ends the triage with no Claude call. An overridden posting (skip_gate_1) is read and kept, never
    archived here: he asked for its triage."""
    pol = llm.policy()
    if mode(pol) == "off" or (posting.get("deadline_read") or {}).get("at") or posting.get("deadline_source") == ATS_SOURCE \
            or not (posting.get("jd_text") or "").strip():
        return None
    try:
        return read_posting(conn, posting["id"], job_id=job_id, pol=pol, archive=not overridden)
    except (llm.DecideError, llm.InvalidReply) as e:   # a failed call decides nothing (§2.3)
        return {"error": f"{type(e).__name__}: {e}"}


# ---------------------------------------------------------------- what archives (DESIGN.md, What archives)


def kept_why(posting: dict, *, sent: bool, today: dt.date) -> str | None:
    """Why a posting's deadline archives nothing, or None when it archives it."""
    deadline = _iso(posting.get("deadline"))
    read = posting.get("deadline_read") or {}
    if isinstance(read, str):
        read = json.loads(read or "{}")
    if deadline is None:
        return "no deadline"
    if posting.get("archived_at") is not None or posting.get("state") in ("rejected", "expired"):
        return "not live"
    if posting.get("state") == "applied" or sent:
        return "applied: never archived"
    if (pub := _iso(posting.get("published"))) is not None and deadline < pub:
        return "before the published date"
    if (read.get("archived") or {}).get("deadline") == posting["deadline"]:
        return "brought back by hand"                # only a hand lifts an archive: Restore, or Add, which sets no kept_at
    if deadline >= today:
        return "not passed"
    return None


def reason(posting: dict) -> str:
    """"deadline passed (<date>, <its words>)": the words of its latest counting line, cut to REASON_MAX characters."""
    read = posting.get("deadline_read") or {}
    if isinstance(read, str):
        read = json.loads(read or "{}")
    words = next((x["words"] for x in read.get("lines") or [] if x.get("counts") and x.get("resolved") == posting["deadline"]), "")
    return f"deadline passed ({posting['deadline']}, {_clip(words, REASON_MAX)})"


def archive_one(conn: sqlite3.Connection, posting_id: int) -> dict | None:
    """Inside the caller's transaction: archive one posting whose stored deadline has passed, unless kept_why keeps it;
    the archive recorded on its read. {at, deadline, reason}, or None when nothing was archived."""
    p = dict(db.get(conn, "posting", posting_id))
    if kept_why(p, sent=db.sent_application(conn, posting_id), today=clock().date()) is not None:
        return None
    made = {"at": db.now(conn), "deadline": p["deadline"], "reason": reason(p)}
    db.archive_posting(conn, posting_id)
    read = p.get("deadline_read") or {}
    db.update(conn, "posting", posting_id, {"deadline_read": {**read, "archived": made}})
    return made


def archive_passed(conn: sqlite3.Connection, pol: dict | None = None) -> list[dict]:
    """The night's archive (§2.3, The deadline), with no model call: under policy.jev_deadline decide, every live posting
    whose stored deadline is before today, Pacific, archived as archive_one does; [] under off or report.
    [{posting_id, deadline, reason}]."""
    pol = llm.policy() if pol is None else pol
    if mode(pol) != "decide":
        return []
    today = clock().date().isoformat()
    ids = [r["id"] for r in conn.execute(
        """SELECT id FROM posting WHERE user_id = 1 AND deadline IS NOT NULL AND deadline < ?
             AND archived_at IS NULL AND state NOT IN ('rejected', 'expired', 'applied') ORDER BY id""", (today,))]
    out = []
    with db.transaction(conn):
        for pid in ids:
            if (made := archive_one(conn, pid)) is not None:
                out.append({"posting_id": pid, "deadline": made["deadline"], "reason": made["reason"]})
    return out


# ---------------------------------------------------------------- the report (TEST.md, step 2)


def report(conn: sqlite3.Connection) -> dict:
    """Every stored read, in TEST.md's lists, with no archive and no call: `deadlines`, the postings with a deadline, each
    with whether it would be archived today and why not; `unsure`, the lines at UNSURE to AT and the counting lines
    that took no date, with why; `not_deadlines`, every other line read; `no_lines`, how many reads had none."""
    today = clock().date()
    rows = conn.execute(
        """SELECT p.*, c.name AS company FROM posting p LEFT JOIN company c ON c.id = p.company_id
           WHERE p.user_id = 1 AND json_extract(p.deadline_read, '$.at') IS NOT NULL ORDER BY p.id""").fetchall()
    out = {"deadlines": [], "unsure": [], "not_deadlines": [], "no_lines": 0, "read": len(rows)}
    for r in rows:
        p = db.decode("posting", r)
        read = p["deadline_read"]
        head = {"posting_id": p["id"], "company": p.get("company") or "", "title": p["title"]}
        lines = read.get("lines") or []
        if not lines:
            out["no_lines"] += 1
        if p.get("deadline"):
            why = kept_why({**p, "deadline_read": read}, sent=db.sent_application(conn, p["id"]), today=today)
            best = max((x["probabilities"].get("apply_by", 0) for x in lines if x.get("counts")), default=None)
            out["deadlines"].append({**head, "deadline": p["deadline"], "words": reason(p),
                                     "apply_by": best, "would_archive": why is None, "kept": why,
                                     "archived": (read.get("archived") or {}).get("at")})
        for x in lines:
            item = {**head, "key": x["key"], "date": x["date"], "words": x["words"], "choice": x.get("choice"),
                    "apply_by": (x.get("probabilities") or {}).get("apply_by")}
            if x.get("unsure") or (x.get("counts") and x.get("resolved") is None):
                out["unsure"].append({**item, "resolved": x.get("resolved"), "why": x.get("why")
                                      or ("unsure" if x.get("unsure") else None)})
            elif not x.get("counts"):
                out["not_deadlines"].append(item)
    return out
