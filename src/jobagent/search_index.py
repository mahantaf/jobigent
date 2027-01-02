"""
The console's search over everything. Implements docs/architecture.md §1 (The search index) and §5 (GET /api/search;
issues 1916 and 1911): what the database holds, by its index, and what it doesn't, from memory (the shelf, below).

Two FTS5 tables, neither holding a copy of a text: `search_name`, a company's name and a posting's title in trigrams, so
part of a word is found and a misspelled one can be; and `search_text`, every text by its words' stems, so "scaling"
finds "scaled". A row's id says what it stands for: its kind (KINDS) times 2^40 and the record's own id. `FIELDS` is the
one place that says which texts a kind is found by: the triggers that keep the index, the first fill and a row's snippet
all read them there.

`migration` is migration 67's statements. A database that has run it keeps the triggers it made, so a change to FIELDS,
NAMES or `triggers` needs a migration that runs `made_again`, and owes the fill again where a record already indexed
would be found by other texts.

What no table holds is found from memory (issue 1911): `Shelf` keeps the text of each resume page and of the user's files in
`config/` in the API's own process, never in the database, and each search lays its notifications and its failed and
waiting jobs on one of its own. `state_of` reads the words of a query that name a state, "turned down", "sent last week".
"""

import datetime as dt
import json
import os
import re
import sqlite3
import threading
import unicodedata
from contextlib import closing
from pathlib import Path
from typing import Callable, NamedTuple
from urllib.parse import quote

SHIFT = 40                                           # a row's id: its kind above these bits, its record's id below
MASK = (1 << SHIFT) - 1
# kind -> (its number in a row's id, its table). The postings, 30 times all the rest together, are the first run of ids,
# so one pass over the ids past them answers for every other kind
KINDS = {"posting": (1, "posting"), "company": (2, "company"), "application": (3, "application"),
         "answer": (4, "answer_bank"), "application_note": (5, "application_note"), "posting_note": (6, "posting_note"),
         "wrong_note": (7, "wrong_note"), "company_page": (8, "company_page")}


def _json(column: str) -> str:
    """A column's JSON, or NULL, which holds nothing, where SQLite can't read it as JSON: a reader of such a value raises,
    and in a trigger that refuses the write itself (issue 1969)."""
    return f"CASE WHEN json_error_position({column}) = 0 THEN {column} END"


# kind -> its texts as (field, text) rows of the record whose id is {id}
FIELDS = {
    "company": f"""SELECT 'company' AS field, name AS text FROM company WHERE id = {{id}}
        UNION ALL SELECT 'domain', domain FROM company WHERE id = {{id}}
        UNION ALL SELECT 'about', t.atom FROM company x, json_tree({_json('x.about')}) t WHERE x.id = {{id}} AND t.type = 'text'""",
    "posting": f"""SELECT 'company' AS field, c.name AS text FROM posting x JOIN company c ON c.id = x.company_id WHERE x.id = {{id}}
        UNION ALL SELECT 'title', title FROM posting WHERE id = {{id}}
        UNION ALL SELECT 'location', location FROM posting WHERE id = {{id}}
        UNION ALL SELECT 'description', jd_text FROM posting WHERE id = {{id}}
        UNION ALL SELECT 'reason', triage_rationale FROM posting WHERE id = {{id}}
        UNION ALL SELECT 'requirement', r.value ->> '$.text' FROM posting x, json_each({_json('x.requirement_list')}) r
            WHERE x.id = {{id}} AND r.type = 'object'""",
    # A draft the user edited stands as the user's edit, never as it was drafted (`answers.edits`, §1), and an answer the user wrote to a
    # question with no draft stands by itself, its label the form's
    "application": f"""SELECT 'company' AS field, c.name AS text FROM application a JOIN posting x ON x.id = a.posting_id
            JOIN company c ON c.id = x.company_id WHERE a.id = {{id}}
        UNION ALL SELECT 'title', x.title FROM application a JOIN posting x ON x.id = a.posting_id WHERE a.id = {{id}}
        UNION ALL SELECT CASE WHEN d.value ->> '$.group' = 'cover_letter' THEN 'cover_letter' ELSE 'draft' END,
            IFNULL(d.value ->> '$.label' || char(10), '') || IFNULL(IFNULL((SELECT e.value ->> '$.text'
                FROM json_each({_json('a.answers')}, '$.edits') e WHERE e.key = d.key AND e.type = 'object'), d.value ->> '$.text'), '')
            FROM application a, json_each({_json('a.form_drafts')}, '$.fields') d WHERE a.id = {{id}} AND d.type = 'object'
        UNION ALL SELECT CASE WHEN f.value ->> '$.group' = 'cover_letter' THEN 'cover_letter' ELSE 'draft' END,
            IFNULL(f.value ->> '$.label' || char(10), '') || IFNULL(e.value ->> '$.text', '')
            FROM application a JOIN json_each({_json('a.answers')}, '$.edits') e
            LEFT JOIN json_each({_json('a.form')}, '$.fields') f ON f.type = 'object' AND f.value ->> '$.name' = e.key
            WHERE a.id = {{id}} AND e.type = 'object' AND NOT EXISTS (SELECT 1 FROM json_each({_json('a.form_drafts')}, '$.fields') d
                WHERE d.key = e.key AND d.type = 'object')
        UNION ALL SELECT 'sent', IFNULL(f.value ->> '$.label' || char(10), '') || IFNULL(f.value ->> '$.answer', '')
            FROM application a, json_each({_json('a.answers')}, '$.fields') f WHERE a.id = {{id}} AND f.type = 'object'""",
    "answer": """SELECT 'question' AS field, question_normalized AS text FROM answer_bank WHERE id = {id}
        UNION ALL SELECT 'answer', answer_text FROM answer_bank WHERE id = {id}
        UNION ALL SELECT 'wording', wording FROM answer_wording WHERE answer_id = {id}""",
    "application_note": "SELECT 'note' AS field, text FROM application_note WHERE id = {id} AND deleted_at IS NULL",
    "posting_note": "SELECT 'note' AS field, text FROM posting_note WHERE id = {id} AND deleted_at IS NULL",
    "wrong_note": "SELECT 'note' AS field, note AS text FROM wrong_note WHERE id = {id} AND cleared_at IS NULL",
    "company_page": "SELECT 'page' AS field, text FROM company_page WHERE id = {id}",
}

# What `search_name` holds of a kind, the company's name and the title of the record whose id is {id}
NAMES = {
    "company": ("(SELECT name FROM company WHERE id = {id})", "NULL"),
    "posting": ("(SELECT c.name FROM posting x JOIN company c ON c.id = x.company_id WHERE x.id = {id})",
                "(SELECT title FROM posting WHERE id = {id})"),
    "application": ("""(SELECT c.name FROM application a JOIN posting x ON x.id = a.posting_id
        JOIN company c ON c.id = x.company_id WHERE a.id = {id})""",
                    "(SELECT x.title FROM application a JOIN posting x ON x.id = a.posting_id WHERE a.id = {id})"),
}
# kind -> the columns of its own table its texts are read from
COLUMNS = {
    "company": ("name", "domain", "about"),
    "posting": ("company_id", "title", "location", "jd_text", "triage_rationale", "requirement_list"),
    "application": ("posting_id", "form", "form_drafts", "answers"),
    "answer": ("question_normalized", "answer_text"),
    "application_note": ("text", "deleted_at"),
    "posting_note": ("text", "deleted_at"),
    "wrong_note": ("note", "cleared_at"),
    "company_page": ("text",),
}


# ------------------------------------------------------------- the tables and what keeps them (migration 67)

TABLES = (
    """CREATE VIRTUAL TABLE IF NOT EXISTS search_name USING fts5(company, title, content='', contentless_delete=1,
       tokenize='trigram')""",
    """CREATE VIRTUAL TABLE IF NOT EXISTS search_text USING fts5(text, content='', contentless_delete=1, prefix='3',
       tokenize='porter unicode61 remove_diacritics 2')""",
)


def drop(kind: str, among: str) -> list[str]:
    """The statements that take the records `among`, a SELECT of their `id`s, out of the index."""
    ids = f"(SELECT {KINDS[kind][0] << SHIFT} + id FROM ({among}))"
    return [f"DELETE FROM {table} WHERE rowid IN {ids}" for table in ("search_name", "search_text")[kind not in NAMES:]]


def add(kind: str, among: str) -> list[str]:
    """The statements that index the records `among`, none of them in it yet, as they stand; one with no text is left out.
    LIMIT -1 keeps SQLite from working each text out a second time for the WHERE."""
    first, out = KINDS[kind][0] << SHIFT, []
    if kind in NAMES:
        company, title = (column.format(id="rec.id") for column in NAMES[kind])
        out.append(f"INSERT INTO search_name (rowid, company, title) SELECT {first} + rec.id, {company}, {title} FROM ({among}) rec")
    texts = f"(SELECT group_concat(text, char(10)) FROM ({FIELDS[kind].format(id='rec.id')}))"
    out.append(f"INSERT INTO search_text (rowid, text) SELECT id, text FROM (SELECT {first} + rec.id AS id, {texts} AS text"
               f" FROM ({among}) rec LIMIT -1) WHERE text != ''")
    return out


def again(kind: str, among: str) -> list[str]:
    return drop(kind, among) + add(kind, among)


def triggers() -> list[str]:
    """What keeps the index in the transaction of every write, whoever makes it: each covered table's insert, its delete
    and a change of a column its texts are read from; a company's name, which its postings and their applications are
    found by too, and a posting's company and title, which its applications are; and an answer's other wordings."""
    out = []

    def on(table: str, name: str, event: str, body: list[str], columns=()) -> None:
        of = f" OF {', '.join(columns)}" if columns else ""
        when = f" WHEN {' OR '.join(f'OLD.{c} IS NOT NEW.{c}' for c in columns)}" if columns else ""
        out.append(f"CREATE TRIGGER IF NOT EXISTS search_{table}_{name} AFTER {event}{of} ON {table}{when}"
                   f" BEGIN {'; '.join(body)}; END")
    new, old = "SELECT NEW.id AS id", "SELECT OLD.id AS id"
    for kind, (_, table) in KINDS.items():
        on(table, "added", "INSERT", add(kind, new))
        on(table, "changed", "UPDATE", again(kind, new), COLUMNS[kind])
        on(table, "gone", "DELETE", drop(kind, old))
    theirs = "SELECT id FROM posting WHERE company_id = NEW.id"
    on("company", "named", "UPDATE", again("posting", theirs)
       + again("application", f"SELECT id FROM application WHERE posting_id IN ({theirs})"), ("name",))
    on("posting", "named", "UPDATE", again("application", "SELECT id FROM application WHERE posting_id = NEW.id"),
       ("company_id", "title"))
    on("answer_wording", "added", "INSERT", again("answer", "SELECT NEW.answer_id AS id"))
    on("answer_wording", "changed", "UPDATE", again("answer", "SELECT OLD.answer_id AS id UNION SELECT NEW.answer_id"),
       ("answer_id", "wording"))
    on("answer_wording", "gone", "DELETE", again("answer", "SELECT OLD.answer_id AS id"))
    return out


def made_again() -> tuple[str, ...]:
    """The statements that put every trigger as `triggers` gives it now in the place of the one a database has."""
    made = triggers()
    return (*(f"DROP TRIGGER IF EXISTS {re.search(r'search_[a-z_]+', trigger)[0]}" for trigger in made), *made)


# ------------------------------------------------------------- the first fill

FILL = "search_fill"                                 # its name in owed_step (§1): there while the fill has more to do
FILL_ORDER = ("company", "application", "answer", "application_note", "posting_note", "wrong_note", "posting", "company_page")
FILL_ROWS = 100                                      # records a step indexes at most: about 0.1 s of the write lock
FILL_PAUSE = 0.1                                     # seconds between two steps, for the other writers

# What a database with something to find still owes; a new one owes nothing, its triggers index each row as it is written
OWE = f"""INSERT OR IGNORE INTO owed_step (name, why) SELECT '{FILL}', '{{}}'
    WHERE EXISTS (SELECT 1 FROM company) OR EXISTS (SELECT 1 FROM posting) OR EXISTS (SELECT 1 FROM answer_bank)
    OR EXISTS (SELECT 1 FROM wrong_note)"""


def migration() -> tuple[str, ...]:
    return (*TABLES, *triggers(), OWE)


def filling(conn: sqlite3.Connection) -> bool:
    """Has the first fill more to do? Until it hasn't, a search may miss what it hasn't reached."""
    return conn.execute("SELECT 1 FROM owed_step WHERE name = ?", (FILL,)).fetchone() is not None


def _one_by_one(conn: sqlite3.Connection, kind: str, ids: list[int]) -> None:
    """A step's records each by itself, once the step's own statements failed: one whose texts SQLite can't read is named
    in the log and passed, found by its name alone where it has one, so it never stops the fill."""
    for i in ids:
        try:
            for statement in again(kind, f"SELECT {i} AS id"):
                conn.execute(statement)
        except sqlite3.OperationalError as e:
            if e.sqlite_errorcode != sqlite3.SQLITE_ERROR:
                raise
            print(f"search index: the first fill passed {kind} {i}, whose texts can't be read: {e}", flush=True)


def fill_step(conn: sqlite3.Connection, rows: int = FILL_ROWS) -> bool:
    """The fill's next step, in one transaction: the next `rows` records of the kind it is at, the newest first, and in
    owed_step's `why` the place it reached, {kind, before}; False once nothing is owed. A step run twice, or beside a
    write, changes nothing: each record is taken out and put in as it stands under the write lock."""
    from jobagent import db                          # db imports this module
    if not filling(conn):
        return False
    with db.transaction(conn):
        owed = conn.execute("SELECT why FROM owed_step WHERE name = ?", (FILL,)).fetchone()
        if owed is None:
            return False                             # another process ended it
        at = json.loads(owed[0])
        kind, before = at.get("kind", FILL_ORDER[0]), at.get("before", MASK)
        ids = [r[0] for r in conn.execute(f"SELECT id FROM {KINDS[kind][1]} WHERE id < ? ORDER BY id DESC LIMIT ?", (before, rows))]
        if ids:
            conn.execute("CREATE TEMP TABLE IF NOT EXISTS search_step (id INTEGER PRIMARY KEY)")
            conn.execute("DELETE FROM temp.search_step")
            conn.executemany("INSERT INTO temp.search_step (id) VALUES (?)", [(i,) for i in ids])
            try:
                for statement in again(kind, "SELECT id FROM temp.search_step"):
                    conn.execute(statement)
            except sqlite3.OperationalError as e:
                if e.sqlite_errorcode != sqlite3.SQLITE_ERROR:   # a lock, a full disk: no record's own
                    raise
                _one_by_one(conn, kind, ids)
            at = {"kind": kind, "before": ids[-1]}
        if len(ids) < rows:                          # this kind is done
            later = FILL_ORDER[FILL_ORDER.index(kind) + 1:]
            if not later:
                conn.execute("DELETE FROM owed_step WHERE name = ?", (FILL,))
                return False
            at = {"kind": later[0]}
        conn.execute("UPDATE owed_step SET why = ? WHERE name = ?", (json.dumps(at), FILL))
    return True


def fill_in_background(path, stopped: Callable[[], bool], pause: Callable[[float], object]) -> None:
    """The API's thread for the first fill, started once `migrate` is done: step after step with `pause` between them,
    until nothing is owed or the API stops; the next start carries on. A locked database is tried again; anything else
    ends the thread with a line in the log, and the search goes on saying that it isn't whole."""
    from jobagent import db
    try:
        with closing(db.connect(path)) as conn:
            if not filling(conn):
                return
            print("search index: the first fill has begun or carries on", flush=True)
            while not stopped():
                try:
                    if not fill_step(conn):
                        print("search index: the first fill is done", flush=True)
                        return
                except sqlite3.OperationalError as e:
                    if not db.locked(e):
                        raise
                pause(FILL_PAUSE)
    except Exception as e:                           # never the API's end
        print(f"search index: the first fill stopped, and the next start carries on: {type(e).__name__}: {e}", flush=True)


# ------------------------------------------------------------- the words of a query

MAX_WORDS = 8                                        # the words read; any past these are left out
_RUNS = re.compile(r"[^\W_]+")                       # the letters and digits a text is cut into, as unicode61 cuts it
# Endings a word may be cut inside while it is typed: its stem is then shorter than what is typed ("engineeri"), so the
# word is also looked for with the ending whole
ENDINGS = ("ing", "ings", "ed", "er", "ers", "es", "ion", "ions", "ation", "ment", "ments", "ity", "ility", "ive", "ness", "able",
           "ance", "ence", "ical", "ally")


class Word(NamedTuple):
    """One word typed: what each table is asked for it. `name` is None under three characters, where trigrams find
    nothing and `short`, a GLOB over the name, is asked instead; `text` is None for a word with no letter or digit."""
    typed: str
    name: str | None
    short: str | None
    text: str | None


def _quoted(text: str) -> str:
    """A phrase FTS5 reads as text, whatever it holds: AND, a star, a dash or a quote."""
    return '"' + text.replace('"', '""') + '"'


def _any(phrases) -> str:
    return f"({' OR '.join(phrases)})"


def _short(word: str) -> str:
    """The GLOB that finds a word of one or two characters at the start of a word of a lower-case name."""
    literal = "".join(c if c.isalnum() else f"[{c}]" for c in word.lower())
    return f"*[^a-z0-9]{literal}*" if word[0].isalnum() else f"*{literal}*"


def words(q: str) -> list[Word]:
    """The words of a query, NFC. The last is found as a beginning too, in a text from its third letter."""
    typed = [w for w in unicodedata.normalize("NFC", q).replace("\0", " ").split() if w][:MAX_WORDS]
    out = []
    for n, word in enumerate(typed):
        text, runs = None, _RUNS.findall(word)
        if runs:
            phrase = " ".join(runs)
            asked = [_quoted(phrase)]
            if n == len(typed) - 1 and len(runs[-1]) >= 3:
                asked.append(_quoted(phrase) + "*")
                asked += [_quoted(phrase + ending[k:]) for ending in ENDINGS for k in range(1, len(ending))
                          if runs[-1].lower().endswith(ending[:k]) and len(runs[-1]) - k >= 3]
            text = _any(dict.fromkeys(asked))
        out.append(Word(word, _quoted(word) if len(word) >= 3 else None, None if len(word) >= 3 else _short(word), text))
    return out


def among(kind: str) -> tuple[int, int]:
    """The first and the last row id a kind may have."""
    first = KINDS[kind][0] << SHIFT
    return first, first + MASK


# ------------------------------------------------------------- the groups of GET /api/search

ROWS = 5                                             # a group's rows at most
FEW = 5                                              # under this many rows in all, the words are tried with a letter wrong
RANKED = 1_000                                       # the postings bm25 orders: of more that hold the words, the newest
RANKED_REST = 5_000                                  # and the records of every other kind, all of them together
# group -> its first and last kind: a group of several is one run of row ids
GROUPS = {"company": ("company", "company"), "application": ("application", "application"), "posting": ("posting", "posting"),
          "answer": ("answer", "answer"), "note": ("application_note", "wrong_note"), "page": ("company_page", "company_page")}
_KIND_OF = {number: kind for kind, (number, _) in KINDS.items()}
_HAY = "lower(' ' || IFNULL(c.name, '') || ' ' || IFNULL(p.title, ''))"
# kind -> its records' ids and names, for a word too short for trigrams, read from indexes alone
_NAMED = {
    "company": "SELECT id, lower(' ' || name) AS hay FROM company",
    "posting": f"SELECT p.id, {_HAY} AS hay FROM posting p INDEXED BY posting_search LEFT JOIN company c ON c.id = p.company_id",
    "application": f"""SELECT a.id, {_HAY} AS hay FROM application a INDEXED BY application_search
        JOIN posting p INDEXED BY posting_search ON p.id = a.posting_id LEFT JOIN company c ON c.id = p.company_id""",
}


def _by_short(conn, kind: str, asked: list[Word], leave_out: list[int], n: int) -> list[int]:
    """`_ranked`, by name, for words one of which is too short for trigrams: the names of one kind are walked for it."""
    first, last = among(kind)
    phrases, globs = [w.name for w in asked if w.name], [w.short for w in asked if w.short]
    short = " AND ".join("n.hay GLOB ?" for _ in globs)
    out = json.dumps(leave_out)
    if not phrases:
        return [r[0] for r in conn.execute(
            f"""SELECT {first} + n.id FROM ({_NAMED[kind]}) n WHERE {short} AND {first} + n.id NOT IN (SELECT value FROM json_each(?))
                ORDER BY n.id DESC LIMIT ?""", (*globs, out, n))]
    return [r[0] for r in conn.execute(
        f"""SELECT id FROM (SELECT s.rowid AS id, bm25(search_name) AS score FROM search_name s
              CROSS JOIN ({_NAMED[kind]}) n ON n.id = s.rowid - {first} AND {short}
              WHERE search_name MATCH ? AND s.rowid BETWEEN ? AND ? AND s.rowid NOT IN (SELECT value FROM json_each(?))
              ORDER BY s.rowid DESC LIMIT ?) ORDER BY score, id DESC LIMIT ?""",
        (*globs, " AND ".join(phrases), first, last, out, RANKED, n))]


def _ranked(found: list[tuple[int, float]], leave_out, most: int) -> list[int]:
    """The row ids of `found`, (id, bm25) the newest first, the best first and then the newest: of the newest `most` that
    `leave_out` doesn't hold."""
    out = set(leave_out)
    return [i for i, _ in sorted([f for f in found if f[0] not in out][:most], key=lambda f: (f[1], -f[0]))]


def _holding(conn, table: str, phrases: list[str], rest: bool, postings: int) -> tuple[list, list]:
    """What holds every phrase, as (row id, bm25), the newest first: the newest RANKED_REST of every kind but the postings
    where `rest` asks for them, and the newest `postings` postings. In one statement, the postings being the run of ids
    before the others: bm25 counts the phrases through the whole index once for each statement, most of a common word's
    search (issue 1965)."""
    others, posts = [], []
    if not phrases or not (rest or postings):
        return others, posts
    first, split = among("posting")
    last = among("company_page")[1] if rest else split

    def rows(first: int, last: int):
        return conn.execute(f"""SELECT rowid, bm25({table}) FROM {table} WHERE {table} MATCH ? AND rowid BETWEEN ? AND ?
            ORDER BY rowid DESC""", (" AND ".join(phrases), first, last))
    with closing(rows(first if postings else split + 1, last)) as found:
        for i, score in found:
            if i <= split:
                posts.append((i, score))
                if len(posts) == postings:
                    break
            else:
                others.append((i, score))
                if len(others) == RANKED_REST:       # the ones past these are never read: the postings by themselves
                    break
    if postings and len(others) == RANKED_REST and not posts:
        with closing(rows(first, split)) as found:
            posts = [(i, score) for (i, score), _ in zip(found, range(postings))]
    return others, posts


def _find(conn, asked: list[Word], had: dict[str, list[tuple[int, str]]], how: str | None = None) -> None:
    """Each group's rows added to `had` as (row id, how it was found), those by name first, one past ROWS at most. A
    posting shown as an application above is left out of the postings."""
    from jobagent import db                          # db imports this module
    short = any(w.short for w in asked)
    first = among("application")[0]                  # an application neither sent nor with a page is no row (issue 2516)
    hollow = {first + r[0] for r in conn.execute(db.HOLLOW[1:-1])}
    by = {"name": ("search_name", [w.name for w in asked if w.name]), "text": ("search_text", [w.text for w in asked if w.text])}

    def add(group: str, found: list[int], matched: str) -> None:
        rows = had.setdefault(group, [])
        there = {i for i, _ in rows} | (hollow if group == "application" else set())
        rows += [(i, how or matched) for i in found if i not in there][:ROWS + 1 - len(rows)]

    def room(group: str) -> bool:
        return len(had.get(group, ())) <= ROWS
    shown = [i for i, _ in had.get("posting", ())]
    spare = 2 * ROWS                                 # the postings left out at most: ROWS applications' and ROWS already found
    posts: dict[str, list] = {"name": [], "text": []}
    for matched, (table, phrases) in by.items():
        rest = any(room(g) for g in GROUPS if g != "posting")
        # the texts' postings only where the names' may leave room, whichever are left out; after a short word, below
        wanted = RANKED + spare if not short and room("posting") and len(posts["name"]) <= ROWS + spare else 0
        if matched == "name" and short:
            for group in ("company", "application"):
                add(group, _by_short(conn, group, asked, [], ROWS + 1), matched)
            continue
        others, posts[matched] = _holding(conn, table, phrases, rest, wanted)
        found = _ranked(others, (), RANKED_REST)
        for group, (kind, to) in GROUPS.items():
            if group != "posting":
                first, last = among(kind)[0], among(to)[1]
                add(group, [i for i in found if first <= i <= last], matched)
    ids = json.dumps([i & MASK for i, _ in had.get("application", [])[:ROWS]])
    hidden = shown + [among("posting")[0] + r[0] for r in conn.execute(
        "SELECT posting_id FROM application WHERE id IN (SELECT value FROM json_each(?))", (ids,))]
    for matched, (table, phrases) in by.items():
        if room("posting"):
            if matched == "text" and short:
                posts[matched] = _holding(conn, table, phrases, False, RANKED + spare)[1]
            add("posting", _by_short(conn, "posting", asked, hidden, ROWS + 1) if matched == "name" and short
                else _ranked(posts[matched], hidden + [i for i, _ in had.get("posting", ())], RANKED), matched)


# ------------------------------------------------------------- a word with a letter or two wrong

TYPO_ROWS = 400                                      # the titles read for each three letters of a word, the newest
TYPO_WORDS = 6                                       # the spellings tried for one word


def letters_allowed(word: str) -> int:
    """Letters a typed word may have wrong, as the page's own search counts them (ui/src/search/results.ts): none under
    four or with a digit or a mark in it, one from four, two from eight."""
    return 0 if len(word) < 4 or not word.isalpha() else 1 if len(word) < 8 else 2


def letters_off(a: str, b: str, most: int) -> int:
    """How many letters are wrong, missing, added or swapped between two words; past `most`, more than `most`."""
    if abs(len(a) - len(b)) > most:
        return most + 1
    before, last = [], list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            off = min(last[j] + 1, row[j - 1] + 1, last[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                off = min(off, before[j - 2] + 1)
            row.append(off)
        if min(row) > most:
            return most + 1
        before, last = last, row
    return last[-1]


def spellings(conn, word: str, companies: list[str]) -> list[str]:
    """The words of companies' names and postings' titles a letter or two from `word`, the nearest first and then the
    most used. Every one of the `companies` is read; a title only where it shares three letters in a row with the word."""
    typed, most = word.lower(), letters_allowed(word)
    if not most:
        return []
    first, last = among("posting")
    ids: set[int] = set()                            # by each trigram alone, so a rare one isn't lost among a common one's rows
    for trigram in {typed[k:k + 3] for k in range(len(typed) - 2)}:
        ids.update(r[0] - first for r in conn.execute(
            "SELECT rowid FROM search_name WHERE search_name MATCH ? AND rowid BETWEEN ? AND ? ORDER BY rowid DESC LIMIT ?",
            (f"title : {_quoted(trigram)}", first, last, TYPO_ROWS)))
    names = companies + [r[0] for r in conn.execute(
        """SELECT title FROM posting INDEXED BY posting_search WHERE id IN (SELECT value FROM json_each(?))
           AND title IS NOT NULL""", (json.dumps(sorted(ids)),))]
    used: dict[str, int] = {}
    for name in names:
        for w in _RUNS.findall(name.lower()):
            used[w] = used.get(w, 0) + 1
    letters = set(typed)                             # a wrong letter changes two of a word's letters at most: most words end here
    near = [(off, -n, w) for w, n in used.items() if w != typed and abs(len(w) - len(typed)) <= most
            and len(letters.symmetric_difference(w)) <= 2 * most and (off := letters_off(typed, w, most)) <= most]
    return [w for *_, w in sorted(near)[:TYPO_WORDS]]


def respelled(conn, asked: list[Word]) -> list[Word] | None:
    """The words with the spellings near each as good as it; None when there are none."""
    if not any(letters_allowed(w.typed) for w in asked):
        return None
    out, companies = [], [r[0] for r in conn.execute("SELECT name FROM company")]
    for w in asked:
        near = spellings(conn, w.typed, companies)
        out.append(w if not near else w._replace(name=_any([w.name, *map(_quoted, near)]),
                                                 text=_any([w.text, *map(_quoted, near)])))
    return out if out != asked else None


# ------------------------------------------------------------- a row as the reply shows it

_OF_POSTING = """SELECT x.id, c.name AS company, p.title, x.{at} AS at, p.id AS posting_id FROM {table} x
    LEFT JOIN posting p ON p.id = {posting} LEFT JOIN company c ON c.id = p.company_id WHERE x.id = ?"""
_APPLICATION = """SELECT x.id, c.name AS company, p.title, {at} AS at, a.id AS application_id, a.submitted_at IS NOT NULL
    OR IFNULL(a.submit_mode = 'parked', 0) AS sent FROM {table} x JOIN application a ON a.id = {application}
    LEFT JOIN posting p ON p.id = a.posting_id LEFT JOIN company c ON c.id = p.company_id WHERE x.id = ?"""
_COMPANY = """SELECT x.id, c.name AS company, NULL AS title, {at} AS at, EXISTS (SELECT 1 FROM posting p JOIN application a
    ON a.posting_id = p.id WHERE p.company_id = c.id) AS applied FROM {table} x JOIN company c ON c.id = {company} WHERE x.id = ?"""
_SHOWN = {
    "company": _COMPANY.format(table="company", company="x.id", at="NULL"),
    "posting": _OF_POSTING.format(table="posting", posting="x.id", at="first_seen"),
    "application": _APPLICATION.format(table="application", application="x.id", at="x.submitted_at"),
    "answer": "SELECT id, NULL AS company, question_normalized AS title, last_used AS at FROM answer_bank WHERE id = ?",
    "application_note": _APPLICATION.format(table="application_note", application="x.application_id", at="x.created_at"),
    "posting_note": _OF_POSTING.format(table="posting_note", posting="x.posting_id", at="created_at"),
    "wrong_note": "SELECT id, NULL AS company, item AS title, created_at AS at FROM wrong_note WHERE id = ?",
    "company_page": _COMPANY.format(table="company_page", company="x.company_id", at="x.fetched_at"),
}


def _open(kind: str, field: str, row: sqlite3.Row) -> str:
    """The new console's address of a row, as its Search opens one (ui/src/search/results.ts): the Form tab for a text of
    an application's form, else a sent or filled application's detail or its page's review; a posting's drawer; a
    company's applications, else its postings; and on the You page the saved answer, or the item a wrong fact is about."""
    keys = row.keys()
    if kind == "application" and field in ("cover_letter", "draft", "sent"):
        return f"/page/{row['application_id']}/form"
    if "application_id" in keys:
        return f"/applications?open={row['application_id']}" if row["sent"] else f"/page/{row['application_id']}/review"
    if "posting_id" in keys:
        return f"/postings/{row['posting_id']}"
    if "applied" in keys:
        return f"/{'applications' if row['applied'] else 'postings'}?q={quote(row['company'], safe='')}"
    return you_at(f"answer:{row['id']}" if kind == "answer" else row["title"])


def you_at(item: str) -> str:
    """The You page opened at one of its items, `profile:<key>`, `answer:<id>`, `project:<id>` or `fact:<id>`."""
    return f"/you?at={quote(item, safe=':')}"


SNIPPET_WORDS = 18                                   # a snippet's length, about
_ON, _OFF = "\x02", "\x03"                         # round a marked word while SQLite cuts the snippet


def _pieces(marked: str) -> list[dict]:
    """A marked text as the reply holds it: its pieces in order, each `hit` or not."""
    return [{"text": text, "hit": bool(n % 2)} for n, text in enumerate(re.split(f"[{_ON}{_OFF}]", marked)) if text]


def _named(texts: list[tuple[str, str]], asked: list[Word]) -> tuple[str, list[dict]]:
    """The name a row was found by, its title before its company where both hold as many of the words, with each word
    marked wherever it stands in it."""
    def held(text: str) -> int:
        return sum(1 for w in asked if re.search(re.escape(w.typed), text, re.I))
    field, text = max(reversed([t for t in texts if t[0] in ("company", "title")]), key=lambda t: held(t[1]))
    hits = sorted({m.span() for w in asked for m in re.finditer(re.escape(w.typed), text, re.I)})
    marked, at = "", 0
    for start, end in hits:
        if end > at:
            marked += text[at:max(at, start)] + _ON + text[max(at, start):end] + _OFF
            at = end
    return field, _pieces(marked + text[at:])


def _in_text(scratch: sqlite3.Connection, texts: list[tuple[str, str]], asked: list[Word]) -> tuple[str, list[dict]]:
    """The text a row was found in and the piece of it round the words: of the record's texts the one that holds the
    most of the words, a name only when no other holds as many. SQLite finds and cuts them, with `search_text`'s own
    tokenizer, in a table of the shown records alone."""
    phrases = list(dict.fromkeys(w.text for w in asked if w.text))
    first = scratch.execute("SELECT IFNULL(max(rowid), 0) + 1 FROM record").fetchone()[0]   # after the rows before it: a DELETE reads each again
    scratch.executemany("INSERT INTO record (rowid, text) VALUES (?, ?)", list(enumerate((t for _, t in texts), first)))
    held = dict.fromkeys(range(len(texts)), 0)
    for phrase in phrases:
        for (n,) in scratch.execute("SELECT rowid FROM record WHERE record MATCH ? AND rowid >= ?", (phrase, first)):
            held[n - first] += 1
    best = max(held, key=lambda n: (held[n], texts[n][0] not in ("company", "title"), -n))
    cut = scratch.execute("SELECT snippet(record, 0, ?, ?, '…', ?) FROM record WHERE record MATCH ? AND rowid = ?",
                          (_ON, _OFF, SNIPPET_WORDS, " OR ".join(phrases), first + best)).fetchone()
    return texts[best][0], _pieces(cut[0] if cut else texts[best][1][:120])


def _row(conn, scratch, i: int, how: str, asked: list[Word]) -> dict | None:
    kind, record = _KIND_OF[i >> SHIFT], i & MASK
    shown = conn.execute(_SHOWN[kind], (record,)).fetchone()
    texts = [(field, " ".join(re.sub(f"[{_ON}{_OFF}]", "", str(text)).split()))
             for field, text in conn.execute(FIELDS[kind].format(id="?1"), (record,)) if text]
    if shown is None or not texts:
        return None                                  # gone since it was found
    if how == "state":
        field, snippet = "state", _pieces(_state_said(conn, kind, record))
    else:
        field, snippet = _named(texts, asked) if how == "name" else _in_text(scratch, texts, asked)
    return {"kind": kind, "id": record, "company": shown["company"], "title": shown["title"], "at": shown["at"],
            "open": _open(kind, field, shown), "matched": how, "field": field, "snippet": snippet}


# ------------------------------------------------------------- words that name a state (issue 1911)

OUTCOME_WORDS = {"pending": "pending", "screen": "screen", "screens": "screen", "onsite": "onsite", "onsites": "onsite",
                 "offer": "offer", "offers": "offer", "turned down": "turned_down", "turned-down": "turned_down",
                 "rejected": "turned_down", "rejection": "turned_down", "rejections": "turned_down"}
SENT_WORDS = ("sent", "submitted", "applied")         # "applied" only as `_applied_alone` says
VERDICT_WORDS = {"skipped": "skip", "blocked": "blocked"}
# a job's state -> the words it is found by and shown with
JOB_SAID = {"failed": "failed", "needs_input": "waiting for you, parked", "queued": "waiting, queued", "held": "waiting, held",
            "waiting": "waiting for the night's batch"}   # a day job's is the next batch (plain.batch_named)
JOB_WORDS = {"failed": ("failed",), "waiting": ("needs_input", "queued", "held", "waiting"), "parked": ("needs_input",),
             "queued": ("queued",), "held": ("held",)}
FILLER = ("in", "on", "the", "was", "were")          # left out beside a state: "sent on Dec 12"
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")


class State(NamedTuple):
    """What a query's words say of a state: an application's `outcomes`, `sent` or `filled`, a posting's `archived`,
    `verdicts` and `aside`, skipped by triage or by the user, a job's states; `period`, the local days asked, [first, past the last); `rest`, its other words; and `kept`, every word but the
    period's, which the jobs are found by."""
    outcomes: tuple[str, ...]
    sent: bool
    filled: bool
    archived: bool
    verdicts: tuple[str, ...]
    jobs: tuple[str, ...]
    period: tuple[dt.date, dt.date] | None
    rest: str
    kept: str
    aside: bool = False


def _period(tokens: list[str], today: dt.date) -> tuple[tuple[dt.date, dt.date], int] | None:
    """The days the first tokens name and how many tokens that took: today, yesterday, this or last week (Monday first, as
    the Funnel counts) or month, or a month, its latest, with a day or not."""
    day, first, then = dt.timedelta(days=1), tokens[0], tokens[1] if len(tokens) > 1 else ""
    if first in ("today", "yesterday"):
        start = today - day * (first == "yesterday")
        return (start, start + day), 1
    if first in ("this", "last") and then == "week":
        start = today - day * today.weekday() - 7 * day * (first == "last")
        return (start, start + 7 * day), 2
    if first in ("this", "last") and then == "month":
        start = today.replace(day=1)
        start = (start - day).replace(day=1) if first == "last" else start
        return (start, (start + 31 * day).replace(day=1)), 2
    month = next((n for n, name in enumerate(MONTHS, 1) if first in (name, name[:3])), None)
    if month is None:
        return None
    number = int(then) if then.isdecimal() and len(then) <= 2 else None
    for year in (today.year, today.year - 1):
        try:
            start = dt.date(year, month, number or 1)
        except ValueError:                           # no such day
            continue
        if start <= today:
            return (start, start + day if number else (start + 31 * day).replace(day=1)), 2 if number else 1
    return None


def _applied_alone(tokens: list[str], today: dt.date) -> bool:
    """Does nothing but one period and FILLER stand beside "applied"? Beside any other word it is a name's, "Applied AI"."""
    others = [t for t in tokens if t != "applied" and t not in FILLER]
    return not others or ((days := _period(others, today)) is not None and days[1] == len(others))


def state_of(q: str) -> State | None:
    """What the words of a query say of a state, or None when none names one: a day is read only beside a state."""
    from jobagent import jobs                        # jobs imports db, which imports this module
    tokens = [t for t in (w.strip(".,;:()\"'") for w in unicodedata.normalize("NFC", q).lower().split()) if t][:MAX_WORDS]
    for n in range(len(tokens) - 1, 0, -1):          # the one state named by two words
        if tokens[n - 1:n + 1] == ["turned", "down"]:
            tokens[n - 1:n + 1] = ["turned down"]
    known = {*OUTCOME_WORDS, *SENT_WORDS, *VERDICT_WORDS, *JOB_WORDS, "filled", "archived"}
    today = jobs.clock().astimezone().date()
    if "applied" in tokens and not _applied_alone(tokens, today):
        known.discard("applied")                     # a word of a name (issue 1969)
    if not known & set(tokens):
        return None
    outcomes, verdicts, states, rest, kept, period, n = [], [], [], [], [], None, 0
    while n < len(tokens):
        token, took = tokens[n], 1
        if token in OUTCOME_WORDS:
            outcomes.append(OUTCOME_WORDS[token])
        elif token in VERDICT_WORDS:
            verdicts.append(VERDICT_WORDS[token])
        elif token in JOB_WORDS:
            states += JOB_WORDS[token]
        elif token not in known and token not in FILLER:
            if period is None and (days := _period(tokens[n:], today)):
                period, took = days
            else:
                rest.append(token)
        if took == 1 and token not in FILLER and (period is None or token in known or token in rest):
            kept.append(token)
        n += took
    sent, filled = any(t in SENT_WORDS and t in known for t in tokens), "filled" in tokens
    # a no is a company's or the user's own, and these words say either: a posting set aside is found too, unless another word
    # asks for applications alone (issue 2515)
    aside = set(outcomes) == {"turned_down"} and not (sent or filled)
    return State(tuple(outcomes), sent, filled, "archived" in tokens, tuple(verdicts), tuple(states), period,
                 " ".join(rest), " ".join(kept), aside)


def _stamps(period: tuple[dt.date, dt.date] | None) -> tuple[str, str]:
    """The period's first and last moments as §1's timestamps; all of time with none."""
    if period is None:
        return "", "~"
    return tuple(dt.datetime.combine(day, dt.time()).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") for day in period)


def _newest_named(conn, kind: str, names: list[str], most: int) -> list[int]:
    """The ids of the newest `most` records of a kind in NAMES whose company and title hold every one of the phrases, in
    no other order: ordering them by bm25 reads far more of the index."""
    first, last = among(kind)
    return [r[0] - first for r in conn.execute(
        "SELECT rowid FROM search_name WHERE search_name MATCH ? AND rowid BETWEEN ? AND ? ORDER BY rowid DESC LIMIT ?",
        (" AND ".join(names), first, last, most))]


def _by_state(conn, state: State | None) -> dict[str, list[tuple[int, str]]]:
    """The applications and the postings in the state asked whose names hold the rest of the words, the latest first, one
    past ROWS at most: `_find`'s `had` to begin with. An application is dated by its outcome's day where one is asked
    without "sent", else by the day it was sent; a posting by the day it was archived. A word for a no finds both kinds,
    the applications turned down and the postings set aside (`aside`); beside a verdict's word, the postings alone."""
    if state is None or state.jobs:
        return {}
    if state.aside:                                  # no application has a verdict, so beside one only postings are found
        return {**_applications_in(conn, state), **_postings_in(conn, state)}
    return _applications_in(conn, state) if state.outcomes or state.sent or state.filled else _postings_in(conn, state)


def _applications_in(conn, state: State) -> dict[str, list[tuple[int, str]]]:
    """_by_state's applications."""
    start, end = _stamps(state.period)
    asked = words(state.rest)
    if state.verdicts:                               # an application has no verdict
        return {}
    where, args = [], []
    of = """JOIN posting p INDEXED BY posting_search ON p.id = a.posting_id
        LEFT JOIN company c ON c.id = p.company_id""" if asked else ""   # the names, only where a word asks for one
    for word in asked:
        where.append(f"{_HAY} GLOB ?" if word.short else f"instr({_HAY}, ?) > 0")
        args.append(word.short or word.typed.lower())
    if state.archived:
        where.append("EXISTS (SELECT 1 FROM posting x INDEXED BY posting_by_id WHERE x.id = a.posting_id AND x.archived_at IS NOT NULL)")
    if state.filled:
        where.append("a.submitted_at IS NULL AND a.submit_mode = 'parked'")
    else:
        where.append("a.submitted_at IS NOT NULL")
    if state.outcomes:
        where.append("a.outcome IN (SELECT value FROM json_each(?))")
        args.append(json.dumps(state.outcomes))
    if state.period and state.outcomes and not state.sent:
        where.append("""EXISTS (SELECT 1 FROM application_outcome o WHERE o.application_id = a.id AND o.outcome = a.outcome
            AND o.undone_at IS NULL AND o.changed_at >= ? AND o.changed_at < ?)""")
        args += [start, end]
    elif state.period:
        where.append("a.submitted_at >= ? AND a.submitted_at < ?")
        args += [start, end]
    return {"application": [(among("application")[0] + r[0], "state") for r in conn.execute(
        f"""SELECT a.id FROM application a INDEXED BY application_search {of} WHERE {' AND '.join(where)}
            ORDER BY a.submitted_at DESC, a.id DESC LIMIT ?""", (*args, ROWS + 1))]}


def _postings_in(conn, state: State) -> dict[str, list[tuple[int, str]]]:
    """_by_state's postings."""
    from jobagent import db                          # db imports this module
    start, end = _stamps(state.period)
    asked = words(state.rest)
    first, named, ids = among("posting")[0], "", ()
    if asked:                                        # the newest postings with that name
        by_name = ([i & MASK for i in _by_short(conn, "posting", asked, [], RANKED)] if any(w.short for w in asked)
                   else _newest_named(conn, "posting", [w.name for w in asked], RANKED))
        named, ids = "AND id IN (SELECT value FROM json_each(?))", (json.dumps(by_name),)
    index, column, values = (("posting_untriaged", "triage_verdict", state.verdicts) if state.verdicts
                             else ("posting_state", "state", ("rejected",) if state.aside else db.POSTING_STATES))
    lead = "AND copy_of IS NULL" if state.aside else ""   # equal in the index, so the newest come first with no sort
    if state.aside and state.verdicts:               # found by its verdict, which a posting the user brought back keeps
        lead += " AND state = 'rejected'"
    found = []
    for value in values:                             # each through its index, so only the rows shown are read
        for when, given in (("archived_at >= ? AND archived_at < ? ORDER BY archived_at DESC", (start, end)),
                            *([] if state.archived or state.period else [("archived_at IS NULL ORDER BY id DESC", ())])):
            when, order = when.split(" ORDER BY ")
            found += [(r[1] or "~", r[0]) for r in conn.execute(
                f"SELECT id, archived_at FROM posting INDEXED BY {index} WHERE {column} = ? AND {when} {lead} {named} ORDER BY {order} LIMIT ?",
                (value, *given, *ids, ROWS + 1))]
    return {"posting": [(first + i, "state") for _, i in sorted(found, reverse=True)[:ROWS + 1]]}


def _day(stamp: str) -> str:
    day = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone()
    return f"{day:%b} {day.day}, {day.year}"


def _state_said(conn, kind: str, record: int) -> str:
    """The state a row was found by, in words: "Turned down Dec 20, 2026, sent Nov 3, 2026", a company's no; "Skipped" or
    "Dropped by you", a posting set aside."""
    if kind == "posting":
        archived, verdict, at, skipped_from = conn.execute(
            "SELECT archived_at, triage_verdict, state, skipped_from FROM posting WHERE id = ?", (record,)).fetchone()
        said = [f"archived {_day(archived)}"] if archived else []
        if at == "rejected" and (skipped_from or verdict not in ("skip", "blocked")):   # the user's Skip, as db.DROPPED reads it
            said.append("dropped by you")
        elif verdict:
            said.append({"skip": "skipped"}.get(verdict, verdict))
    else:
        sent, outcome, changed = conn.execute(
            """SELECT submitted_at, outcome, (SELECT o.changed_at FROM application_outcome o WHERE o.application_id = a.id
                 AND o.outcome = a.outcome AND o.undone_at IS NULL ORDER BY o.id DESC LIMIT 1) FROM application a WHERE a.id = ?""", (record,)).fetchone()
        if sent is None:
            return "Filled, not sent"
        day, outcome = f"sent {_day(sent)}", outcome.replace("_", " ")
        said = [day, outcome] if outcome == "pending" else [f"{outcome} {_day(changed)}" if changed else outcome, day]
    said = ", ".join(said)
    return said[:1].upper() + said[1:]


INDEXING = "Still indexing: a result may be missing for a few minutes."


def groups(conn: sqlite3.Connection, q: str) -> list[dict]:
    """GET /api/search's `groups` (§5): of each kind the rows that hold every word, ROWS at most, and whether it had more;
    by name before by text, then bm25, then the newest. Under FEW rows in all, the same again with the words' near
    spellings, those rows after the others. What a word naming a state finds comes before them all (issue 1911)."""
    asked = words(q)
    had = _by_state(conn, state_of(q))
    if asked:
        _find(conn, asked, had)
    exact = {i for rows in had.values() for i, _ in rows}
    near = respelled(conn, asked) if len(exact) < FEW else None
    if near:
        _find(conn, near, had, "typo")
    with closing(sqlite3.connect(":memory:")) as scratch:
        scratch.execute("CREATE VIRTUAL TABLE record USING fts5(text, tokenize='porter unicode61 remove_diacritics 2')")
        return [{"kind": group, "rows": [row for i, how in had.get(group, [])[:ROWS]
                                         if (row := _row(conn, scratch, i, how, asked if i in exact else near))],
                 "more": len(had.get(group, [])) > ROWS} for group in GROUPS]


# ------------------------------------------------------------- what no table holds, from memory (issue 1911)

# group -> its kinds. The first three stay on the API's shelf; the last two are laid out again for each search
HELD = {"resume": ("resume",), "story": ("story", "topic"), "fact": ("profile", "project", "fact", "bullet"),
        "notification": ("notification",), "job": ("job",)}
PAGES_NOW = 3                                        # resume pages a search reads itself; of more, a thread reads them all


class Entry(NamedTuple):
    """One thing on a shelf: its kind and id, what a row shows of it, and the text it is found by beside its title."""
    kind: str
    id: int | str
    title: str | None
    text: str
    open: str
    company: str | None = None
    at: str | None = None


class Shelf:
    """Texts found as `search_text` finds them, in this process's memory alone. Each source is laid down whole and
    replaced whole."""

    def __init__(self):
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        self.conn.execute("""CREATE VIRTUAL TABLE record USING fts5(title, text, prefix='3',
            tokenize='porter unicode61 remove_diacritics 2')""")
        self.entries: dict[int, Entry] = {}
        self.sources: dict = {}                      # source -> its rows' ids
        self.seen: dict = {}                         # source -> what it was read from, so it is read again only once that changes
        self.next = 1
        self.reader: threading.Thread | None = None
        self.stopped = threading.Event()

    def put(self, source, entries: list[Entry]) -> None:
        with self.lock:
            self.drop(source)
            ids = range(self.next, self.next + len(entries))
            self.next += len(entries)
            clean = [e._replace(text=" ".join(re.sub(f"[{_ON}{_OFF}]", "", e.text).split())) for e in entries]
            with self.conn:                          # one transaction: FTS5 writes its index out at each one's end
                self.conn.execute("BEGIN")
                self.conn.executemany("INSERT INTO record (rowid, title, text) VALUES (?, ?, ?)",
                                      [(i, " ".join(t for t in (e.company, e.title) if t), e.text) for i, e in zip(ids, clean)])
            self.entries.update(zip(ids, clean))
            self.sources[source] = list(ids)

    def drop(self, source) -> None:
        with self.lock:
            for i in self.sources.pop(source, ()):
                del self.entries[i]
                self.conn.execute("DELETE FROM record WHERE rowid = ?", (i,))

    def keep(self, source, seen, read: Callable[[], list[Entry]]) -> None:
        """`source` as `read` gives it, read again only when `seen` changes. What can't be read leaves what was there
        and one line in the log, never the error's own words: they may quote the file."""
        with self.lock:
            if self.seen.get(source, self) == seen:
                return
            self.seen[source] = seen
            try:
                self.put(source, read())
            except Exception as e:
                print(f"search: {source} can't be read, so what it held before is searched: {type(e).__name__}", flush=True)

    def groups(self, names, asked: list[Word]) -> list[dict]:
        """GET /api/search's groups of these kinds: the rows that hold every word, the best first, ROWS at most."""
        phrases, out = [w.text for w in asked if w.text], {name: [] for name in names}
        with self.lock:
            every = " AND ".join(phrases)
            for (i,) in self.conn.execute("SELECT rowid FROM record WHERE record MATCH ? ORDER BY bm25(record), rowid",
                                          (every,)).fetchall() if phrases else ():
                e = self.entries[i]
                rows = next((out[name] for name in names if e.kind in HELD[name]), None)
                if rows is not None and len(rows) <= ROWS:   # a snippet is cut only for a row shown
                    text = self.conn.execute("SELECT snippet(record, 1, ?, ?, '…', ?) FROM record WHERE record MATCH ? AND rowid = ?",
                                             (_ON, _OFF, SNIPPET_WORDS, every, i)).fetchone()[0]
                    by_title = _ON not in text
                    rows.append({"kind": e.kind, "id": e.id, "company": e.company, "title": e.title, "at": e.at, "open": e.open,
                                 "matched": "name" if by_title else "text", "field": "title" if by_title else e.kind,
                                 "snippet": _pieces(text)})
        return [{"kind": name, "rows": rows[:ROWS], "more": len(rows) > ROWS} for name, rows in out.items()]

    def pages(self, conn: sqlite3.Connection, find: Callable[[str], Path | None]) -> bool:
        """Lays down the text of every application's resume page not here yet and takes away one replaced or gone: up to
        PAGES_NOW now, more on a thread. True while that thread has more to read. `find` gives a stored path's file."""
        now = dict(conn.execute("""SELECT id, resume_path FROM application INDEXED BY application_latest
                                   WHERE id > 0 AND resume_path IS NOT NULL""").fetchall())
        with self.lock:
            held = {source[1]: seen for source, seen in self.seen.items() if source[0] == "resume"}
            for i in held.keys() - now.keys():
                self.drop(("resume", i))
                del self.seen["resume", i]
            new = [(i, now[i]) for i in sorted(now, reverse=True) if held.get(i) != now[i]]
            if self.reader is not None and self.reader.is_alive():
                return True
            if len(new) > PAGES_NOW:
                self.reader = threading.Thread(target=self._read, args=(new, find), name="search-pages", daemon=True)
                self.reader.start()
                return True
            self._read(new, find)
        return False

    def _read(self, pages: list[tuple[int, str]], find) -> None:
        for i, stored in pages:
            if self.stopped.is_set():
                return
            path = find(stored)
            text = page_text(path) if path else ""
            self.keep(("resume", i), stored, lambda: [Entry("resume", i, None, text, f"/page/{i}/review")] if text else [])

    def close(self) -> None:
        """Stops the reading of pages, after the one it is at."""
        self.stopped.set()
        if self.reader is not None:
            self.reader.join()


def page_text(pdf: Path) -> str:
    """A resume page's text, read from its PDF once: it is kept in a file beside it, which a changed PDF makes stale.
    One that can't be read has none, with a line in the log."""
    kept = pdf.with_suffix(".search.json")
    try:
        stat = pdf.stat()
        of = [stat.st_size, stat.st_mtime_ns]
        try:
            was = json.loads(kept.read_text(encoding="utf-8"))
            if was["of"] == of:
                return was["text"]
        except (OSError, ValueError, KeyError, TypeError):
            pass                                     # none kept, or not one this wrote
        from pypdf import PdfReader
        text = "\n".join(page.extract_text() for page in PdfReader(str(pdf)).pages)
    except Exception as e:                           # pypdf raises many kinds on a broken file
        print(f"search: a resume page can't be read, so it isn't found: {pdf.parent.name}: {type(e).__name__}", flush=True)
        return ""
    try:
        part = kept.with_suffix(".partial")
        part.write_text(json.dumps({"of": of, "text": text}), encoding="utf-8")
        os.replace(part, kept)
    except OSError as e:
        print(f"search: a resume page's text can't be kept, so the next start reads it again: {type(e).__name__}", flush=True)
    return text


JOBS_READ = 100                                      # the newest failed and waiting jobs a search reads, those of the postings named and the companies' researches
_JOBS = """SELECT id FROM job INDEXED BY job_claim WHERE state IN ('needs_input', 'queued', 'held', 'waiting')
    UNION ALL SELECT id FROM job INDEXED BY job_failed WHERE state = 'failed'"""


def job_entries(conn: sqlite3.Connection, state: State | None, asked: list[Word]) -> list[Entry]:
    """The failed and waiting jobs a search may find, by what each does, its state and what it was for: the newest, those
    of the newest postings whose names hold the words that are neither, and the researches of the newest such companies.
    One opens its page's History tab, else its posting, else Activity."""
    from jobagent import db                          # db imports this module
    from jobagent.verify import plain
    ours = set(" ".join([*plain.JOB_TITLES.values(), *JOB_SAID.values()]).lower().replace(",", "").split())
    ids = [r[0] for r in conn.execute(f"SELECT id FROM ({_JOBS}) ORDER BY id DESC LIMIT ?", (JOBS_READ,))]
    names = [w.name for w in asked if w.name and w.typed.lower() not in ours]
    if names:
        named = json.dumps(_newest_named(conn, "posting", names, JOBS_READ))
        ids += [r[0] for r in conn.execute(
            f"""SELECT id FROM job INDEXED BY job_posting WHERE json_extract(payload, '$.posting_id') IN (SELECT value FROM json_each(?))
                AND id IN ({_JOBS}) ORDER BY id DESC LIMIT ?""", (named, JOBS_READ))]
        companies = _newest_named(conn, "company", names, JOBS_READ)
        if companies:                                # the kind's ids and the states' from indexes alone: only what is in both is opened
            ids += [r[0] for r in conn.execute(
                f"""{db._CLAIMERS} SELECT id FROM job WHERE id IN (
                      SELECT j.id FROM claimer CROSS JOIN job j INDEXED BY job_ended ON j.claimed_by IS claimer.name
                        AND j.kind = 'research_company'
                      INTERSECT SELECT id FROM ({_JOBS}))
                    AND payload ->> '$.company_id' IN (SELECT value FROM json_each(?)) ORDER BY id DESC LIMIT ?""",
                (json.dumps(companies), JOBS_READ))]
    start, end = _stamps(state.period if state else None)
    out = []
    for r in conn.execute(
            f"""SELECT j.id, j.kind, j.state, CASE WHEN j.state = 'waiting' THEN {db.waits_for_night_sql('j')} END AS night,
                      COALESCE(j.finished_at, j.started_at, j.created_at) AS at, p.id AS posting_id, p.title,
                      COALESCE(CASE WHEN j.kind = 'discover_company' THEN j.payload ->> '$.name' END, c.name) AS company,
                      COALESCE(j.payload ->> '$.application_id', (SELECT max(a.id) FROM application a INDEXED BY application_posting
                                                                  WHERE a.posting_id = p.id)) AS application_id
               FROM job j LEFT JOIN posting p INDEXED BY posting_search ON p.id = j.payload ->> '$.posting_id'
               LEFT JOIN company c ON c.id = IFNULL(p.company_id, j.payload ->> '$.company_id')
               WHERE j.id IN (SELECT value FROM json_each(?)) ORDER BY j.id DESC""", (json.dumps(ids),)):
        if start <= r["at"] < end:
            what = plain.job_title(r["kind"])
            out.append(Entry("job", r["id"], r["title"] or (None if r["company"] else what), f"{what}: {plain.batch_named(JOB_SAID[r['state']], bool(r['night']))}",
                             plain.workspace(r["application_id"], "history", r["posting_id"]).lstrip("#"), r["company"], r["at"]))
    return out
