"""
The model gateway: prompt files, hashing, the token budget, llm_call rows and
replay. Implements docs/architecture.md §3, §7 and the Budget paragraph of §2.1,
and the batches (§2.1, Batches, day and night): an overnight call, or a day job's under
policy.day_batch, stored for the next batch, the rounds the worker sends and checks, and their replies replayed.

Every model call goes through call(), every decision call to Jev through decide() (§3, Decisions), and every call of
the outside reader, a model of another maker that only reads a draft and reports, through outside() (§3, The outside
reader; issue 1197). call() loads a prompt from prompts/, fills
it in, checks the job's ceiling and the day's, sends it (or, with REPLAY_DIR
set, reads a recorded reply), writes the llm_call row whatever came back, and
validates the reply against the caller's pydantic model. The anthropic SDK is
imported only for a live call: it takes seconds to import, and most processes
never make one.
"""

import contextlib
import contextvars
import copy
import datetime as dt
import functools
import statistics
import hashlib
import json
import math
import os
import re
import sqlite3
import string
import sys
import time
import unicodedata
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from jobagent import db, jobs
from jobagent.verify import plain
from jobagent.yamlio import load_yaml  # noqa: F401  llm.load_yaml, as callers name it

if TYPE_CHECKING:                                    # the caller's reply model brings pydantic; the worker's start needn't
    from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = Path(__file__).resolve().parent / "prompts"
PROFILE_PATH = ROOT / "config" / "profile.yaml"     # resolved from the module, never the working directory (§7)
REPLAY_DIR: Path | None = None                      # set: replies come from recordings here, never the API (§3)
RECORD_DIR: Path | None = None                      # set (cli eval --record): live replies are also written here
KEEP_DIR: Path | None = None                        # set (a paid bench run, issue 1300): every reply kept raw, a break included
REHEARSAL = None                                     # set (bench-whole --rehearse, issue 1300): each reply built, none sent
OVERLAY: tuple[dict, ...] | None = None              # set (bench.py, through overlaid): layers over the policy, and no day's ceiling (§2.6, §3, §7)
BENCH_BATCH: dict | None = None                     # set (bench.py, through bench_batched): a bench's calls held for its own batches (issue 1168)
SETTINGS_DB: contextvars.ContextVar[Path | None] = contextvars.ContextVar("settings_db", default=None)
# ^ where the console's settings are read, laid over the file's policy (§7, issue 178): none by default, so a run reads
#   no database it wasn't given; set only through settings_at, per context, so two requests never share it (issue 284)
REQUEST: contextvars.ContextVar[tuple[str, bool] | None] = contextvars.ContextVar("api_request", default=None)
# ^ set by the API's guard on each request (§6, Proof, The routes that call a model; issue 405): the route serving it
#   ("GET /api/x/{id}") and whether that route is on api.MODEL_ROUTES; None outside a request, as for the worker, the
#   CLI and the tests' replayed calls
BUSY_SECONDS = 5                                     # how long reading them waits on a writer
RUN_LINES: dict | None = None                        # a check run's own policy lines (--policy FILE), set by bench.with_policy, recorded in its files (§7)
KEY_ENV = "JOBAGENT_ANTHROPIC_API_KEY"              # the Anthropic key, read only here; decide reads GATEWAY_KEY_ENV (§3, §7)
TIMEOUT = 600                                       # seconds per request (§3)
BASE_URL = "https://api.anthropic.com"              # pinned: never ANTHROPIC_BASE_URL (§3, §7)
HIDDEN_ENV = ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")   # never reach the client, even as a fallback (§3)
CACHE_MARK = "<!-- cache -->"                       # a line ending a prompt's fixed part (§3)

MARK_LINE = re.compile(r"^" + re.escape(CACHE_MARK) + r"$\n?", re.M)
# The leading notes block, for people only; a line that is exactly the mark is never notes (§3).
NOTES = re.compile(r"\A(?!" + re.escape(CACHE_MARK) + r"$)<!--.*?-->\n?", re.S | re.M)
FENCE = re.compile(r"```json[ \t]*\n(.*?)```", re.S)


@dataclass(frozen=True)
class Reply:
    """A validated reply, with what the caller stamps on the rows it writes (§1, §3). `replayed`: a batch's reply this job
    was already given in an earlier run, whose rows may already exist under its call (§2.1, Batches, day and night)."""
    fields: dict
    model: str
    prompt_hash: str
    llm_call_id: int
    replayed: bool = False
    trailing: str = ""                               # the reply's text after its JSON object, kept (issue 1272)


# The brief wording (#133, §3): a `<!-- explained -->` block is the text the full wording sends, a `<!-- brief -->` block its
# brief replacement, each whole lines ending at its `<!-- end explained -->` or `<!-- end brief -->` line. The full wording keeps
# every full block's lines and drops every brief block, so it is the text the prompt sent before it had a brief wording.
BRIEF_BLOCK = re.compile(r"<!-- (explained|brief) -->\n(.*?)<!-- end \1 -->\n", re.S)


def has_brief_wording(body: str) -> bool:
    """Does this prompt body hold a brief wording (#133)?"""
    return any(kind == "brief" for kind, _ in BRIEF_BLOCK.findall(body))


# Earlier wordings of a prompt, kept unchanged for a blind comparison and read by nothing live (issues 1213 and 1233): the
# whole-text writer's three prompts of Dec 12, which are the live three again since issue 1233, and the research brief's
# of Dec 13, which `cli bench-whole --prompts dec13` sends under their live names.
PREVIOUS = PROMPTS / "previous"
_FILES: contextvars.ContextVar[dict] = contextvars.ContextVar("prompt_files", default={})


@contextlib.contextmanager
def prompt_files(files: dict[str, Path]):
    """Within it, `load` reads each named prompt from the file given, its knobs, its logged name and its wordings the
    live prompt's, its hash the file's own (issue 1213; §3). Nests: an inner mapping is laid over the outer."""
    token = _FILES.set({**_FILES.get(), **files})
    try:
        yield
    finally:
        _FILES.reset(token)


def load(prompt_name: str, brief: bool = False) -> tuple[str, str]:
    """(raw file, body without its leading notes block), the body in its full wording, or with `brief` its brief one: each
    `<!-- explained -->` or `<!-- brief -->` block of the other wording removed (#133). An unknown name, `brief` on a prompt
    with no brief wording, or a cache mark with nothing above it, raises ValueError (§3). Inside `prompt_files`, a named
    prompt is read from the file it gives."""
    path = _FILES.get().get(prompt_name) or PROMPTS / f"{prompt_name}.md"
    if not re.fullmatch(r"[a-z_]+", prompt_name) or not path.is_file():
        raise ValueError(f"no prompt {prompt_name!r} in {PROMPTS} (§3)")
    raw = path.read_text(encoding="utf-8")
    body = NOTES.sub("", raw, count=1)
    if brief and not has_brief_wording(body):
        raise ValueError(f"{prompt_name}.md has no brief wording (#133, §3)")
    body = BRIEF_BLOCK.sub(lambda m: m[2] if (m[1] == "brief") == brief else "", body)
    parts = MARK_LINE.split(body)
    if len(parts) > 1 and not parts[0].strip():
        raise ValueError(f"{prompt_name}.md has nothing above its {CACHE_MARK} line (§3)")
    return raw, body


# A label is a lower-case word, `t` or `letter` (write_text.md's answer and letter, issue 1165).
VARIANT = re.compile(r"<!-- variant: ([a-z]+(?: [a-z]+)*) -->\n(.*?)<!-- end variant -->\n", re.S)


def variants(prompt_name: str) -> list[str]:
    """The labels of a prompt's wording variants, in file order; [] for a prompt with one wording (build 7.5). A block
    may name several labels, `<!-- variant: t p -->`, the text two wordings share (issue 744)."""
    return list(dict.fromkeys(label for labels, _ in VARIANT.findall(load(prompt_name)[1]) for label in labels.split()))


def select_variant(body: str, variant: str | None) -> str:
    """The body with only `variant`'s sections kept, each `<!-- variant: x -->` ... `<!-- end variant -->` block that
    doesn't name it removed. A prompt with variants needs one chosen, and one without takes none (build 7.5, §3)."""
    labels = {label for m in VARIANT.findall(body) for label in m[0].split()}
    if (variant is None) != (not labels) or (variant is not None and variant not in labels):
        raise ValueError(f"variant {variant!r}: the prompt's variants are {sorted(labels) or 'none'} (§3)")
    return VARIANT.sub(lambda m: m[2] if variant in m[1].split() else "", body)


def variant_hash(raw: str, variant: str | None, lean: bool = False, brief: bool = False) -> str:
    """A variant's version: the whole file's hash with the label, so each wording of one prompt logs its own (build 7.5);
    a lean call's adds the mark, so a lean vote logs its own too (issue 152); the brief wording's adds `<brief>`, so it
    logs its own too (#133)."""
    base = raw if variant is None else f"{raw}\n<variant {variant}>"
    base = f"{base}\n<lean>" if lean else base
    return prompt_hash(f"{base}\n<brief>" if brief else base)


LEAN = re.compile(r"<!-- (lean|full) -->\n(.*?)<!-- end \1 -->\n", re.S)


def select_lean(body: str, lean: bool) -> str:
    """The body with its `<!-- lean -->` ... `<!-- end lean -->` blocks kept only when `lean`, and its `<!-- full -->` ...
    `<!-- end full -->` blocks only when not; a prompt with neither refuses a lean call (issue 152, §3)."""
    if lean and not LEAN.search(body):
        raise ValueError("a lean call needs a prompt with <!-- lean --> blocks (§3)")
    return LEAN.sub(lambda m: m[2] if (m[1] == "lean") == lean else "", body)


def prompt_hash(raw: str) -> str:
    """The prompt version: it covers the whole file, notes included (§3)."""
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


def input_hash(filled: str) -> str:
    """Everything the model read: the filled prompt, as the replay key sees it
    but without the model, so the candidate block and the ledger behind it are
    covered where prompt_hash covers only the file (§1, §3)."""
    return hashlib.sha256(filled.encode()).hexdigest()[:16]


def fill(body: str, fields: dict) -> list[str]:
    """The body split at its cache mark, each part filled in: one part, or two
    when the mark is there. Splitting first means a field's value can never act
    as a mark. A missing field raises KeyError, one the prompt doesn't name ValueError."""
    parts = MARK_LINE.split(body)
    if len(parts) > 2:
        raise ValueError(f"a prompt has at most one {CACHE_MARK} line (§3)")
    names = {name for part in parts for _, name, _, _ in string.Formatter().parse(part) if name}
    if missing := names - set(fields):
        raise KeyError(f"prompt fields missing: {sorted(missing)}")
    if extra := set(fields) - names:
        raise ValueError(f"fields the prompt doesn't name: {sorted(extra)}")
    return [part.format(**fields) for part in parts]


def content(parts: list[str], ttl: str | None = None, marked: bool = True) -> list[dict]:
    """The user message's blocks: the part above the mark cached, for an hour when
    `ttl` says 1h, otherwise for the API's default five minutes, the rest plain (§3).
    `marked` false sends the same blocks with no cache mark, as a lone triage does (issue 2024)."""
    if len(parts) == 1:
        return [{"type": "text", "text": parts[0]}]
    above, below = parts
    control = {"type": "ephemeral", "ttl": "1h"} if ttl == "1h" else {"type": "ephemeral"}
    blocks = [{"type": "text", "text": above, **({"cache_control": control} if marked else {})}]
    if below.strip():
        blocks.append({"type": "text", "text": below})
    return blocks


_PARSED: dict[str, object] = {}                     # file text -> its parsed YAML; an edit is a new key


def file_policy(path: str | Path | None = None) -> dict:
    """`policy` from config/profile.yaml alone, with no layer over it: what the file says (§7). The parse is reused
    while the text is unchanged; a missing file or block raises."""
    p = Path(path or PROFILE_PATH)
    if not p.is_file():
        raise FileNotFoundError(f"{p} not found: llm.py reads policy from it (§7)")
    text = p.read_text(encoding="utf-8")
    if text not in _PARSED:
        _PARSED.clear()
        _PARSED[text] = load_yaml(text)
    pol = (copy.deepcopy(_PARSED[text]) or {}).get("policy")
    if not isinstance(pol, dict):
        raise ValueError(f"{p} has no policy block (§7)")
    return pol


def policy(path: str | Path | None = None, *, conn: sqlite3.Connection | None = None) -> dict:
    """`policy` from config/profile.yaml, read on every call, so an edit applies
    at once, with the console's settings laid over it (issue 178), then any overlay.
    A missing file or block raises (§7). `conn`, a request's own connection, reads the settings (console_layer)."""
    pol = file_policy(path)
    laid(pol, console_layer() if conn is None else console_layer(conn))    # the Settings page's values, from the database (§6, §7)
    for layer in OVERLAY or ():                      # outermost first: a check run's own lines, then the benchmark's
        laid(pol, layer)
    return pol


def as_layer(values: dict) -> dict:
    """Console settings, {knob: value} with a keyed entry written `block.entry`, as a layer for laid(): a keyed
    entry joins its block, and a null removes the knob or the entry, as in a check run's own lines (§7)."""
    layer: dict = {}
    for knob_, value in values.items():
        block, _, entry = knob_.partition(".")
        if entry:
            layer.setdefault(block, {})[entry] = value
        else:
            layer[block] = value
    return layer


def console_layer(conn: sqlite3.Connection | None = None) -> dict:
    """The console's settings (issue 178, §7) from SETTINGS_DB's `setting` table, read on every call so a change
    applies at the next job or request; {} with no database named (settings_at), none set, or a database not yet
    migrated to it. Opened read-only (db.read_only), so the read never creates or writes the file (issue 293), and
    always mode=ro, never immutable, so it takes SQLite's read lock and sees a whole state while the worker or the API
    writes (issue 358). A `conn` already open on that same file is asked instead: a second connection reads the whole
    schema again, every trigger of the search index in it (issue 1916)."""
    path = SETTINGS_DB.get()
    if path is None or not Path(path).is_file():
        return {}
    asked = "SELECT knob, value FROM setting WHERE user_id = 1"
    try:
        if conn is not None and os.path.samefile(conn.execute("PRAGMA database_list").fetchone()[2] or os.devnull, path):
            rows = conn.execute(asked).fetchall()
        else:
            with contextlib.closing(db.read_only(path, live=True)) as own:
                own.execute(f"PRAGMA busy_timeout = {int(BUSY_SECONDS * 1000)}")
                rows = own.execute(asked).fetchall()
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):                # before migration 34: nothing set yet
            return {}
        raise
    return as_layer({k: json.loads(v) for k, v in rows})


@contextlib.contextmanager
def settings_at(path: str | Path | None):
    """Read the console's settings from `path` while inside, in this context alone: the worker's and the API's own
    database, `--check-policy`'s, and a CLI run's `--db` (§7, issue 284). None reads none."""
    token = SETTINGS_DB.set(Path(path) if path is not None else None)
    try:
        yield
    finally:
        SETTINGS_DB.reset(token)


class InRequest(RuntimeError):
    """A model call made inside an API request by a route not on api.MODEL_ROUTES (§6, issue 405)."""


@contextlib.contextmanager
def in_request(route: str, allowed: bool):
    """Mark this context as serving `route`, a model call allowed in it only when `allowed` (§6, issue 405)."""
    token = REQUEST.set((route, allowed))
    try:
        yield
    finally:
        REQUEST.reset(token)


def refuse_in_request(prompt_name: str) -> None:
    """Inside a request whose route isn't on api.MODEL_ROUTES, raise InRequest: before any request goes out and before
    any row is written (§6, issue 405). A route queues a job the worker runs; one that calls a model itself fails its
    own tests until it is listed."""
    mark = REQUEST.get()
    if mark is not None and not mark[1]:
        raise InRequest(f"{mark[0]} would call the model ({prompt_name}) inside the API's own process, and it isn't on "
                        "api.MODEL_ROUTES (docs/architecture.md §6): queue a job the worker runs, or list the route")


def laid(pol: dict, layer: dict) -> dict:
    """`layer` over `pol`, in place: a keyed block gains its entries, any other knob is replaced, and a null
    removes the knob, or within a keyed block the entry (§7, a check run's own lines)."""
    for key, value in layer.items():
        if value is None:
            pol.pop(key, None)
        elif isinstance(value, dict):
            block = {**(pol.get(key) if isinstance(pol.get(key), dict) else {}), **value}
            pol[key] = {name: entry for name, entry in block.items() if entry is not None}
        else:
            pol[key] = value
    return pol


@contextlib.contextmanager
def overlaid(overlay: dict):
    """A benchmark's models, efforts and knobs over the policy, and the day's ceiling
    skipped, its rows going to its own scratch database. So no agent passes a model (§2.6, §3).
    Overlays nest: an inner one is laid over the outer, so a check run's own lines (`--policy FILE`, §7)
    stay under every overlay the run makes inside them."""
    global OVERLAY
    previous, OVERLAY = OVERLAY, (*(OVERLAY or ()), overlay)
    try:
        yield
    finally:
        OVERLAY = previous


class BenchPending(BaseException):
    """Raised by call for a bench's request held for the bench's next batch (`bench_batched`, issue 1168; §2.6, The
    whole-text writer): the bench runs its items again from their start once the batch ends, each answered request
    replayed. A BaseException, as jobs.AwaitBatch is, so no reader's `except Exception` takes it for a failed call."""

    def __init__(self, key: str):
        super().__init__(key)
        self.key = key


class BenchBatchFailed(RuntimeError):
    """A bench's held request that its batch answered with an error, or never answered: a failed call, decided nothing."""

    def __init__(self, outcome: str):
        super().__init__(f"the batch answered this request {outcome}")
        self.reason = f"batch_{outcome}"


@contextlib.contextmanager
def bench_batched(prompts=None):
    """A bench's calls of `prompts` held for its own batches at the Batches API's price (issue 1168, `cli bench-whole
    --batch`): a call with no job and no answer yet is kept in `pending` with its request and raises BenchPending; once
    its batch ended (`bench_result`), the same request returns its answer with no new row, its row's id added to
    `used` so the bench counts it among the text's calls. Only bench.py sets it; the
    night's batches (§2.1) are the worker's and never mixed with it.
    With no `prompts`, a bench of whole jobs (issue 2071, `cli bench-tailor --batch`): every Claude call is held, a
    job's own included, each under its job, its request and its place among the job's same requests (`_held_key`), so a
    job run again from its start is given the replies it had, and Jev's decisions, made at once, are kept in `decisions`
    by the same key, so no round asks them again."""
    global BENCH_BATCH
    previous, BENCH_BATCH = BENCH_BATCH, {"prompts": None if prompts is None else set(prompts), "pending": {}, "answers": {},
                                          "used": [], "decisions": {}}
    try:
        yield BENCH_BATCH
    finally:
        BENCH_BATCH = previous


def _held_key(job_id: int | None, key: str, seq: int) -> str:
    """A held request's key, the custom_id its batch carries: the request's own, and for a job's (issue 2071) its job and
    its place among the job's same requests, so two postings never share a reply nor two votes one."""
    return key if job_id is None else f"j{job_id}-{key}-{seq}"


def bench_result(conn: sqlite3.Connection, pol: dict, key: str, batch_id: int, result) -> None:
    """One result of a bench's batch (`bench_batched`): its llm_call row as the night's results write it, tokens and cost
    at BATCH_PRICE_FACTOR, and its answer kept for the request's next ask; an errored, expired or canceled one kept as a
    failure (`BenchBatchFailed`), an errored one with its row and no tokens."""
    held = BENCH_BATCH
    req = held["pending"][key]
    call_id, got = _result_row(conn, pol, {**req["row"], "block": None, "params": json.dumps(req["params"])}, batch_id,
                               result)
    keep_reply("batch", req["row"]["prompt"], req["row"]["model"], req.get("filled"),   # replies/ (issue 1300)
               got if got is not None else {"model": req["row"]["model"], "error": {"kind": f"batch_{result.type}"}},
               req["row"].get("effort"), req["row"].get("thinking"))
    held["answers"][key] = ({"reply": got, "llm_call_id": call_id} if got is not None
                            else {"failed": getattr(result, "type", None) or "errored"})


@contextlib.contextmanager
def briefed(prompts):
    """These prompts send their brief wording for the run, whatever policy.brief says: a check's --brief (#133, §3)."""
    global BRIEF_RUN
    unknown = sorted(set(prompts) - set(BRIEF_PROMPTS))
    if unknown:
        raise ValueError(f"no brief wording for {', '.join(unknown)} (#133, §3)")
    previous, BRIEF_RUN = BRIEF_RUN, BRIEF_RUN | frozenset(prompts)
    try:
        yield
    finally:
        BRIEF_RUN = previous


def brief_wanted(prompt_name: str, pol: dict | None = None) -> bool:
    """Is this prompt's brief wording asked for: named in policy.brief, or by the run's --brief (#133, §3, §7)?"""
    if prompt_name in BRIEF_RUN:
        return True
    pol = policy() if pol is None else pol
    listed = pol.get("brief")
    return isinstance(listed, list) and prompt_name in listed


def _models_in(annotation) -> list:
    """The pydantic models a field's type holds: itself, a list's items, a union's members."""
    import typing
    if isinstance(annotation, type):
        from pydantic import BaseModel
        return [annotation] if issubclass(annotation, BaseModel) else []
    return [m for arg in typing.get_args(annotation) for m in _models_in(arg)]


def brief_fields(reply: "type[BaseModel]", path: str = "") -> list[str]:
    """Every field a reply model and the models inside it name in their BRIEF class attribute, as dotted paths: what the
    brief wording leaves out, each an explanation written after its answer that code doesn't read (#133)."""
    own = [f"{path}{name}" for name in getattr(reply, "BRIEF", ())]
    for name, info in reply.model_fields.items():
        if name not in getattr(reply, "BRIEF", ()):
            for inner in dict.fromkeys(_models_in(info.annotation)):
                own += brief_fields(inner, f"{path}{name}.")
    return own


def _briefed(annotation):
    """A field's type with each model in it replaced by its brief model."""
    import typing
    if isinstance(annotation, type):
        return brief_model(annotation) if _models_in(annotation) else annotation
    origin, args = typing.get_origin(annotation), typing.get_args(annotation)
    if not args or not any(_models_in(a) for a in args):
        return annotation
    new = tuple(_briefed(a) for a in args)
    if origin is list:
        return list[new[0]]
    return functools.reduce(lambda a, b: a | b, new)   # a union, the only other shape these replies use


@functools.cache
def brief_model(reply: "type[BaseModel]") -> "type[BaseModel]":
    """The reply model without its brief fields, its own and its inner models', every other field as it was: what the
    brief wording's reply is validated against, and the schema a structured prompt sends with it (#133, §3)."""
    from pydantic import create_model
    if not brief_fields(reply):
        return reply
    drop = set(getattr(reply, "BRIEF", ()))
    fields = {name: (_briefed(info.annotation), copy.copy(info)) for name, info in reply.model_fields.items() if name not in drop}
    return create_model(f"Brief{reply.__name__}", __config__=reply.model_config, __doc__=reply.__doc__,
                        __module__=reply.__module__, **fields)


def brief_on(prompt_name: str, reply: "type[BaseModel]", pol: dict | None = None) -> bool:
    """Does this call send the brief wording: asked for, and its reply has something to leave out? A reply with nothing to
    drop (the typed review's answers, which reason before they answer) sends the full wording (#133, §3)."""
    return brief_wanted(prompt_name, pol) and bool(brief_fields(reply))


def run_lines(path: str | Path) -> dict:
    """A check run's own policy lines (`--policy FILE`, §7, or the mapping itself in braces, issue 2071): a YAML mapping in the profile's own shape, each key a §7
    knob, a keyed block's value a mapping, and a null removing a knob or an entry for the run. Raises ValueError naming
    every wrong line, and FileNotFoundError for a missing file. Their values are checked over the policy by the
    caller (`knob_errors`), as the profile's are."""
    if str(path).lstrip().startswith("{"):           # the lines themselves, a flow mapping: a run asked for with no file (issue 2071)
        p, text = "{...}", str(path)
    else:
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(f"--policy {p}: no such file")
        text = p.read_text(encoding="utf-8")
    lines = load_yaml(text)
    if not isinstance(lines, dict) or not lines:
        raise ValueError(f"--policy {p}: not a mapping of policy lines, as under policy: in the profile")
    errors = []
    for key, value in lines.items():
        if key not in KNOBS and key not in OPTIONAL:
            errors.append(f"{key} (not a §7 knob)")
        elif (KNOBS.get(key) or OPTIONAL.get(key)) is dict and value is not None and not isinstance(value, dict):
            errors.append(f"{key} ({type(value).__name__}, not a mapping of entries)")
    if errors:
        raise ValueError(f"--policy {p}: " + "; ".join(errors))
    return lines


def lines_text(lines: dict) -> str:
    """The lines as one printed line, each `key: value` or `key.entry: value`, null where one is removed (§7)."""
    said = []
    for key, value in lines.items():
        entries = value.items() if isinstance(value, dict) else [(None, value)]
        for name, entry in entries:
            said.append(f"{key}{'' if name is None else f'.{name}'}: {'null' if entry is None else entry}")
    return ", ".join(said)


def knob(pol: dict, key: str, name: str):
    """policy[key][name], or KeyError naming what is missing. No defaults (§7)."""
    try:
        return pol[key][name]
    except (KeyError, TypeError):
        raise KeyError(f"policy.{key} has no entry for {name!r} (§7)") from None


# Every key of the §7 policy block, with the type of its starting value, and
# the type of each entry of the six keyed by name; §10 checks both against
# the document. A type is exact: true is never an int, and 1 never a bool;
# NUMBER is an int or a float, for the knobs §7 says take any number.
NUMBER = (int, float)
WORD_OR_INT = (str, int)                             # a knob that is a word or an int, never a bool: review_votes (issue 135)
KNOBS = {"max_applications_per_company": int, "second_must_differ_by_variant": bool,
         "reapply_cooldown_days": int, "submit_mode_default": str, "max_tailor_escalations": int,
         "empty_streak_alarm": int, "yoe_flag_threshold": int,
         "discover_iterations": int, "apply_actions": int, "tailor_passes": int, "review_in_tailor": bool, "page_read": str, "rewrites": bool,
         "token_ceiling": dict, "models": dict, "max_tokens": dict, "effort": dict, "cache_ttl": dict,
         "daily_cost_ceiling": NUMBER, "console_overdraft": NUMBER, "prices": dict}
ENTRIES = {"token_ceiling": int, "models": str, "max_tokens": int, "prices": dict, "effort": str, "cache_ttl": str}
# The §7 knobs that may be absent, each checked at start when present (§2.1, §7): absent,
# nothing runs overnight, and the poller is not paused.
OPTIONAL = {"nightly_budget": NUMBER, "overnight_start": int, "poller_paused": bool, "thinking": dict, "review_engine": str,
            "review_reading": str, "requirement_escalation": bool, "requirement_core_votes": int, "tailor_mode": str,
            "tailor_select": str, "answer_skip_companies": list, "batch": bool, "day_batch": bool, "batch_wait": int, "batch_cutoff": int,
            "evidence_check": bool, "poll_triage": bool, "requirement_lines_mode": str, "review_votes": WORD_OR_INT,
            "add_triage": str, "brief": list, "night_poller": bool, "fixes_mode": str, "voice_threshold": NUMBER,
            "voice_reader_threshold": NUMBER, "voice_rules_threshold": NUMBER, "draft_reader_threshold": NUMBER, "by_hand_companies": list, "tailors_per_minute": int,
            "jev_before_triage": bool, "credit_amount": NUMBER, "credit_since": str, "jev_gate": dict,
            "jev_fields": str, "answers_optional": str, "answers_extra": str, "research_days": int,
            "supported_threshold": NUMBER, "letter_plan": str, "letter_claim_place": str, "letter_reads": str,
            "letter_plan_check": str, "triage_per_company": int, "draft_on_land": str, "review_on_land": str,
            "title_read": str, "jev_unsure_per_night": int, "plan_spares": bool, "plan_from": str}
ENGINES = ("v1", "v2", "typed")                      # policy.review_engine: absent is v1 (§2.6, §7; typed from build 7.6)
READINGS = ("plain", "cautious", "hopeful")          # policy.review_reading, the v2 score its verdict reads: absent is plain (§2.6, §7)
# The v2 review's prompts (build 7.3): their models and max_tokens entries are required only where they can run,
# with policy.review_engine v2, or when a v2 suite or calibration run starts (v2_entry_errors), never otherwise (§7).
V2_PROMPTS = ("review_requirements", "review_traits", "review_consistency", "item_outcome", "item_clear",
              "item_ownership", "item_doubt", "review_fixes")
# Requirement extraction's prompts (build 7.5): like the v2 review's, their models and max_tokens entries are required
# only where extraction runs (extract_entry_errors); with none of them present the review reads the list it has (§2.6, §7).
EXTRACT_PROMPTS = ("requirement_lines", "requirement_lines_check", "requirement_items", "requirement_core_check",
                   "requirement_split")
# The typed review's own prompts (build 7.6): their entries are required only with engine typed (typed_entry_errors).
TYPED_PROMPTS = ("review_soft",)
# The tailor's facts mode (Robin, Nov 9): its prompt's entries are required only with policy.tailor_mode facts, or when a
# bench run asks for that mode (facts_entry_errors), so a profile that never runs it needs no line for it (§2.6, §7).
FACTS_PROMPTS = ("tailor_facts",)
# The bank mode's plan (Robin, Nov 10): its prompt's entries are required only with policy.tailor_select plan, or when a bench
# run asks for it (plan_entry_errors); tailor_resume.md stays byte for byte as live runs it (the check of c680a21).
PLAN_PROMPTS = ("tailor_plan",)
# The form questions' writer (Robin, Nov 12): its entries are required only where it drafts; the tailor_answer job checks
# them right before its call (answer_entry_errors), so a profile without them still starts and its forms are still read.
# voice_edit, the edit pass on its drafts (issue 351), likewise: checked right before the second reading (voice_entry_errors).
ANSWER_PROMPTS = ("tailor_answer", "voice_edit")
# answer_lacks, the gate's one extraction call (issue 709): checked right before its call (questions.lacks_entry_errors),
# and made only where both lines are there, since it decides nothing.
LACKS_PROMPTS = ("answer_lacks",)
# The description read before triage (issue 1694, §2.4): its models and max_tokens entries are required only where it runs,
# with policy.title_read report or decide, when the triage lane starts (title_read_errors, issue 1695; §7).
POSTING_READ_PROMPTS = ("posting_read",)
# Company research's notes call (issue 710): its models and max_tokens entries are required only where it runs, when the
# notes are made (research.entry_errors), never at the worker's start (§2.6, The form questions: company research; §7).
RESEARCH_PROMPTS = ("company_notes",)
# The mindset letter writer's three reads (issue 846, Fable's design of Dec 2, 7.2): their models and max_tokens entries are
# required only where they run, `cli bench-mindset` before it asks (mindset_entry_errors), never at the worker's start.
MINDSET_PROMPTS = ("letter_mindset", "letter_judgment", "letter_mindset_judgment")
# The form read (issue 971, Fable's CHANGES of Dec 6, 2.1): one call a form before wording m, under policy.answer_writer
# mindset. It runs on letter_mindset's model and effort (Robin's choice 5 of Dec 6, reversible): RUNS_AS names the prompt
# whose lines under models, max_tokens, effort, cache_ttl and thinking a call of it reads, so it has none of its own, and
# letter_mindset's are required where it runs (answer_entry_errors), never at the worker's start.
FORM_READ_PROMPTS = ("form_read",)
# The writer's three-way test (issue 1329, docs/writer/dec17/): the choice, the split writer, the new wording in one call
# and the letter's revise call, sent by `cli bench-whole` round 5d alone, never live. Each runs on write_text's lines
# under models, max_tokens, effort, cache_ttl and thinking, so it has none of its own, and the bench lays its thinking,
# effort and max_tokens over write_text's for the run; its reader, read_letter, is an outside prompt (OUTSIDE_PROMPTS).
DEC17_PROMPTS = ("select_text", "write_text_split", "write_text_onecall", "revise_letter")
RUNS_AS = {"form_read": "letter_mindset", **{p: "write_text" for p in DEC17_PROMPTS}}
# The mindset letter's writer (issue 972, Fable's revision 2 of Dec 6, letter_write.md): under policy.letter_writer
# mindset a form's cover letter is written from the judgment's plan. Its lines, and those of the reads in force, are
# required where it runs (letter_entry_errors), never at the worker's start.
LETTER_WRITE_PROMPTS = ("letter_write",)
# The whole-text writer's cold reader (issue 1164, Fable's design of Dec 7, docs/writer/DESIGN.md section 5): its models,
# max_tokens and effort lines are required only where it runs, `cli bench-read` before it reads anything
# (writer_entry_errors), never at the worker's start, as the letter writer's are; and its writer, pass 1 (issue 1165,
# DESIGN.md section 4), write_text, two wordings, answer and letter, its lines required where it runs in the same way;
# and its mend pass (issue 1166, DESIGN.md section 6), mend_text, the same. Since issue 1273 read_text is the reviewer on
# the outside model, sent by `outside`: its lines are the outside model's, models.read_outside with its price and
# max_tokens.read_outside (REVIEW_LINE), and it takes no effort line.
WRITER_PROMPTS = ("read_text", "write_text", "mend_text")
# policy.answer_writer and policy.letter_writer's value for the whole-text writer (issue 1167, DESIGN.md §18): letter_writer
# whole is refused at start unless answer_writer is whole too, since the first call of a form divides his material
# between the letter and the answers. tailor.letter_writer_errors refuses it in the same words where it runs.
WHOLE = "whole"
LETTER_READS = ("two", "one")                        # policy.letter_reads: absent is two; one is the one-call reading (§7)
PLAN_FROMS = ("extractor", "triage")                  # policy.plan_from: absent is extractor, today's (§2.6, §7; issue 2071)
PLAN_CHECKS = ("report", "stop")                     # policy.letter_plan_check: absent is report, Jev's marks stop nothing (§7;
#                                                     issue 897); stop, a mark stops the letter once the writer's third build reads it
VOICE_THRESHOLD = 6                                  # policy.voice_threshold absent: until the blind test's labels set it (§4, §7)
VOICE_READER_THRESHOLD = 0.8                         # policy.voice_reader_threshold absent: Jev's "an AI assistant" that sends (§7)
VOICE_RULES_THRESHOLD = 0.8                          # policy.voice_rules_threshold absent: a jev_rules.md yes that fails (§4, §7; issue 707)
DRAFT_READER_THRESHOLD = 0.8                         # policy.draft_reader_threshold absent: a jev_draft.md yes that flags (§2.6, §7; issue 712)
TRIAGE_PER_COMPANY = 5                               # policy.triage_per_company absent: a company's triages a night (§2.4; issue 1028)
UNSURE_PER_NIGHT = 25                                # policy.jev_unsure_per_night absent: a night's unsure postings (§2.4, §7; issue 1688)
RESEARCH_DAYS = 30                                   # policy.research_days absent: a company's research reused this long (§7; issue 710)
SUPPORTED_THRESHOLD = 0.8                            # policy.supported_threshold absent: jev_supported's "supported" that keeps (§7)
JEV_MODEL = "typesafe-ai/jev-1.14.0"                 # the pinned Jev the second reader asks (§3, Decisions; §12; issue 351)
TAILOR_MODES = ("bank", "facts")                     # policy.tailor_mode: absent is bank (§2.6, §7)
TAILOR_SELECTS = ("variant", "plan", "version")      # policy.tailor_select: absent is variant, today's (§2.6, §7; Robin, Nov 10;
                                                     # version, the posting's version as it stands, issue 383)
# What the typed engine calls (§2.6, The review, typed): its own prompt, four of v2's, and requirement extraction's,
# since it reads each item's type; every one's models and max_tokens entries are required with engine typed.
TYPED_CALLS = ("review_requirements", "review_soft", "review_consistency", "item_clear", "review_fixes")
# Prompts dropped from §3 whose lines a profile may still hold until Robin deletes them: nothing reads requirement_list's
# (§7, build 7.6); read_outside's are read as the reviewer's model and max_tokens, REVIEW_LINE (issue 1273).
RETIRED_PROMPTS = ("requirement_list", "read_outside")
# The prompts with a brief wording (#133, §3): their replies leave out every explanation written after its answer that code
# doesn't read. policy.brief names those that send it; absent or empty, every prompt sends its full wording (§7).
BRIEF_PROMPTS = ("triage", "evidence_check", "tailor_plan", "requirement_lines", "requirement_lines_check",
                "review_requirements", "review_traits", "review_consistency", "item_outcome", "item_clear",
                "item_ownership", "item_doubt")
BRIEF_RUN: frozenset = frozenset()                    # set (a check's --brief, through briefed): brief for that run alone (#133)
CORE_VOTES = (1, 3)                                  # policy.requirement_core_votes: absent is 1 (§2.6, §7)
LINES_MODES = ("full", "lean")                       # policy.requirement_lines_mode: absent is full (§2.6, §7; issue 152)
REVIEW_VOTES = ("adaptive", 3)                       # policy.review_votes: absent is 3 (§2.6, §7; issue 135)
FIXES_MODES = ("ask", "auto")                        # policy.fixes_mode, when the review writes its fixes: absent is ask (§2.6, §7; issue 300)
DRAFT_ON_LAND = ("read", "draft")                    # policy.draft_on_land, a landed page's form job: absent is read (§2.6, §7; issue 1125)
REVIEW_ON_LAND = ("ask", "always")                   # policy.review_on_land, a landed page's review: absent is ask (§2.1, §2.6, §7; issue 2019)
TAILORS_PER_MINUTE = 5                               # policy.tailors_per_minute absent: the console's tailors a minute (§5, §7; issue 538)
ADD_TRIAGES = ("now", "tonight", "never")           # policy.add_triage, what a one-click Add does about triage: absent is tonight (§5, §7; issue 178)
EFFORTS = ("low", "medium", "high", "xhigh", "max")  # output_config.effort's levels; a prompt may have no entry (§3, §7)
THINKING = ("adaptive", "between_tools")             # a prompt's pinned thinking mode; no entry sends none, the model's default (§3, §7)
BETWEEN_TOOLS_EFFORTS = ("low", "medium", "high")    # between_tools is accepted only at an effort of high or below (§3, §7)
BETWEEN_TOOLS_MODELS = ("claude-sonnet-5-5",)       # and only on Sonnet 5.5: Opus 5.5 and Haiku 5.5 answer it with a 400 (§3, §7)
# The prompts whose reply comes back through structured outputs: the request carries
# the reply model's JSON schema in output_config.format (§3). The review's, from 7.1.
STRUCTURED = frozenset({"posting_requirements", *V2_PROMPTS, *EXTRACT_PROMPTS, *TYPED_PROMPTS})
# recruiter_review left structured outputs on 2026-11-07: its schema compiled to a grammar the API refuses as too large
# (a 400 on every call). Its reply is parsed and validated in code, asked again once, as before 7.1; its schema's hash is
# still logged on each call, so a change to the reply model still shows (§1, §3).
HASHED = STRUCTURED | {"recruiter_review"}
CACHE_TTLS = ("5m", "1h")                            # a prompt's cached block; no entry is the API's default, 5m (§3, §7)
CACHE_1H_FACTOR = 2                                  # a 1-hour cache write costs 2x base input: published, never a knob (§3, §7)
PAGE_READ_MODES = ("report", "gate", "skip")         # what the page read may do to a page (§2.6, §7)
PRICE_KEYS = ("input", "output", "cache_write", "cache_read")   # dollars per million tokens (§7)
BATCH_PRICE_FACTOR = 0.5                            # the Batches API bills half: published, never a knob (§7)
_ABSENT = object()


def _typed(value, kind) -> bool:
    """An exact type check, or for NUMBER an int or a float, never a bool (§2.1)."""
    if kind is NUMBER:
        return type(value) in NUMBER
    if kind is WORD_OR_INT:
        return type(value) in WORD_OR_INT
    return type(value) is kind


def credit_date(text: str) -> "dt.date | None":
    """policy.credit_since read as the day the credit was entered, or None unless it is written exactly YYYY-MM-DD
    (issue 459, §7)."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return None
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        return None


def knob_errors(pol: dict) -> list[str]:
    """Every §7 knob absent from `pol` or of the wrong type: a key of KNOBS, a
    token_ceiling entry for a §2.1 kind, or a models or max_tokens entry for a
    prompt file (§2.1, §7)."""
    def check(name, value, kind):
        if value is _ABSENT:
            errors.append(f"{name} (missing)")
        elif not _typed(value, kind):
            errors.append(f"{name} ({type(value).__name__}, not {'number' if kind is NUMBER else 'a word or an int' if kind is WORD_OR_INT else kind.__name__})")

    errors = []
    for key, kind in KNOBS.items():
        check(key, pol.get(key, _ABSENT), kind)
    prompts = sorted(p.stem for p in PROMPTS.glob("*.md") if p.stem not in DECISION_PROMPTS)   # Jev's take no entry (§3, Decisions)
    only_where_run = (*OUTSIDE_PROMPTS, *V2_PROMPTS, *EXTRACT_PROMPTS, *TYPED_PROMPTS, *FACTS_PROMPTS, *PLAN_PROMPTS, *ANSWER_PROMPTS,
                      *LACKS_PROMPTS, *RESEARCH_PROMPTS, *MINDSET_PROMPTS, *FORM_READ_PROMPTS, *LETTER_WRITE_PROMPTS,
                      *WRITER_PROMPTS, *DEC17_PROMPTS, *POSTING_READ_PROMPTS)
    always = [n for n in prompts if n not in only_where_run]   # the v2, extraction, typed, facts, plan, answer, lacks, research and mindset ones only where they run (§7)
    ceilings = [k for k in jobs.KINDS if k not in jobs.CEILING_OPTIONAL]   # a no-call kind's may be absent (issue 710)
    for key, names in (("token_ceiling", ceilings), ("models", always), ("max_tokens", always)):
        if isinstance(entries := pol.get(key), dict):  # otherwise reported above
            for n in names:
                check(f"{key}.{n}", entries.get(n, _ABSENT), ENTRIES[key])
    if isinstance(entries := pol.get("token_ceiling"), dict):   # present though not required: still of its type
        for n in jobs.CEILING_OPTIONAL:
            if n in entries and not _typed(entries[n], int):
                check(f"token_ceiling.{n}", entries[n], int)
    for key in ("models", "max_tokens"):             # present though not required: still of its type
        if isinstance(entries := pol.get(key), dict):
            for n in only_where_run:
                if n in entries and not _typed(entries[n], ENTRIES[key]):
                    check(f"{key}.{n}", entries[n], ENTRIES[key])
    errors += outside_reader_errors(pol)             # absent is off; report needs its model, price and max_tokens (issue 1197)
    engine = pol.get("review_engine", _ABSENT)
    if engine is not _ABSENT and _typed(engine, str) and engine not in ENGINES:
        errors.append(f"review_engine ({engine!r}, not one of {', '.join(ENGINES)})")
    reading = pol.get("review_reading", _ABSENT)
    if reading is not _ABSENT and _typed(reading, str) and reading not in READINGS:
        errors.append(f"review_reading ({reading!r}, not one of {', '.join(READINGS)})")
    mode = pol.get("tailor_mode", _ABSENT)
    if mode is not _ABSENT and _typed(mode, str) and mode not in TAILOR_MODES:
        errors.append(f"tailor_mode ({mode!r}, not one of {', '.join(TAILOR_MODES)})")
    elif mode == "facts":
        errors += facts_entry_errors(pol)
    select = pol.get("tailor_select", _ABSENT)
    if select is not _ABSENT and _typed(select, str) and select not in TAILOR_SELECTS:
        errors.append(f"tailor_select ({select!r}, not one of {', '.join(TAILOR_SELECTS)})")
    elif select in ("plan", "version"):              # a version page that fails a layer runs the plan route (issue 383)
        errors += plan_entry_errors(pol)
    plan_from_ = pol.get("plan_from", _ABSENT)
    if plan_from_ is not _ABSENT and _typed(plan_from_, str) and plan_from_ not in PLAN_FROMS:
        errors.append(f"plan_from ({plan_from_!r}, not one of {', '.join(PLAN_FROMS)})")
    votes = pol.get("requirement_core_votes", _ABSENT)
    if votes is not _ABSENT and _typed(votes, int) and votes not in CORE_VOTES:
        errors.append(f"requirement_core_votes ({votes!r}, not one of 1, 3)")
    lines_mode = pol.get("requirement_lines_mode", _ABSENT)
    if lines_mode is not _ABSENT and _typed(lines_mode, str) and lines_mode not in LINES_MODES:
        errors.append(f"requirement_lines_mode ({lines_mode!r}, not one of {', '.join(LINES_MODES)})")
    review_votes_ = pol.get("review_votes", _ABSENT)
    if review_votes_ is not _ABSENT and _typed(review_votes_, WORD_OR_INT) and review_votes_ not in REVIEW_VOTES:
        errors.append(f"review_votes ({review_votes_!r}, not adaptive or 3)")
    fixes = pol.get("fixes_mode", _ABSENT)
    if fixes is not _ABSENT and _typed(fixes, str) and fixes not in FIXES_MODES:
        errors.append(f"fixes_mode ({fixes!r}, not one of {', '.join(FIXES_MODES)})")
    on_land = pol.get("draft_on_land", _ABSENT)     # a landed page reads its form, or drafts it too (issue 1125)
    if on_land is not _ABSENT and _typed(on_land, str) and on_land not in DRAFT_ON_LAND:
        errors.append(f"draft_on_land ({on_land!r}, not one of {', '.join(DRAFT_ON_LAND)})")
    reviewing = pol.get("review_on_land", _ABSENT)  # a landed page is reviewed, or waits for his Review (issue 2019)
    if reviewing is not _ABSENT and _typed(reviewing, str) and reviewing not in REVIEW_ON_LAND:
        errors.append(f"review_on_land ({reviewing!r}, not one of {', '.join(REVIEW_ON_LAND)})")
    reads = pol.get("letter_reads", _ABSENT)
    if reads is not _ABSENT and _typed(reads, str) and reads not in LETTER_READS:
        errors.append(f"letter_reads ({reads!r}, not one of {', '.join(LETTER_READS)})")
    plan_check = pol.get("letter_plan_check", _ABSENT)
    if plan_check is not _ABSENT and _typed(plan_check, str) and plan_check not in PLAN_CHECKS:
        errors.append(f"letter_plan_check ({plan_check!r}, not one of {', '.join(PLAN_CHECKS)})")
    if pol.get("letter_writer") == WHOLE and pol.get("answer_writer") != WHOLE:   # the first call of a form divides
        errors.append(f"letter_writer ({WHOLE!r}, only while answer_writer is {WHOLE})")   # his material (issue 1167)
    add = pol.get("add_triage", _ABSENT)
    if add is not _ABSENT and _typed(add, str) and add not in ADD_TRIAGES:
        errors.append(f"add_triage ({add!r}, not one of {', '.join(ADD_TRIAGES)})")
    if engine == "v2":
        errors += v2_entry_errors(pol)
    if engine == "typed":
        errors += [e for e in typed_entry_errors(pol) if e not in errors]
    if extraction_on(pol):                           # some extraction line present: every one it needs is
        errors += extract_entry_errors(pol)
    models, prices = pol.get("models"), pol.get("prices")
    if isinstance(models, dict) and isinstance(prices, dict):   # a price for every model a prompt runs on
        for model in sorted({m for m in models.values() if isinstance(m, str)}):
            entry = prices.get(model, _ABSENT)
            check(f"prices.{model}", entry, dict)
            if isinstance(entry, dict):
                for k in PRICE_KEYS:
                    check(f"prices.{model}.{k}", entry.get(k, _ABSENT), NUMBER)
    optional = pol.get("effort")
    if isinstance(optional, dict):                   # a prompt with no entry sends none; an entry must be right
        for name, value in optional.items():
            if name not in prompts:
                errors.append(f"effort.{name} (no such prompt)")
            elif value not in EFFORTS:
                errors.append(f"effort.{name} ({value!r}, not one of {', '.join(EFFORTS)})")
    optional = pol.get("cache_ttl")
    if isinstance(optional, dict):                   # a prompt with no mark caches nothing, so its entry could only mislead
        for name, value in optional.items():
            if name not in prompts:
                errors.append(f"cache_ttl.{name} (no such prompt)")
            elif value not in CACHE_TTLS:
                errors.append(f"cache_ttl.{name} ({value!r}, not one of {', '.join(CACHE_TTLS)})")
            elif not MARK_LINE.search((PROMPTS / f"{name}.md").read_text(encoding="utf-8")):
                errors.append(f"cache_ttl.{name} ({name}.md has no {CACHE_MARK} line, so nothing is cached)")
    optional = pol.get("thinking")
    if isinstance(optional, dict):                   # absent is the model's default; an entry is pinned (§3, §7)
        efforts = pol.get("effort") if isinstance(pol.get("effort"), dict) else {}
        models = pol.get("models") if isinstance(pol.get("models"), dict) else {}
        for name, value in optional.items():
            if name not in prompts:
                errors.append(f"thinking.{name} (no such prompt)")
            elif value not in THINKING:
                errors.append(f"thinking.{name} ({value!r}, not one of {', '.join(THINKING)})")
            elif value == "between_tools" and efforts.get(name) not in BETWEEN_TOOLS_EFFORTS:
                errors.append(f"thinking.{name} (between_tools needs an effort entry of {', '.join(BETWEEN_TOOLS_EFFORTS)})")
            elif value == "between_tools" and _typed(models.get(name), str) and models[name] not in BETWEEN_TOOLS_MODELS:
                errors.append(f"thinking.{name} (between_tools runs only on {', '.join(BETWEEN_TOOLS_MODELS)}, "
                              f"and {name} runs on {models[name]})")
    if isinstance(pol.get("page_read"), str) and pol["page_read"] not in PAGE_READ_MODES:
        errors.append(f"page_read ({pol['page_read']!r}, not one of {', '.join(PAGE_READ_MODES)})")
    overdraft = pol.get("console_overdraft")
    if _typed(overdraft, NUMBER) and not overdraft >= 0:
        errors.append(f"console_overdraft ({overdraft}, not 0 or more)")
    for key, kind in OPTIONAL.items():               # absent is allowed; present must be right (§7)
        if key in pol:
            check(key, pol[key], kind)
    brief = pol.get("brief")
    if isinstance(brief, list):
        for name in brief:
            if name not in BRIEF_PROMPTS:
                errors.append(f"brief ({name!r}, not a prompt with a brief wording: {', '.join(BRIEF_PROMPTS)})")
    skips = pol.get("answer_skip_companies")
    if isinstance(skips, list) and not all(_typed(n, str) and n.strip() for n in skips):
        errors.append("answer_skip_companies (a list of company names)")
    by_hand_listed = pol.get("by_hand_companies")
    if isinstance(by_hand_listed, list) and not all(_typed(n, str) and n.strip() for n in by_hand_listed):
        errors.append("by_hand_companies (a list of company names)")
    from jobagent import gate                        # gate imports llm: here, on use
    errors += gate.policy_errors(pol)                # policy.jev_gate, a description block's mode (issue 551)
    errors += gate.title_read_errors(pol)            # policy.title_read: off, report or decide (issue 1688)
    from jobagent import fields                      # policy.jev_fields: off, report or decide (issues 554, 1798)
    errors += fields.policy_errors(pol)
    from jobagent import questions                   # policy.answers_optional and answers_extra (issue 709)
    errors += questions.policy_errors(pol)
    errors += questions.letter_policy_errors(pol)   # policy.letter_plan and letter_claim_place (issue 743)
    per_minute = pol.get("tailors_per_minute")
    if _typed(per_minute, int) and not per_minute >= 0:
        errors.append(f"tailors_per_minute ({per_minute}, not 0 or more)")
    days, supported_at = pol.get("research_days"), pol.get("supported_threshold")   # company research (issue 710)
    if _typed(days, int) and not days >= 1:
        errors.append(f"research_days ({days}, not a day or more)")
    if _typed(supported_at, NUMBER) and not 0 <= supported_at <= 1:
        errors.append(f"supported_threshold ({supported_at}, not from 0 to 1)")
    per_company = pol.get("triage_per_company")      # a company's triages a night (issue 1028)
    if _typed(per_company, int) and not per_company >= 1:
        errors.append(f"triage_per_company ({per_company}, not 1 or more)")
    unsure = pol.get("jev_unsure_per_night")         # a night's unsure postings (issue 1688)
    if _typed(unsure, int) and not unsure >= 0:
        errors.append(f"jev_unsure_per_night ({unsure}, not 0 or more)")
    voice_at, reader_at = pol.get("voice_threshold"), pol.get("voice_reader_threshold")
    if _typed(voice_at, NUMBER) and not voice_at >= 0:
        errors.append(f"voice_threshold ({voice_at}, not 0 or more)")
    if _typed(reader_at, NUMBER) and not 0 <= reader_at <= 1:
        errors.append(f"voice_reader_threshold ({reader_at}, not from 0 to 1)")
    rules_at = pol.get("voice_rules_threshold")      # jev_rules.md's yes that fails a sentence (§4, His voice rules; issue 707)
    if _typed(rules_at, NUMBER) and not 0 <= rules_at <= 1:
        errors.append(f"voice_rules_threshold ({rules_at}, not from 0 to 1)")
    draft_at = pol.get("draft_reader_threshold")     # jev_draft.md's yes that flags a section (§2.6, The readers; issue 712)
    if _typed(draft_at, NUMBER) and not 0 <= draft_at <= 1:
        errors.append(f"draft_reader_threshold ({draft_at}, not from 0 to 1)")
    amount, since = pol.get("credit_amount"), pol.get("credit_since")   # Credit left, a pair (issue 459, §5, §7)
    if _typed(amount, NUMBER) and not amount >= 0:
        errors.append(f"credit_amount ({amount}, not 0 or more)")
    if _typed(since, str) and credit_date(since) is None:
        errors.append(f"credit_since ({since!r}, not a date written YYYY-MM-DD)")
    if "credit_amount" in pol and "credit_since" not in pol:
        errors.append("credit_since (missing: credit_amount needs it)")
    if "credit_since" in pol and "credit_amount" not in pol:
        errors.append("credit_amount (missing: credit_since needs it)")
    budget, start = pol.get("nightly_budget"), pol.get("overnight_start")
    if _typed(budget, NUMBER) and not budget >= 0:
        errors.append(f"nightly_budget ({budget}, not 0 or more)")
    if _typed(start, int) and not 0 <= start <= 23:
        errors.append(f"overnight_start ({start}, not an hour from 0 to 23)")
    if "nightly_budget" in pol and "overnight_start" not in pol:
        errors.append("overnight_start (missing: nightly_budget needs it)")
    wait, cutoff = pol.get("batch_wait"), pol.get("batch_cutoff")
    if _typed(wait, int) and not wait >= 1:
        errors.append(f"batch_wait ({wait}, not a minute or more)")
    if _typed(cutoff, int) and not cutoff >= 0:
        errors.append(f"batch_cutoff ({cutoff}, not 0 or more)")
    wait = wait if "batch_wait" in pol else BATCH_WAIT       # absent, each its default (§7)
    cutoff = cutoff if "batch_cutoff" in pol else BATCH_CUTOFF
    ticks = 2 * CHECK_EVERY // 60                    # minutes: the cancel and the release each come on a look, up to a look late
    if _typed(wait, int) and _typed(cutoff, int) and wait >= 1 and cutoff >= 0 and not wait + CANCEL_GRACE + ticks < cutoff:
        errors.append(f"batch_wait ({wait} minutes, and the {CANCEL_GRACE} minutes a canceled batch's requests wait after it, "
                      f"with {ticks} more for the worker's looks, not ending before batch_cutoff's {cutoff}: "
                      f"a job could wait a whole day)")
    return errors


def v2_entry_errors(pol: dict) -> list[str]:
    """Each line the v2 review's prompts need in policy and lack, named exactly as it is written under `policy:`, as
    "models.review_requirements (missing: the v2 review needs it)": what engine v2 at start, and a v2 suite or
    calibration run before it asks, refuse (§7)."""
    out = []
    for key in ("models", "max_tokens"):
        entries = pol.get(key) if isinstance(pol.get(key), dict) else {}
        out += [f"{key}.{n} (missing: the v2 review needs it)" for n in V2_PROMPTS if n not in entries]
    return out


def typed_entry_errors(pol: dict) -> list[str]:
    """Each line the typed review needs and lacks (build 7.6, §7): its calls' models and max_tokens, and requirement
    extraction's, since it reads each item's type from the extracted list."""
    out = []
    for key in ("models", "max_tokens"):
        entries = pol.get(key) if isinstance(pol.get(key), dict) else {}
        out += [f"{key}.{n} (missing: the typed review needs it)" for n in TYPED_CALLS if n not in entries]
    return out + extract_entry_errors(pol)


def facts_entry_errors(pol: dict) -> list[str]:
    """Each line the tailor's facts mode needs and lacks, named as written under `policy:`: its prompt's model and
    max_tokens (Robin, Nov 9; §2.6, §7)."""
    out = []
    for key in ("models", "max_tokens"):
        entries = pol.get(key) if isinstance(pol.get(key), dict) else {}
        out += [f"{key}.{n} (missing: the facts mode needs it)" for n in FACTS_PROMPTS if n not in entries]
    return out


def answer_entry_errors(pol: dict) -> list[str]:
    """Each line the form questions' writer needs and lacks, named as written under `policy:`: tailor_answer's model and
    max_tokens (Robin, Nov 12; §7). The job checks them right before its call; the worker's start never asks for them."""
    out = []
    for key in ("models", "max_tokens"):
        entries = pol.get(key) if isinstance(pol.get(key), dict) else {}
        out += [f"{key}.{n}" for n in ANSWER_PROMPTS if n != "voice_edit" and n not in entries]
    return out


def form_read_entry_errors(pol: dict) -> list[str]:
    """Each line the form read needs and lacks under policy.answer_writer mindset, named as written under `policy:`:
    the models and max_tokens lines of the prompt it runs as, letter_mindset's (issue 971, choice 5; §7). The job checks
    them right before anything is paid; the worker's start never asks for them."""
    out = []
    for key in ("models", "max_tokens"):
        entries = pol.get(key) if isinstance(pol.get(key), dict) else {}
        out += [f"{key}.{RUNS_AS.get(n, n)}" for n in FORM_READ_PROMPTS if RUNS_AS.get(n, n) not in entries]
    return out


def letter_entry_errors(pol: dict) -> list[str]:
    """Each line a cover letter under policy.letter_writer mindset needs and lacks, named as written under `policy:`:
    the models and max_tokens lines of the reads policy.letter_reads runs (letter_mindset and letter_judgment, or
    letter_mindset_judgment) and of letter_write (issue 972; §7). The job checks them right before anything is paid."""
    reads = ("letter_mindset_judgment",) if pol.get("letter_reads") == "one" else ("letter_mindset", "letter_judgment")
    out = []
    for key in ("models", "max_tokens"):
        entries = pol.get(key) if isinstance(pol.get(key), dict) else {}
        out += [f"{key}.{n}" for n in (*reads, *LETTER_WRITE_PROMPTS) if n not in entries]
    return out


def writer_entry_errors(pol: dict, prompts=WRITER_PROMPTS) -> list[str]:
    """Each line the whole-text writer's calls need and lack, named as written under `policy:`: the models, max_tokens
    and effort lines of each prompt it runs (issues 1164, 1165 and 1166; §7), every one of WRITER_PROMPTS unless `prompts`
    names those a run makes. Checked where they run, `cli bench-read` before anything is read, for read_text alone; the
    worker's start never asks for them. read_text, the reviewer on the outside model since issue 1273, needs the outside
    model's lines instead (`review_entry_errors`)."""
    out = []
    claude = [n for n in prompts if n not in OUTSIDE_PROMPTS]
    for key in ("models", "max_tokens", "effort"):
        entries = pol.get(key) if isinstance(pol.get(key), dict) else {}
        out += [f"{key}.{n}" for n in claude if n not in entries]
    if any(n in OUTSIDE_PROMPTS for n in prompts):
        out += review_entry_errors(pol)
    return out


def review_entry_errors(pol: dict) -> list[str]:
    """The reviewer's lines (issue 1273): models.read_outside, a model of another maker than the writer's with its
    entry in policy.prices, and max_tokens.read_outside, each named as written under `policy:` with why where it is
    there and wrong. [] when they stand."""
    models = pol.get("models") if isinstance(pol.get("models"), dict) else {}
    tokens = pol.get("max_tokens") if isinstance(pol.get("max_tokens"), dict) else {}
    out = []
    model = models.get(REVIEW_LINE)
    if model is None:
        out.append(f"models.{REVIEW_LINE}")
    else:
        out += [f"models.{REVIEW_LINE} ({why})" for why in outside_model_errors(model)]
        if isinstance(model, str) and not (isinstance(pol.get("prices"), dict) and isinstance(pol["prices"].get(model), dict)):
            out.append(f"prices.{model}")
    if not _typed(tokens.get(REVIEW_LINE, _ABSENT), int):
        out.append(f"max_tokens.{REVIEW_LINE}")
    return out


def mindset_entry_errors(pol: dict, prompts=MINDSET_PROMPTS) -> list[str]:
    """Each max_tokens line the mindset's reads need and lack, named as written under `policy:` (issue 846, §7): checked
    where they run, by `cli bench-mindset` before anything is read; the worker's start never asks for them. A bench
    column's model and effort are its own, laid over the policy, so it needs no models line."""
    entries = pol.get("max_tokens") if isinstance(pol.get("max_tokens"), dict) else {}
    return [f"max_tokens.{n}" for n in prompts if not _typed(entries.get(n, _ABSENT), int)]


def voice_entry_errors(pol: dict) -> list[str]:
    """Each line the second reading of the drafts needs and lacks, named as written under `policy:` (issue 351, §2.6
    and §7): voice_edit's model and max_tokens, and a price for Jev's pinned version, which llm.decide reads before its
    call. The tailor_answer job checks them right before the second reading; with one missing the drafts stand as
    written and say why."""
    out = []
    for key in ("models", "max_tokens"):
        entries = pol.get(key) if isinstance(pol.get(key), dict) else {}
        if "voice_edit" not in entries:
            out.append(f"{key}.voice_edit")
    prices = pol.get("prices") if isinstance(pol.get("prices"), dict) else {}
    if not isinstance(prices.get(JEV_MODEL), dict):
        out.append(f"prices.{JEV_MODEL}")
    return out


def voice_threshold(pol: dict | None = None) -> float:
    """policy.voice_threshold: a drafted section whose voice.py score is above it goes to the edit pass; absent is 6
    (§4, §7; issue 351)."""
    pol = policy() if pol is None else pol
    return pol.get("voice_threshold", VOICE_THRESHOLD)


def voice_reader_threshold(pol: dict | None = None) -> float:
    """policy.voice_reader_threshold: a free sentence Jev gives "an AI assistant" at this probability or above goes to
    the edit pass; absent is 0.8 (§7; issue 351)."""
    pol = policy() if pol is None else pol
    return pol.get("voice_reader_threshold", VOICE_READER_THRESHOLD)


def voice_rules_threshold(pol: dict | None = None) -> float:
    """policy.voice_rules_threshold: a sentence whose answer to a block of jev_rules.md, his voice rules, is a yes at
    this probability or above fails that rule; absent is 0.80, until his labels move it (§4, His voice rules; issue 707)."""
    pol = policy() if pol is None else pol
    return pol.get("voice_rules_threshold", VOICE_RULES_THRESHOLD)


def draft_reader_threshold(pol: dict | None = None) -> float:
    """policy.draft_reader_threshold: a drafted section whose answer to a block of jev_draft.md, the draft reader, is a
    yes at this probability or above is flagged by that block; absent is 0.80 (§2.6, The form questions: the readers;
    §7; issue 712)."""
    pol = policy() if pol is None else pol
    return pol.get("draft_reader_threshold", DRAFT_READER_THRESHOLD)


def triage_per_company(pol: dict | None = None) -> int:
    """policy.triage_per_company: at most this many of a company's postings are triaged a night by the night's run, a
    poll or a discovery, its best first; absent is 5 (§2.4, Spend per company; §7; issue 1028)."""
    pol = policy() if pol is None else pol
    return pol.get("triage_per_company", TRIAGE_PER_COMPANY)


def unsure_per_night(pol: dict | None = None) -> int:
    """policy.jev_unsure_per_night: at most this many postings the title read left unsure are triaged a night, 0 being
    none; absent is 25 (§2.4, Unsure titles; §7; issues 1688 and 1698)."""
    pol = policy() if pol is None else pol
    return pol.get("jev_unsure_per_night", UNSURE_PER_NIGHT)


def research_days(pol: dict | None = None) -> int:
    """policy.research_days: a company's research newer than this many days is reused and nothing is fetched; absent
    is 30 (§2.6, The form questions: company research; §7; issue 710)."""
    pol = policy() if pol is None else pol
    return pol.get("research_days", RESEARCH_DAYS)


def supported_threshold(pol: dict | None = None) -> float:
    """policy.supported_threshold: a company note Jev reads as `supported` under this probability is dropped; absent is
    0.8 (jev_supported.md; §2.6, The form questions: company research; §7; issue 710)."""
    pol = policy() if pol is None else pol
    return pol.get("supported_threshold", SUPPORTED_THRESHOLD)


def answer_skipped(company: str | None, pol: dict | None = None) -> bool:
    """Is the company on policy.answer_skip_companies, case and spacing aside? Absent is an empty list (§7)."""
    pol = policy() if pol is None else pol
    names = pol.get("answer_skip_companies") or []
    norm = lambda t: " ".join(str(t).casefold().split())
    return bool(company) and norm(company) in {norm(n) for n in names if isinstance(n, str)}


def company_key(name) -> str:
    """A company name as policy.by_hand_companies matches it (issue 362, §7): accents folded (Zoë is zoe), case folded
    and whitespace collapsed, as the company list matches names, case and accents aside."""
    folded = "".join(c for c in unicodedata.normalize("NFKD", str(name)) if not unicodedata.combining(c))
    return " ".join(folded.casefold().split())


def by_hand_names(pol: dict | None = None) -> list[str]:
    """policy.by_hand_companies, the companies Robin applies to by hand, in the order he lists them; absent is an empty
    list (issue 362, §2.1, §7)."""
    pol = policy() if pol is None else pol
    names = pol.get("by_hand_companies")
    return [n for n in names if isinstance(n, str) and n.strip()] if isinstance(names, list) else []


def by_hand_places(pol: dict | None = None) -> dict[str, int]:
    """Each name's key on policy.by_hand_companies to its place from 1, the first place a key holds: by_hand_place's
    answer for every company, worked out once for a read of many rows (issue 1389)."""
    places: dict[str, int] = {}
    for n, name in enumerate(by_hand_names(pol), 1):
        places.setdefault(company_key(name), n)
    return places


def by_hand_place(company: str | None, pol: dict | None = None, places: dict[str, int] | None = None) -> int | None:
    """The company's place on policy.by_hand_companies, his priority order, from 1, case and accents aside; None when it
    isn't listed (issue 362; Robin, Nov 22, 3:53 PM). `places`, by_hand_places(pol) once for many rows (issue 1389)."""
    if not company:
        return None
    return (by_hand_places(pol) if places is None else places).get(company_key(company))


def by_hand(company: str | None, pol: dict | None = None) -> bool:
    """Is the company on policy.by_hand_companies, case and accents aside? Its postings are triaged, picked, tailored and
    reviewed like any company's, their form questions are drafted like any company's, and only the fill is dismissed
    (issues 362 and 549, §2.1, The chain; §7)."""
    return by_hand_place(company, pol) is not None


def tailor_mode(pol: dict | None = None) -> str:
    """policy.tailor_mode, absent being bank: today's tailor, which chooses bank bullets on a variant; facts writes
    bullets from the ledger's facts and orders the sections (Robin, Nov 9; §2.6, §7)."""
    pol = policy() if pol is None else pol
    return pol.get("tailor_mode") or "bank"


def plan_entry_errors(pol: dict) -> list[str]:
    """Each line the plan needs and lacks, named as written under `policy:`: tailor_plan's model and max_tokens (§7)."""
    out = []
    for key in ("models", "max_tokens"):
        entries = pol.get(key) if isinstance(pol.get(key), dict) else {}
        out += [f"{key}.{n} (missing: the plan needs it)" for n in PLAN_PROMPTS if n not in entries]
    return out


def tailor_select(pol: dict | None = None) -> str:
    """policy.tailor_select, absent being variant: the bank mode's page from the variant's starting list; plan builds it
    requirement by requirement and orders the sections (Robin, Nov 10); version lands the posting's version as it
    stands, with no model call, its review asking for fixes and a revise in code following (issue 383) (§2.6, §7)."""
    pol = policy() if pol is None else pol
    return pol.get("tailor_select") or "variant"


def plan_from(pol: dict | None = None) -> str:
    """policy.plan_from, absent being extractor: whose requirement list a tailor under tailor_select plan reads, the
    extractor's, extracted first where the posting has none, or triage's own rows, with no extraction call (§2.6, The
    plan; §7; issue 2071)."""
    pol = policy() if pol is None else pol
    return pol.get("plan_from") or "extractor"


def extraction_on(pol: dict | None = None) -> bool:
    """Does the policy hold any of requirement extraction's lines? With none, a review reads the list a posting has (build
    7.5, §2.6, §7); with any, every line it needs must be present (extract_entry_errors)."""
    pol = policy() if pol is None else pol
    return any(isinstance(pol.get(k), dict) and n in pol[k] for k in ("models", "max_tokens") for n in EXTRACT_PROMPTS)


def extract_entry_errors(pol: dict) -> list[str]:
    """Each line requirement extraction needs and lacks, named as written under `policy:` (build 7.5, §7)."""
    out = []
    for key in ("models", "max_tokens"):
        entries = pol.get(key) if isinstance(pol.get(key), dict) else {}
        out += [f"{key}.{n} (missing: requirement extraction needs it)" for n in EXTRACT_PROMPTS if n not in entries]
    return out


def requirement_escalation(pol: dict | None = None) -> bool:
    """policy.requirement_escalation: are a line's split votes and a split core asked of the escalation model, the
    `requirement_lines_check` and `requirement_core_check` prompts' model? Absent is on (build 7.5, §2.6, §7)."""
    pol = policy() if pol is None else pol
    return pol.get("requirement_escalation", True) is not False


def requirement_core_votes(pol: dict | None = None) -> int:
    """policy.requirement_core_votes, 1 or 3: how many times the items call asks each item's core; absent is 1 (build 7.5)."""
    pol = policy() if pol is None else pol
    votes = pol.get("requirement_core_votes", 1)
    return votes if votes in CORE_VOTES else 1


def requirement_lines_mode(pol: dict | None = None) -> str:
    """policy.requirement_lines_mode, full or lean: three votes on every line, or two, a third only where they differ or
    either is unsure, each vote listing only the lines that aren't plain text; absent is full (§2.6, §7; issue 152)."""
    pol = policy() if pol is None else pol
    mode = pol.get("requirement_lines_mode") or "full"
    return mode if mode in LINES_MODES else "full"


def review_votes(pol: dict | None = None) -> str | int:
    """policy.review_votes, adaptive or 3: how the typed review's voted questions (review_requirements, review_consistency
    and item_clear) vote; 3 asks each three times, adaptive twice and a third time only where the two differ or a quote
    fails code's check; absent is 3 (§2.6, §7; issue 135)."""
    pol = policy() if pol is None else pol
    votes = pol.get("review_votes", 3)
    return votes if type(votes) in WORD_OR_INT and votes in REVIEW_VOTES else 3


def fixes_mode(pol: dict | None = None) -> str:
    """policy.fixes_mode, ask or auto: when the typed review's own job writes its fixes. ask, only when Robin clicks Ask
    for fixes; auto, on every page they could move (issue #153's fixes_matter). Absent, or a value that isn't one, is
    ask (§2.6, §7; issue 300). The in-loop review under review_in_tailor asks them as before, whatever this says."""
    pol = policy() if pol is None else pol
    mode = pol.get("fixes_mode") or "ask"
    return mode if mode in FIXES_MODES else "ask"


def draft_on_land(pol: dict | None = None) -> str:
    """policy.draft_on_land, read or draft: what a landed page's form job does (§2.6, The form questions; §7; issue 1125,
    Robin, Dec 9). read, the form is read and stored and nothing is drafted until he asks; draft, it is drafted too, as
    before. Absent, or a value that isn't one, is read."""
    pol = policy() if pol is None else pol
    mode = pol.get("draft_on_land") or "read"
    return mode if mode in DRAFT_ON_LAND else "read"


def review_on_land(pol: dict | None = None) -> str:
    """policy.review_on_land, ask or always: when a landed page is reviewed (§2.1, The chain; §2.6; §7; issue 2019, Robin,
    Dec 28). ask, only when he clicks Review; always, as it lands. A page the version route built is reviewed either way
    (tailor.review_follows). Absent, or a value that isn't one, is ask."""
    pol = policy() if pol is None else pol
    mode = pol.get("review_on_land") or "ask"
    return mode if mode in REVIEW_ON_LAND else "ask"


def review_engine(pol: dict | None = None) -> str:
    """policy.review_engine, absent being v1 (§2.6, §7)."""
    pol = policy() if pol is None else pol
    return pol.get("review_engine") or "v1"


def review_reading(pol: dict | None = None) -> str:
    """policy.review_reading, the v2 score a verdict reads: plain (the majority's), cautious (every split item at its worst
    vote) or hopeful (at its best); absent is plain (Robin, Nov 7; §2.6, §7). A policy that can't be read is plain."""
    try:
        pol = policy() if pol is None else pol
    except Exception:
        return "plain"
    reading = pol.get("review_reading") or "plain"
    return reading if reading in READINGS else "plain"


NIGHT_STARTS, NIGHT_ENDS = "22:00", "09:00"            # the switch's window until you change it: 10 PM to 9 AM (#67, §6)


def nightly(conn: sqlite3.Connection, pol: dict | None = None) -> dict:
    """The Nightly switch (#67, §2.1, Overnight): {on, start, end, budget, saved, queued_night}, start and end local
    "HH:MM". As saved from the console; never saved, it is off, 10:00 PM to 9:00 AM, its budget policy.nightly_budget
    when that is set, else None. A policy that can't be read gives no budget."""
    row = db.nightly_row(conn)
    if row is not None:
        return {"on": bool(row["enabled"]), "start": row["starts"], "end": row["ends"], "budget": row["budget"],
                "saved": True, "queued_night": row["queued_night"]}
    try:
        pol = policy() if pol is None else pol
    except Exception:
        pol = {}
    budget = pol.get("nightly_budget")
    return {"on": False, "start": NIGHT_STARTS, "end": NIGHT_ENDS, "budget": budget if _typed(budget, NUMBER) else None,
            "saved": False, "queued_night": None}


def tonight(conn: sqlite3.Connection, pol: dict | None = None, now=None) -> dict:
    """The switch with where the night stands now: `night`, the latest window start at or before now, `ends`, when
    that window closes, and `open`, whether an overnight job may be claimed: the switch on, a budget set and now
    inside the window (#67, §2.1, Overnight). Never raises on the policy: the worker's loop never ends on it."""
    n = nightly(conn, pol)
    night = jobs.current_night(n["start"], now)
    ends = jobs.night_end(night, n["start"], n["end"])
    inside = jobs.in_window(n["start"], n["end"], now)
    return {**n, "night": night, "ends": ends, "inside": inside,
            "open": n["on"] and n["budget"] is not None and inside}


def tonight_start(n: dict) -> str:
    """When a job queued for tonight now first runs, from llm.tonight's reading: the open window's start, already
    past, so it is claimable at once, while now is inside the window; the next window's start outside it (#67, fix
    round 1). A Tonight add, cli backlog-release and Activity's next_start all read it."""
    return n["night"] if n["inside"] else jobs.next_night(n["start"])


def overnight_open(conn: sqlite3.Connection, pol: dict | None = None) -> bool:
    """May an overnight job be claimed now: the switch on, a budget set, now inside its window (#67, §2.1)?"""
    return tonight(conn, pol)["open"]


POLLER_PAUSED = "The poller is paused."               # what POST /api/poll, cli poll and the alarm say (§2.3, §5)


def poller_paused(pol: dict | None = None) -> bool:
    """policy.poller_paused, absent being false (§2.3, §7)."""
    pol = policy() if pol is None else pol
    return pol.get("poller_paused") is True


def evidence_check(pol: dict | None = None) -> bool:
    """policy.evidence_check, absent being true: does the evidence check call its model (§2.4, §7; issue 150)."""
    pol = policy() if pol is None else pol
    return pol.get("evidence_check") is not False


def jev_before_triage(pol: dict | None = None) -> bool:
    """policy.jev_before_triage, absent being true: does Jev read each posting gate 1 passed before its triage (§2.4,
    §7; issue 528)?"""
    pol = policy() if pol is None else pol
    return pol.get("jev_before_triage") is not False


def jev_price_errors(pol: dict) -> list[str]:
    """Jev's price while Jev before triage is on (§2.4, §7; issue 528), checked as llm.price reads it before every
    call, all four numbers: the triage lane's start, `--check-policy` and a Settings change or reset each refuse
    without it, so no triage fails on it one by one."""
    return _jev_price_lacks(pol, "jev_before_triage", "on") if jev_before_triage(pol) else []


def _jev_price_lacks(pol: dict, knob: str, value: str) -> list[str]:
    """Jev's price named when `pol` lacks it or one of its four numbers, with the knob that asks for it."""
    try:
        price(pol, JEV_MODEL)
    except KeyError:
        return [f"prices.{JEV_MODEL} ({knob} is {value}, and Jev before each triage needs Jev's price, its four "
                f"numbers; add it, or switch {knob} off in Settings)"]
    return []


def _jev_lacks(pol: dict, knob: str, value: str) -> list[str]:
    """What Jev before each triage needs and lacks, each named with the knob that asks Jev: the price, a sound registry
    and, outside replay, the gateway's key."""
    from jobagent import gate                        # gate imports llm, so it is read here
    out = _jev_price_lacks(pol, knob, value)
    out += [f"{gate.PROMPT}.md breaks its grammar: {line} ({knob} is {value}, and nothing is asked while "
            f"the registry is broken)" for line in gate.problems()]
    if REPLAY_DIR is None:
        try:
            check_gateway_key()
        except ValueError as e:
            out.append(f"{e}: {knob} is {value}, and Jev before each triage needs it")
    return out


def jev_before_triage_errors(pol: dict | None = None) -> list[str]:
    """What Jev before triage needs and lacks while it is on (§2.1, §2.4; issues 528 and 599): Jev's price
    (jev_price_errors), the gateway's key, and a sound registry, each of gate.problems() named. The triage lane refuses
    to start without them, so no triage fails on them one by one."""
    pol = policy() if pol is None else pol
    return _jev_lacks(pol, "jev_before_triage", "on") if jev_before_triage(pol) else []


def title_read_errors(pol: dict | None = None) -> list[str]:
    """What the title read needs and lacks under policy.title_read report or decide (§7; issue 1695): everything Jev
    before triage needs, whatever jev_before_triage says, and the description read's models and max_tokens lines and its
    model's price, each named. [] while it is off or absent, and for a value that is none of the three, which
    knob_errors names. The triage lane refuses to start without them, so no triage fails on them one by one."""
    from jobagent import gate                        # gate imports llm, so it is read here
    pol = policy() if pol is None else pol
    try:
        mode = gate.title_read(pol)
    except ValueError:
        return []
    if mode == "off":
        return []
    out = _jev_lacks(pol, "title_read", mode)
    for key in ("models", "max_tokens"):
        entries = pol.get(key) if isinstance(pol.get(key), dict) else {}
        out += [f"{key}.{n} (missing: title_read is {mode}, and the description read needs it)"
                for n in POSTING_READ_PROMPTS if n not in entries]
    models = pol.get("models") if isinstance(pol.get("models"), dict) else {}
    for model in sorted({models[n] for n in POSTING_READ_PROMPTS if isinstance(models.get(n), str)}):
        try:
            price(pol, model)
        except KeyError:
            out.append(f"prices.{model} (title_read is {mode}, and the description read needs its model's price, its "
                       f"four numbers)")
    return out


def poll_triage(pol: dict | None = None) -> bool:
    """policy.poll_triage, absent being true: does a poll or a discovery enqueue triage and the check for what it
    stores (§2.2, §2.3, §7; issue 171)? False runs gate 1 on each new posting and enqueues neither."""
    pol = policy() if pol is None else pol
    return pol.get("poll_triage") is not False


def night_poller(pol: dict | None = None) -> bool:
    """policy.night_poller, absent being false: does the night triage the poller's newest postings, a batch at a
    time, once your own are done (§2.1, Overnight; §2.3, Only new postings; §7; issue 290)?"""
    pol = policy() if pol is None else pol
    return pol.get("night_poller") is True


def night_poller_said(pol: dict | None = None) -> bool:
    """night_poller for what the console and Activity show (issue 323, §5): a policy that can't be read reads as off,
    so a read never fails on it."""
    try:
        return night_poller(pol)
    except Exception:
        return False


def add_triage(pol: dict | None = None) -> str:
    """policy.add_triage, absent being tonight: what an Add sent with `when: auto` does about triage (§5, §7; issue
    178). now triages it now, as Now; tonight is tonight's run while Nightly is on with a budget, else untriaged (#169);
    never adds it untriaged whatever Nightly says."""
    pol = policy() if pol is None else pol
    return pol.get("add_triage", "tonight")


def tailors_per_minute(pol: dict | None = None) -> int:
    """policy.tailors_per_minute, absent being 5: how many tailor jobs POST /api/tailor, tailor-anyway and a pasted
    posting may queue together in any 60 seconds; 0 refuses every one (§5, §7; issue 538)."""
    pol = policy() if pol is None else pol
    return pol.get("tailors_per_minute", TAILORS_PER_MINUTE)


def check_policy(path: str | Path | None = None) -> None:
    """policy() with every §7 knob present and of its type, or ValueError naming each one that isn't (§2.1)."""
    if errors := knob_errors(policy(path)):
        raise ValueError(f"policy knobs missing or of the wrong type: {', '.join(errors)} (§7)")


def check_key() -> None:
    """ValueError naming KEY_ENV when it is unset or blank, never its value: the
    worker's start check (§2.1). Only this module reads the key (§7)."""
    if not os.environ.get(KEY_ENV, "").strip():
        raise ValueError(f"{KEY_ENV} is not set (§7)")


def check_gateway_key() -> None:
    """ValueError naming GATEWAY_KEY_ENV when it is unset or blank, never its value: a decision run's start check (§3)."""
    if not os.environ.get(GATEWAY_KEY_ENV, "").strip():
        raise ValueError(f"{GATEWAY_KEY_ENV} is not set (§3, §7)")


PAGE_READ_PROMPTS = ("page_read", "page_read_judge")   # what report mode keeps off a job's ceiling (§2.6)
DECISION_PROMPTS = ("jev_requirements", "jev_voice", "jev_select", "jev_gate", "jev_research", "jev_fields", "jev_degree", "jev_sections",
                    "jev_question", "jev_answerable", "jev_topic", "jev_interest", "jev_level", "jev_rules",
                    "jev_supported", "jev_draft", "jev_work", "jev_evidence", "jev_domain", "jev_plan_check",
                    "jev_text", "jev_deadline", "jev_options")   # §3's decide: prompts,
# sent by decide, never by call
# Off a job's ceiling, counted only in dollars: the name reader, a check that never parks the job it checks (#272); the
# description read, which must never park the triage it comes before (issue 1695); every decision call, whatever its
# prompt, a fraction of a cent a form (§2.1 Budget; issues 528, 554, 734); and the
# outside reader's one call a text, counted in the day's dollars (§3, The outside reader; issue 1197).
# Since issue 1273 the outside prompt is read_text, the whole-text writer's reviewer (Robin, Dec 15: "I do not want Claude
# as a reviewer anymore"); read_outside.md, the outside reader of issue 1197, became part of it and is kept unchanged in
# PREVIOUS for `cli bench-outside` alone (OUTSIDE_KEPT), laid under its name by prompt_files. Both read their model and
# max_tokens from the policy lines of REVIEW_LINE, read_outside's, as before.
OUTSIDE_PROMPTS = ("read_text", "read_letter", "read_facts", "read_style")   # §3's outside: prompts, sent by outside,
#                       never by call or decide; read_letter, the letter's reader of the three-way test (issue 1329);
#                       read_facts and read_style, round 5e's fact check and reading note (issue 1342), on read_letter's lines
OUTSIDE_KEPT = ("read_outside",)                     # an outside prompt kept in PREVIOUS for a bench, no file in PROMPTS
REVIEW_LINE = "read_outside"                         # policy.models, max_tokens and prices: the outside model's lines
OFF_CEILING = ("name_reader", *POSTING_READ_PROMPTS, *DECISION_PROMPTS, *OUTSIDE_PROMPTS,
               *OUTSIDE_KEPT)                        # the outside calls: gateway calls
# Billed by the AI Gateway, never by Anthropic's credit: Jev's and the kept outside reader's always, and read_text's rows
# whose model is not Anthropic's (`spent`), since its rows before issue 1273 are Claude's.
GATEWAY_PROMPTS = (*DECISION_PROMPTS, *OUTSIDE_KEPT)


def spent(conn: sqlite3.Connection, *, since: str, job_id: int | None = None, leaving_out: tuple[str, ...] = ()) -> int:
    """Every token over the llm_call rows since `since`, plain input, cache reads
    and writes and output, NULL as 0, for one job or, with job_id None, for
    every call, less any prompt in `leaving_out`: what a job's ceiling counts (§2.1 Budget)."""
    sql = ("SELECT COALESCE(SUM(COALESCE(tokens_in, 0) + COALESCE(cache_read_tokens, 0)"
           " + COALESCE(cache_write_tokens, 0) + COALESCE(tokens_out, 0)), 0)"
           f" FROM llm_call WHERE created_at >= ? AND prompt NOT IN ({', '.join('?' * len(leaving_out))})")
    args: tuple = (since, *leaving_out)
    if job_id is not None:
        sql, args = sql + " AND job_id = ?", (*args, job_id)
    return conn.execute(sql, args).fetchone()[0]


def price(pol: dict, model: str) -> dict:
    """policy.prices[model], its four prices each a number, or KeyError naming
    what is missing or wrong: a call is never priced at a guess (§7). The budget
    check reads it before every call, so the whole entry is checked then."""
    try:
        entry = pol["prices"][model]
    except (KeyError, TypeError):
        raise KeyError(f"policy.prices has no entry for {model!r} (§7)") from None
    if type(entry) is not dict:
        raise KeyError(f"policy.prices.{model} is not a mapping of {', '.join(PRICE_KEYS)} (§7)")
    if wrong := [k for k in PRICE_KEYS if not _typed(entry.get(k), NUMBER)]:
        raise KeyError(f"policy.prices.{model} has no number for {', '.join(wrong)} (§7)")
    return entry


def cost(pol: dict, model: str, *, tokens_in: int | None, tokens_out: int | None,
         cache_read: int | None = 0, cache_write: int | None = 0, cache_write_1h: int | None = 0) -> float | None:
    """A call's dollars at policy.prices: each count times its price per million
    tokens, cache_write_1h being the part of cache_write written at the 1-hour
    rate, CACHE_1H_FACTOR times input. None when the call has no tokens, as after
    an API error (§3)."""
    if tokens_in is None and tokens_out is None:
        return None
    p = price(pol, model)
    hour = cache_write_1h or 0
    return ((tokens_in or 0) * p["input"] + (cache_read or 0) * p["cache_read"]
            + ((cache_write or 0) - hour) * p["cache_write"] + hour * CACHE_1H_FACTOR * p["input"]
            + (tokens_out or 0) * p["output"]) / 1_000_000


CACHE_REPORT_PROMPTS = ("tailor_plan", *EXTRACT_PROMPTS)   # the plan's calls and requirement extraction's
FIVE_MINUTES, ONE_HOUR = 300, 3600                   # seconds a cache entry lives after its last use


def cache_report(conn: sqlite3.Connection, pol: dict, month: str) -> str:
    """A month's (`YYYY-MM`, UTC) plan and requirement calls priced as they were sent and as a five-minute write would
    have been, one line a prompt, from their llm_call rows alone: it only reads, and asks no model (§3, Caching; issue
    2024). Batch calls are left out, and so is a call with no tokens. A block is told by its prompt, model, effort,
    thinking and cached tokens, since no row names it; never by prompt_hash, since a prompt's wordings share the block
    and each logs its own hash (requirement_lines' votes). What a call wrote it would write again, at the five-minute rate; what it read it would still read when the block's last call was at most five minutes before it,
    and otherwise write. The gap is between the two rows' created_at, when each reply came."""
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise ValueError(f"month {month!r} is not YYYY-MM")
    first = dt.date(int(month[:4]), int(month[5:]), 1)
    after = (first + dt.timedelta(days=32)).replace(day=1)
    since = first - dt.timedelta(days=1)             # the day before too: the block's last call may be there
    rows = conn.execute(
        f"""SELECT prompt, model, effort, thinking, tokens_in, tokens_out, COALESCE(cache_read_tokens, 0),
                   COALESCE(cache_write_tokens, 0), COALESCE(cache_write_1h_tokens, 0), created_at
            FROM llm_call WHERE prompt IN ({', '.join('?' * len(CACHE_REPORT_PROMPTS))}) AND batch_id IS NULL
              AND tokens_out IS NOT NULL AND created_at >= ? AND created_at < ? ORDER BY created_at, id""",
        (*CACHE_REPORT_PROMPTS, since.isoformat(), after.isoformat())).fetchall()
    last: dict[tuple, dt.datetime] = {}
    tally: dict[str, Counter] = {}
    for prompt, model, effort, thinking, tokens_in, tokens_out, read, write, hour, created in rows:
        at, block = jobs._parsed(created), (prompt, model, effort, thinking, read + write)
        before = last.get(block)
        gap = (at - before).total_seconds() if before is not None else None
        if read + write:
            last[block] = at
        if created < first.isoformat():
            continue
        t = tally.setdefault(prompt, Counter())
        lost = read if gap is None or gap > FIVE_MINUTES else 0   # read then, written again at five minutes
        used = {"tokens_in": tokens_in, "tokens_out": tokens_out}
        t["calls"] += 1
        t["wrote"] += write
        t["read"] += read
        t["sent"] += cost(pol, model, **used, cache_read=read, cache_write=write, cache_write_1h=hour)
        t["five"] += cost(pol, model, **used, cache_read=read - lost, cache_write=write + lost)
        if read + write:
            t["first" if gap is None else "within" if gap <= FIVE_MINUTES else "between" if gap <= ONE_HOUR else "past"] += 1
    head = f"{month} (UTC), standard-price calls. A call's gap is the time since its block's last call."
    if not tally:
        return f"{head}\nNo plan or requirement call."
    lines = [head]
    for prompt in (p for p in CACHE_REPORT_PROMPTS if p in tally):
        t = tally[prompt]
        saved = t["sent"] - t["five"]
        lines.append(f"{prompt}: {t['calls']} call{'' if t['calls'] == 1 else 's'}, {t['wrote']:,} tokens written and "
                     f"{t['read']:,} read; as sent ${t['sent']:.4f}, at five minutes ${t['five']:.4f}, "
                     f"{'five minutes saves' if saved >= 0 else 'five minutes costs'} ${abs(saved):.4f}"
                     f"{'' if saved >= 0 else ' more'}; gaps: {t['first']} first, {t['within']} within 5 minutes, "
                     f"{t['between']} from 5 to 60, {t['past']} past 60")
    return "\n".join(lines)


def highest_prices(pol: dict) -> dict:
    """The highest input, output and cache-write prices among policy.prices' valid entries,
    0 when none is valid: then the call's own price check refuses it (§2.1 Budget)."""
    entries = []
    for model in (pol.get("prices") if isinstance(pol.get("prices"), dict) else {}):
        try:
            entries.append(price(pol, model))
        except KeyError:
            pass
    return {k: max((e[k] for e in entries), default=0) for k in ("input", "output", "cache_write")}


CALLS_IN_FLIGHT = "calls_in_flight"                  # the reason a job waits minutes for other jobs' calls (take_room, issue 2111)
NIGHTLY_BUDGET = "nightly_budget"                    # the reason a night's spent budget defers a job (§2.1 Budget)
DAY, EVERY = "day", "every"                          # spent_cost's other two readings: the day's rows, or all of them


def spent_cost(conn: sqlite3.Connection, pol: dict, *, since: str = "", night: str = DAY) -> float:
    """The dollars of the llm_call rows since `since`: with night DAY, the day's, the rows charged to
    no night; with a night's start, only that night's; with EVERY, all of them (§2.1 Budget). A row from before
    migration 6 has no cost and is priced at its model's plain input and output
    rates, any cost-less row's cache reads and 5-minute writes at its cache-write
    rate, and its 1-hour writes at CACHE_1H_FACTOR times input; when its model
    has no price, at the highest of each in policy.prices. So the day over-counts
    and never under-counts. A timed-out request's row counts its timeout_cost. Never raises (§2.1 Budget)."""
    which, args = {DAY: ("night_of IS NULL", ()), EVERY: ("1", ())}.get(night, ("night_of = ?", (night,)))
    return _priced(conn, pol, f"created_at >= ? AND {which}", (since, *args))


def _priced(conn: sqlite3.Connection, pol: dict, where: str, args: tuple) -> float:
    """The dollars of the llm_call rows `where` picks: each row's cost, a timed-out row's timeout_cost, and a row
    with tokens and no cost priced at its model's rates, at the highest in policy.prices when its model has none,
    as spent_cost says; spent_cost and credit both count with it (§2.1 Budget, §5; issue 599)."""
    total = conn.execute(f"SELECT COALESCE(SUM(COALESCE(cost, timeout_cost)), 0) FROM llm_call WHERE {where}",
                         args).fetchone()[0]
    for model, tokens_in, cached, hour, tokens_out in conn.execute(
            f"""SELECT model, SUM(COALESCE(tokens_in, 0)),
                      SUM(COALESCE(cache_read_tokens, 0) + COALESCE(cache_write_tokens, 0) - COALESCE(cache_write_1h_tokens, 0)),
                      SUM(COALESCE(cache_write_1h_tokens, 0)), SUM(COALESCE(tokens_out, 0)) FROM llm_call
               WHERE {where} AND cost IS NULL AND (tokens_in IS NOT NULL OR tokens_out IS NOT NULL)
               GROUP BY model""", args):
        try:
            rates = price(pol, model)
        except KeyError:
            rates = highest_prices(pol)
        total += (tokens_in * rates["input"] + cached * rates["cache_write"] + hour * CACHE_1H_FACTOR * rates["input"]
                  + tokens_out * rates["output"]) / 1_000_000
    return total


def credit(conn: sqlite3.Connection, pol: dict) -> dict | None:
    """GET /api/costs' `credit` (issue 459, §5): {amount, since, spent, left} from policy.credit_amount and
    policy.credit_since, `spent` the dollars of every Anthropic call logged from the UTC midnight that starts the day
    the credit was entered, a timed-out request at its timeout_cost, and `left` the amount less it, below 0 once spent
    past it. A row with tokens and no cost is priced as spent_cost prices it, at its model's rates or the highest in
    policy.prices, so `left` never reads higher than what is left (issue 599). A decision call (`decide`, a DECISION_PROMPTS prompt, or a row with a gateway_cost) and an outside reader's
    call (`outside`, issue 1197), GATEWAY_PROMPTS, are billed by the AI
    Gateway, never by Anthropic's credit, so it is left out. None while the keys are absent, or are not a pair the
    start check passes."""
    amount, since = pol.get("credit_amount"), pol.get("credit_since")
    if not (_typed(amount, NUMBER) and amount >= 0 and _typed(since, str) and credit_date(since) is not None):
        return None
    spent_dollars = _priced(
        conn, pol, f"created_at >= ? AND gateway_cost IS NULL AND prompt NOT IN ({', '.join('?' * len(GATEWAY_PROMPTS))})"
                   f" AND NOT (prompt IN ({', '.join('?' * len(OUTSIDE_PROMPTS))}) AND lower(COALESCE(model, ''))"
                   " NOT LIKE '%claude%')",
        (f"{since}T00:00:00Z", *GATEWAY_PROMPTS, *OUTSIDE_PROMPTS))
    return {"amount": amount, "since": since, "spent": round(spent_dollars, 6), "left": round(amount - spent_dollars, 6)}


def reserve(pol: dict, model: str, max_tokens: int) -> float:
    """What a call's reply can cost at most: max_tokens at the model's output price (§2.1 Budget)."""
    return max_tokens * price(pol, model)["output"] / 1_000_000


RESERVE_CALLS = 50                                   # the recent batch calls a stored request's reserve reads (issue 1014)
RESERVE_PERCENTILE = 95                              # and the percentile of their real cost it takes


def batch_reserve(conn: sqlite3.Connection, pol: dict, prompt_name: str, model: str, max_tokens: int) -> float:
    """The reserve a stored batch request counts while it is out (§2.1, Batches, day and night; issue 1014): with
    RESERVE_CALLS or more batch-answered calls of its prompt and model, the RESERVE_PERCENTILE-th (nearest rank) of the
    last RESERVE_CALLS of their real costs, at the batch price as their rows hold it; with fewer, max_tokens at the
    output price (reserve). Never more than that."""
    most = reserve(pol, model, max_tokens)
    costs = sorted(r[0] for r in conn.execute(
        """SELECT cost FROM llm_call WHERE prompt = ? AND model = ? AND batch_id IS NOT NULL AND cost IS NOT NULL
           ORDER BY id DESC LIMIT ?""", (prompt_name, model, RESERVE_CALLS)))
    if len(costs) < RESERVE_CALLS:
        return most
    return min(costs[math.ceil(RESERVE_PERCENTILE / 100 * len(costs)) - 1], most)


def check_budget(conn: sqlite3.Connection, job_id: int | None, prompt_name: str,
                 max_tokens: int, pol: dict, model: str, *, daily: bool = True, reserved: float | None = None,
                 console: bool = False) -> str | None:
    """Before a call: spent tokens plus this prompt's max_tokens against the
    job's ceiling (parks), and spent dollars plus max_tokens at the model's
    output price against the day's, with the console overdraft added for a job
    at CONSOLE_PRIORITY or more (defers to the next UTC midnight). daily False
    skips the day's: cli compare, whose rows go to its own scratch database
    (§2.1 Budget). The model's price entry is checked either way. With
    policy.page_read at `report` the page read is outside the job's ceiling, its
    own calls and what it spent, and still inside the day's (§2.6); the name reader's calls, the description
    read's and every decision call, OFF_CEILING, always are, replayed or not (#272, issue 734). An overnight job's day is
    its night: the Nightly switch's budget against the rows charged to the night, past it deferred to the
    next night's start, the day's ceiling and the overdraft not read. Returns the night the call
    is charged to, or None for the day's budget (§2.1 Budget, Overnight). `reserved`, a decision call's most (§3,
    Decisions): its input at a token per byte, since its output is free; the price entry is checked all the same.
    `console`, a call a console request makes itself with no job (Jev's form read in Fill this form, issue 554): the
    overdraft is added as for a console job."""
    job = None
    if job_id is not None:
        job = db.get(conn, "job", job_id)
        if job["started_at"] is None:
            raise ValueError(f"job {job_id} has never started; its ceiling counts from started_at (§2.1)")
        ceiling = knob(pol, "token_ceiling", job["kind"])
        outside = (PAGE_READ_PROMPTS if pol.get("page_read") == "report" else ()) + OFF_CEILING
        used = (spent(conn, since=job["started_at"], job_id=job_id, leaving_out=outside)
                + replayed_tokens(conn, job_id, leaving_out=OFF_CEILING))
        if prompt_name not in outside and used + max_tokens > ceiling:
            raise jobs.NeedsInput("token_ceiling",
                                  detail={"prompt": prompt_name, "spent": used, "ceiling": ceiling})
    most = reserve(pol, model, max_tokens)           # the whole price entry, before any call (§3)
    reserved = most if reserved is None else reserved
    cap = pol.get(SPEND_CAP)                         # only a benchmark's overlay sets it: what it printed as "at most" (§2.6)
    if cap is not None and (so_far := spent_cost(conn, pol, since="", night=EVERY) + rehearsed()) + reserved > cap:
        raise jobs.NeedsInput(SPEND_CAP, detail={"prompt": prompt_name, "spent": so_far, "cap": cap})
    stop = pol.get(SPEND_STOP)                       # a bench's stop at what it spent, no reserve: cap plus one call (issue 855)
    if stop is not None and (so_far := spent_cost(conn, pol, since="", night=EVERY) + rehearsed()) >= stop:
        raise jobs.NeedsInput(SPEND_CAP, detail={"prompt": prompt_name, "spent": so_far, "cap": stop})
    if not daily:
        return None
    if job is not None and job["overnight"]:
        n = nightly(conn, pol)                       # the switch's budget, counted from its window's start (#67)
        if n["budget"] is None:                      # the budget went while it ran: it waits, unclaimed, for one (§7)
            raise jobs.Defer(NIGHTLY_BUDGET, run_after=jobs._now(conn))
        night = jobs.current_night(n["start"])
        out = outstanding(conn, night)
        if spent_cost(conn, pol, night=night) + out + reserved > n["budget"]:
            # held while requests are out: lifted the same night once their reserves leave room (lift_held, issue 1014)
            raise jobs.Defer(NIGHTLY_BUDGET, run_after=jobs.next_night(n["start"]),
                             held={"night": night, "reserve": reserved} if out > 0 else None)
        if not take_room(conn, job_id, night, reserved, lambda: spent_cost(conn, pol, night=night) + outstanding(conn, night),
                         n["budget"]):   # another job's call took it since the look above
            raise jobs.Defer(NIGHTLY_BUDGET, run_after=jobs.next_night(n["start"]),
                             held={"night": night, "reserve": reserved} if outstanding(conn, night) > 0 else None)
        return night
    if "daily_cost_ceiling" not in pol:
        raise KeyError("policy has no daily_cost_ceiling (§7)")
    limit = pol["daily_cost_ceiling"]                # with the calls in flight counted beside the spend (take_room)
    if console or job is not None and job["priority"] >= jobs.CONSOLE_PRIORITY:
        if "console_overdraft" not in pol:
            raise KeyError("policy has no console_overdraft (§7)")
        limit += pol["console_overdraft"]
    day = budget_day(conn)

    def spent_today() -> float:                      # the day read at each look: a wait for room can pass 00:00 UTC
        nonlocal day
        day = budget_day(conn)
        return spent_cost(conn, pol, since=day[0]) + outstanding(conn, None)   # the day's requests still out, at their reserves (issue 2077)
    if not take_room(conn, job_id, None, reserved, spent_today, limit):   # held while requests are out: lifted the same day
        lifts = job is not None and outstanding(conn, None) > 0 and not repays_in_run(conn, job_id)   # (lift_held_day), unless
        raise jobs.Defer("daily_cost_ceiling", run_after=day[1],             # starting over would pay for its calls again (issue 2156)
                         held={"day": day[0], "reserve": reserved} if lifts else None)
    return None


IN_FLIGHT_LOOK = 1                                   # seconds between two looks while other jobs' calls hold the room left
IN_FLIGHT_WAIT = 300                                 # the longest a call waits for them, then its job is deferred as long


def in_flight(conn: sqlite3.Connection, night: str | None, besides: int) -> float:
    """What the other running jobs' model calls in flight may cost, charged to the night that began at `night`, or to the
    day for None: each one's reserve, kept in its job's result while it is out (§2.1 Budget; issue 2084)."""
    return conn.execute(
        f"""SELECT COALESCE(SUM(json_extract(result, '$.{jobs.IN_FLIGHT}.reserve')), 0) FROM job
            WHERE state = 'running' AND id != ? AND json_extract(result, '$.{jobs.IN_FLIGHT}.night') IS ?""",
        (besides, night)).fetchone()[0]


def take_room(conn: sqlite3.Connection, job_id: int | None, night: str | None, reserved: float, spent_: Callable[[], float],
              limit: float) -> bool:
    """Room for a call under a budget's `limit` (§2.1 Budget; issue 2084): False when what is spent and its reserve pass
    it. A job's call counts the other running jobs' calls in flight too, and takes its room in one transaction, so
    several pages at once never each take the same last dollars; log_call gives it back with the call's row. While only
    the calls in flight stand in the way, it waits for them, a look every IN_FLIGHT_LOOK seconds, since most cost far
    less than they reserve; past IN_FLIGHT_WAIT its job is deferred that long as CALLS_IN_FLIGHT, never to the next
    budget, unless this run has paid for a call (paid_in_run): a deferred job starts over and would pay for it again, so
    it waits on (issue 2111). A call with no job counts only what is spent, as before."""
    waited = 0
    while True:
        with db.transaction(conn):
            total = spent_() + reserved
            if total > limit:
                return False
            if job_id is None:
                return True
            if total + in_flight(conn, night, job_id) <= limit:
                conn.execute(f"""UPDATE job SET result = json_set(CASE WHEN json_valid(result) AND json_type(result) = 'object'
                                                                       THEN result ELSE '{{}}' END, '$.{jobs.IN_FLIGHT}', json(?))
                                 WHERE id = ? AND state = 'running'""",
                             (json.dumps({"reserve": reserved, "night": night}), job_id))
                return True
        jobs.stop_point(conn, job_id)                # a cancel is seen while it waits (§2.1, Cancelling)
        if waited >= IN_FLIGHT_WAIT and not paid_in_run(conn, job_id):
            raise jobs.Defer(CALLS_IN_FLIGHT, run_after=jobs._now(conn, IN_FLIGHT_WAIT))
        time.sleep(IN_FLIGHT_LOOK)
        waited += IN_FLIGHT_LOOK


def rehearsed() -> float:
    """What a rehearsal's calls would have cost, its stand-in's `would` (issue 1300): the spend its cap is held to, since
    its rows carry none. 0 outside a rehearsal."""
    return float(getattr(REHEARSAL, "would", 0) or 0) if REHEARSAL is not None else 0.0


def budget_day(conn: sqlite3.Connection) -> tuple[str, str]:
    """The day the daily ceiling counts: 00:00 UTC today and the next 00:00 UTC (§2.1 Budget)."""
    return tuple(conn.execute(
        "SELECT strftime('%Y-%m-%dT00:00:00Z', 'now'), strftime('%Y-%m-%dT00:00:00Z', 'now', '+1 day')").fetchone())


def timeout_cost(pol: dict, model: str, parts: list[str], ttl: str | None, max_tokens: int) -> float:
    """The most a timed-out call could have cost: every SDK_TRIES request billed, each
    with a token per byte of input, the part above a cache mark at its write rate, and all
    of max_tokens. No token can be shorter than a byte (§2.1 Budget)."""
    prices = price(pol, model)
    above, below = parts if len(parts) == 2 else ("", parts[0])
    write = CACHE_1H_FACTOR * prices["input"] if ttl == "1h" else prices["cache_write"]
    return SDK_TRIES * (len(above.encode()) * write + len(below.encode()) * prices["input"]
                        + max_tokens * prices["output"]) / 1_000_000


SPEND_CAP = "spend_cap"                              # a benchmark's own limit, in its overlay, never a §7 knob (§2.6); the reason it parks with
SPEND_STOP = "spend_stop"                            # a benchmark's own stop, in its overlay: no call starts once the run has spent it, so
                                                     # the run spends at most it plus the one call in flight; parks as SPEND_CAP (issue 855)
PER_POSTING_ROWS = 50                                # the triage calls, and the check calls, per_posting averages over (§5)


def _mean_cost(conn: sqlite3.Connection, prompt: str) -> tuple[float | None, str | None]:
    """The mean cost of the latest PER_POSTING_ROWS calls of a prompt made for
    a job with a cost above 0, and the oldest one's created_at; (None, None)
    when there is none."""
    rows = conn.execute(
        """SELECT cost, created_at FROM llm_call WHERE prompt = ? AND job_id IS NOT NULL AND cost > 0
           ORDER BY id DESC LIMIT ?""", (prompt, PER_POSTING_ROWS)).fetchall()
    return (sum(r[0] for r in rows) / len(rows), rows[-1][1]) if rows else (None, None)


def posting_cost(conn: sqlite3.Connection) -> float | None:
    """The mean cost of triaging a posting with its evidence check included, as Activity's budget reads it (§5): the
    mean of the latest triage calls made for a job, plus the mean of the latest check calls made for a job times the
    ratio of check calls to triage calls since the oldest of those triage calls. None until a triage call for a job
    has recorded a cost above 0."""
    per_posting, oldest = _mean_cost(conn, "triage")
    if per_posting is not None:
        per_check, _ = _mean_cost(conn, "evidence_check")
        if per_check is not None:
            counts = dict(conn.execute(
                """SELECT prompt, count(*) FROM llm_call WHERE prompt IN ('triage', 'evidence_check')
                   AND job_id IS NOT NULL AND created_at >= ? GROUP BY prompt""", (oldest,)).fetchall())
            per_posting += per_check * counts.get("evidence_check", 0) / counts["triage"]
    return per_posting


def budget(conn: sqlite3.Connection, pol: dict) -> dict:
    """Activity's budget (§5), in dollars: today's spending and calls against
    the day's ceiling, the mean cost of triaging a posting with its evidence
    check included, and how many more postings the rest of today admits under
    §2.1's rule. per_posting is the mean of the latest triage calls made for a
    job, plus the mean of the latest check calls made for a job times the
    ratio of check calls to triage calls since the oldest of those triage
    calls. per_posting and fit are None until a triage call for a job has
    recorded a cost above 0."""
    since, resets_at = budget_day(conn)
    dollars = spent_cost(conn, pol, since=since)     # the sum the ceiling check uses (§2.1 Budget)
    calls = conn.execute("SELECT count(*) FROM llm_call WHERE created_at >= ? AND night_of IS NULL", (since,)).fetchone()[0]
    if "daily_cost_ceiling" not in pol:
        raise KeyError("policy has no daily_cost_ceiling (§7)")
    if "console_overdraft" not in pol:
        raise KeyError("policy has no console_overdraft (§7)")
    ceiling = pol["daily_cost_ceiling"]
    per_posting = posting_cost(conn)
    fit = None
    if per_posting is not None:
        room = (ceiling - reserve(pol, knob(pol, "models", "triage"), knob(pol, "max_tokens", "triage")) - dollars
                - outstanding(conn, None))           # as the ceiling check counts it (issue 2077)
        fit = math.floor(room / per_posting) + 1 if room >= 0 else 0   # per_posting is positive: zero costs are left out
    return {"since": since, "resets_at": resets_at, "spent": dollars, "ceiling": ceiling,
            "overdraft": pol["console_overdraft"], "calls": calls,
            "per_posting": per_posting, "fit": fit}


def night(conn: sqlite3.Connection, pol: dict) -> dict:
    """Activity's night (§5), in dollars: the switch (`on`, `window` {start, end} local), the latest window start at
    or before now, when that window ends, the next start, the budget and what the night's rows spent of it, its
    overnight jobs counted (db.night_counts), the postings it didn't reach (db.unreached), and its batch rounds
    (night_batches). With no budget the times and the budget are None and the counts read no night. Beside them, for
    the morning report's reason when nothing ran (issue 323): `queued`, whether the worker queued that night's run
    (nightly.queued_night is its start, so the switch was on inside its window), `night_poller`, the knob's value now,
    and `poller`, the poller's postings untried since that start (db.night_poller_count); with no budget, false, the
    knob and 0."""
    n = nightly(conn, pol)
    head = {"on": n["on"], "window": {"start": n["start"], "end": n["end"]}, "night_poller": night_poller_said(pol)}
    if n["budget"] is None:
        return {**head, "start": None, "ends": None, "next_start": None, "budget": None, "spent": 0,
                "triaged": {v: 0 for v in db.VERDICTS}, "tailored": 0, "reviewed": 0, "drafted": 0, "parked": [], "failed": 0,
                "last_finished": None, "budget_reached_at": None, "queued": False, "poller": 0,
                "waiting": db.night_waiting(conn),
                "unreached": db.unreached(conn), "batches": {"rounds": 0, "median_minutes": None, "half_price": None,
                                                              "unused": 0, "unused_cost": 0}}
    t = tonight(conn, pol)
    start, ends = t["night"], t["ends"]
    return {**head, "start": start, "ends": ends, "next_start": tonight_start(t), "budget": n["budget"],
            "spent": spent_cost(conn, pol, night=start), **db.night_counts(conn, start, ends),
            "unreached": db.unreached(conn, ends), "batches": night_batches(conn, start),
            "queued": n["queued_night"] == start, "poller": db.night_poller_count(conn, start)}


def night_progress(conn: sqlite3.Connection, pol: dict | None = None) -> dict | None:
    """How far tonight's run has come (§5, Progress; §5, GET /api/nightly; issue 457), while it is on: the night open
    (the switch on, a budget set, now inside its window) and its run queued (nightly.queued_night is its start); else
    None. Every number is read from the rows the worker writes as it goes, and none changes a decision:

    - `read`: the postings the night has triaged, Activity's night's `triaged` added up (db.night_counts);
    - `to_read`: `read` and the postings the rest of the night's budget can still reach, about: those ahead of it (its
      triages queued, running or waiting for a batch, yours ready and not yet queued, db.night_ready, and the poller's
      untried ones, db.night_poller_count, while policy.night_poller is on), at most the budget left, less what its
      unanswered batch requests may cost (outstanding), over the mean cost of triaging a posting (posting_cost); all of
      them while no triage has a cost yet;
    - `round`, the night's batches of postings queued so far: one for yours, once any of yours was queued tonight, and
      one for each jobs.NIGHT_POLLER_BATCH of the poller's postings, counted up; at least 1;
    - `rounds`, `round` and the poller's batches still to come, the poller's postings the budget can reach beyond those
      queued and yours, in batches of jobs.NIGHT_POLLER_BATCH;
    - `spent`, the night's dollars, as Activity's night's `spent` (spent_cost);
    - `reserved`, the dollars its unanswered batch requests may still cost (outstanding), and `requests`, {read,
      to_read}: the night's batch requests answered, and those stored or sent and not yet answered (issue 1503);
    - `deferred`, its jobs put off and until when (night_deferred, issue 1503)."""
    pol = _policy_or_empty() if pol is None else pol
    t = tonight(conn, pol)
    if not t["open"] or t["queued_night"] != t["night"]:
        return None
    start, ends = t["night"], t["ends"]
    read = sum(db.night_counts(conn, start, ends)["triaged"].values())
    yours, theirs, live = conn.execute(              # the night's triages: started tonight, or still to run
        """SELECT COUNT(CASE WHEN priority >= ? THEN 1 END), COUNT(CASE WHEN priority < ? THEN 1 END),
                  COUNT(CASE WHEN state IN ('queued', 'running', 'waiting') THEN 1 END)
           FROM job WHERE overnight = 1 AND kind = 'triage_posting'
             AND (started_at >= ? OR state IN ('queued', 'running', 'waiting'))""",
        (jobs.CONSOLE_PRIORITY, jobs.CONSOLE_PRIORITY, start)).fetchone()
    ready = len(db.night_ready(conn, start))
    poller = db.night_poller_count(conn, start) if night_poller_said(pol) else 0
    ahead = live + ready + poller
    spent = spent_cost(conn, pol, night=start)
    answered, out, reserved = _night_requests(conn, start)
    left = t["budget"] - spent - reserved
    per_posting = posting_cost(conn)
    reach = ahead if per_posting is None else min(ahead, max(0, math.floor(left / per_posting)))
    batch = jobs.NIGHT_POLLER_BATCH
    round_ = max(1, (1 if yours else 0) + math.ceil(theirs / batch))
    more = min(poller, max(0, reach - live - ready))
    return {"round": round_, "rounds": round_ + math.ceil(more / batch), "read": read, "to_read": read + reach,
            "spent": spent, "reserved": reserved, "requests": {"read": answered, "to_read": out},
            "deferred": night_deferred(conn, start, room=left + reserved)}


def _night_requests(conn: sqlite3.Connection, night: str) -> tuple[int, int, float]:
    """The night's batch requests in one pass (issue 1503): how many a call answered, how many are out, stored or sent
    and not yet answered, and the reserves of those out, as `outstanding` adds them."""
    return tuple(conn.execute(
        f"""SELECT COUNT(CASE WHEN state IN ('done', 'used') AND llm_call_id IS NOT NULL THEN 1 END),
                   COUNT(CASE WHEN state IN {OUTSTANDING} THEN 1 END),
                   COALESCE(SUM(CASE WHEN state IN {OUTSTANDING} THEN reserve END), 0)
            FROM batch_request WHERE night_of = ?""", (night,)).fetchone())


def night_deferred(conn: sqlite3.Connection, night: str, *, room: float) -> list[dict]:
    """The overnight jobs a run put off that can't be claimed yet (§2.1 Budget, Connection errors; §5, Progress; issue
    1503), one entry a reason, most jobs first: {reason, said, jobs, until}, `said` the reason in words
    (plain.deferred_said) and `until` the time by which every one of them may run. A job the night's budget held while
    requests were out (Defer.held) goes on the same night once their reserves free enough (lift_held), so while its own
    reserve is at most `room`, the budget less what is spent, the reserves of the requests out not taken off, `until` is
    None: an answer, not a time. One whose reserve is more can't go on tonight whatever is answered (issue 1557)."""
    rows = conn.execute(
        f"""SELECT reason, held, COUNT(*) AS jobs, MAX(run_after) AS until FROM (
              SELECT json_extract(result, '$.reason') AS reason, run_after,
                     COALESCE(json_extract(result, '$.night') = ? AND json_extract(result, '$.reserve') <= ?, 0) AS held
              FROM job WHERE state = 'queued' AND overnight = 1 AND run_after > {db.NOW}
                AND json_extract(result, '$.reason') IS NOT NULL)
            GROUP BY reason, held ORDER BY jobs DESC, reason, held""", (night, room)).fetchall()
    return [{"reason": r["reason"], "said": plain.deferred_said(r["reason"], held=bool(r["held"])), "jobs": r["jobs"],
             "until": None if r["held"] else r["until"]} for r in rows]


def _policy_or_empty() -> dict:
    """The policy, or {} when it can't be read: a read never fails on it."""
    try:
        return policy()
    except Exception:
        return {}


def log_call(conn: sqlite3.Connection, *, job_id: int | None, prompt: str, prompt_hash: str,
             model: str, tokens_in: int | None, tokens_out: int | None, input_hash: str | None = None,
             cache_read_tokens: int | None = None, cache_write_tokens: int | None = None,
             cost: float | None = None, effort: str | None = None, cache_write_1h_tokens: int | None = None,
             timeout_cost: float | None = None, night_of: str | None = None, thinking: str | None = None,
             schema_hash: str | None = None, batch_id: int | None = None, thinking_tokens: int | None = None,
             gateway_cost: float | None = None) -> int:
    """Write the llm_call row (§1) and return its id. call() always passes
    input_hash and the effort and thinking it sent, the cache counts and cost with any tokens, the
    thinking tokens when the usage or recording gave them, and timeout_cost for a timed-out request;
    a batch's result names its batch and passes its thinking tokens the same way (§2.1, §3); a decision call
    (`decide`) passes the gateway's own cost beside its policy-priced one (§3, Decisions). The row is written in a
    transaction, so a patient connection waits out the other writers at its BEGIN rather than losing a paid call's row
    to the five-second busy_timeout, and a call inside an open transaction joins it (issue 558). Under a rehearsal
    (REHEARSAL, issue 1300) no row carries a cost: nothing was spent. The same transaction gives back the room the job's
    call held while it was out (take_room, issue 2084); a batch's result, no call in flight, leaves it."""
    if REHEARSAL is not None:
        cost = timeout_cost = gateway_cost = None
    with db.transaction(conn):
        if job_id is not None and batch_id is None:
            conn.execute(f"""UPDATE job SET result = json_remove(result, '$.{jobs.IN_FLIGHT}') WHERE id = ? AND state = 'running'
                             AND json_extract(result, '$.{jobs.IN_FLIGHT}') IS NOT NULL""", (job_id,))
        return db.insert(conn, "llm_call", {"job_id": job_id, "prompt": prompt, "prompt_hash": prompt_hash,
                                            "model": model, "tokens_in": tokens_in, "tokens_out": tokens_out,
                                            "input_hash": input_hash, "cache_read_tokens": cache_read_tokens,
                                            "cache_write_tokens": cache_write_tokens, "cost": cost, "effort": effort,
                                            "cache_write_1h_tokens": cache_write_1h_tokens, "timeout_cost": timeout_cost,
                                            "night_of": night_of, "thinking": thinking, "schema_hash": schema_hash,
                                            "thinking_tokens": thinking_tokens,
                                            **({"batch_id": batch_id} if batch_id is not None else {}),
                                            **({"gateway_cost": gateway_cost} if gateway_cost is not None else {})})


def mark_answered(conn: sqlite3.Connection, call_id: int | None, answered: bool) -> None:
    """`llm_call.answered` on a call's row once its reply is read (migration 52, issue 890): 1 for a reply that ended
    end_turn and passed its schema, or a decision call's read as a decision, 0 for one that came back and didn't. A row
    with no reply keeps NULL. The bench reads it before the first paid run of a prompt (§2.6, The first paid run)."""
    if call_id is not None:
        conn.execute("UPDATE llm_call SET answered = ? WHERE id = ?", (1 if answered else 0, call_id))


def replay_key(model: str, filled: str, effort: str | None = None, thinking: str | None = None) -> str:
    """A recording's name: the model, the effort and the thinking mode when either is sent, and
    the whole filled prompt, so a different effort or thinking is a different recording (§3).
    With neither, the key is the one it always was."""
    head = f"{model}\n{effort}" if effort else model
    if thinking:
        head = f"{head}\nthinking={thinking}"
    return hashlib.sha256(f"{head}\n{filled}".encode()).hexdigest()[:16]


def recording_path(root: Path, prompt_name: str, model: str, filled: str, effort: str | None = None, thinking: str | None = None) -> Path:
    return Path(root) / prompt_name / f"{replay_key(model, filled, effort, thinking)}.json"


# ---------------------------------------------------------------- replies that broke, kept and replayed (issue 1300)
#
# A request that got no reply, or an error reply, is kept and replayed as what it was: a Claude recording holding
# `error` {status, body} raises the SDK's own error for that status, and `error` {kind: timeout | connection} its
# timeout or connection error, through the same branch a live failure takes (its row, the connection count, the 429
# flag); an outside or decision recording holding `error` {kind} goes through the branch of no reply from the gateway.
# A paid bench run keeps every reply raw under KEEP_DIR, its replies/ folder, one file a reply in the order they came,
# so a reply that broke a run can become a test (tools/reply_fixture.py).

def error_said(error: Exception) -> dict | None:
    """A failed request as a recording keeps it, `error` {status, body} or {kind, detail}; None for an error that is
    neither an HTTP reply, a timeout nor a connection error (§3)."""
    status = getattr(error, "status_code", None)
    if is_http_reply(error) and isinstance(status, int):
        return {"status": status, "body": getattr(error, "body", None)}
    if is_timeout(error) or _is_httpx(error, "TimeoutException"):
        return {"kind": "timeout", "detail": str(error)[:300]}
    if is_connection_error(error) or _is_httpx(error, "HTTPError"):
        return {"kind": "connection", "detail": str(error)[:300]}
    return None


def _is_httpx(error: Exception, name: str) -> bool:
    kind = getattr(sys.modules.get("httpx"), name, None)
    return kind is not None and isinstance(error, kind)


def replayed_error(got: dict, gateway: bool = False) -> Exception | None:
    """The error a recording of a failed request stands for, None for a reply (issue 1300): for Claude the SDK's own
    error by status, timeout or connection; for the gateway (`gateway`) httpx's timeout or connection error, an error
    status being a reply the gateway's branch reads itself."""
    err = got.get("error")
    if not isinstance(err, dict):
        return None
    import httpx
    url = OUTSIDE_URL if gateway else f"{BASE_URL}/v1/messages"
    request = httpx.Request("POST", url)
    detail = str(err.get("detail") or "replayed")
    if gateway:
        return httpx.ReadTimeout(detail, request=request) if err.get("kind") == "timeout" else \
            httpx.ConnectError(detail, request=request)
    import anthropic
    if err.get("kind") == "timeout":
        return anthropic.APITimeoutError(request=request)
    if err.get("kind") == "connection":
        return anthropic.APIConnectionError(message=detail, request=request)
    status, body = int(err["status"]), err.get("body")
    response = httpx.Response(status, request=request, json=body)
    message = f"Error code: {status} - {body}"
    try:
        from anthropic._error_classes import make_status_error
        return make_status_error(message, body=body, response=response)
    except ImportError:                              # an SDK without the table: its classes by status alone
        name = {400: "BadRequestError", 401: "AuthenticationError", 403: "PermissionDeniedError", 404: "NotFoundError",
                409: "ConflictError", 422: "UnprocessableEntityError", 429: "RateLimitError"}.get(status)
        kind = getattr(anthropic, name or "", None) or (anthropic.InternalServerError if status >= 500
                                                        else anthropic.APIStatusError)
        return kind(message, response=response, body=body)


def keep_reply(api: str, prompt_name: str, model: str, filled: str | None, got: dict, effort: str | None = None,
               thinking: str | None = None, key: str | None = None) -> None:
    """One reply kept raw under KEEP_DIR (a paid bench run's replies/, issue 1300): KEEP_DIR/<prompt>/<n>-<key>.json,
    n its place among the prompt's replies, holding the api (claude, gateway, decide or batch), the prompt, the model,
    the effort and thinking sent, the replay key and the reply as a recording holds it. A failed write never stops the
    run: the row is written already."""
    if KEEP_DIR is None:
        return
    try:
        folder = Path(KEEP_DIR) / prompt_name
        folder.mkdir(parents=True, exist_ok=True)
        key = key or (replay_key(model, filled, effort, thinking) if filled is not None else "unkeyed")
        n = sum(1 for _ in folder.glob("*.json")) + 1
        (folder / f"{n:04d}-{key}.json").write_text(json.dumps({
            "api": api, "prompt": prompt_name, "model": model, "effort": effort, "thinking": thinking, "key": key,
            "got": got}, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    except OSError:
        pass


@contextlib.contextmanager
def keeping(folder: Path | None):
    """Every reply of the block kept raw under `folder` (KEEP_DIR, issue 1300); None keeps none."""
    global KEEP_DIR
    previous, KEEP_DIR = KEEP_DIR, (Path(folder) if folder is not None else None)
    try:
        yield
    finally:
        KEEP_DIR = previous


@contextlib.contextmanager
def rehearsing(stand_in):
    """Every call of the block answered by `stand_in` (REHEARSAL, bench-whole --rehearse, issue 1300): nothing is sent,
    no key is read and no row carries a cost. `stand_in` answers claude(prompt, model=, reply=, fields=, filled=,
    max_tokens=), outside(prompt, model=, reply=, body=, max_tokens=) and decide(prompt, model=, body=), each with a
    reply in the shape its recording holds."""
    global REHEARSAL
    previous, REHEARSAL = REHEARSAL, stand_in
    try:
        yield stand_in
    finally:
        REHEARSAL = previous


def sample_of(schema: dict):
    """The plainest value a JSON schema takes (issue 1300): an enum's first value, "" for a string, 0, false, [] for an
    array, and an object with each property's plainest value; for anyOf, its first branch that is not null."""
    if "enum" in schema:
        return schema["enum"][0]
    if "const" in schema:
        return schema["const"]
    if "anyOf" in schema:
        options = [o for o in schema["anyOf"] if o.get("type") != "null"] or schema["anyOf"]
        return sample_of(options[0])
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), "null")
    if kind == "object" or "properties" in schema:
        return {k: sample_of(v) for k, v in (schema.get("properties") or {}).items()}
    return {"string": "", "integer": 0, "number": 0, "boolean": False, "array": [], "null": None}.get(kind, "")


# The keywords left out of a structured-output schema (§3): the limits the API refuses or doesn't
# enforce, which the reply model checks on every reply all the same, and description and title,
# which would carry Python docstrings to the model: no prompt text lives in Python. A keyword is
# dropped only where it is a keyword; a property keeps its name whatever it is.
SCHEMA_DROPPED = ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
                  "minLength", "maxLength", "minItems", "maxItems", "default", "title", "description")


def output_schema(reply: "type[BaseModel]") -> dict:
    """The reply model as the JSON schema output_config.format sends (§3): every $ref written out in
    place, every object closed (additionalProperties false) with every property required, and the
    keywords in SCHEMA_DROPPED left out wherever they are keywords. A recursive model, or a field whose
    object is open (a dict field, whose additionalProperties would hold a schema), raises ValueError:
    the API refuses both."""
    whole = reply.model_json_schema(mode="validation")
    defs = whole.pop("$defs", {})

    def inline(node, seen):
        if isinstance(node, list):
            return [inline(n, seen) for n in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            name = node["$ref"].rsplit("/", 1)[-1]
            if name in seen:
                raise ValueError(f"{reply.__name__} is recursive through {name}: structured outputs refuse it (§3)")
            return inline(defs[name], seen | {name})
        out = {}
        for key, value in node.items():
            if key == "properties":                  # names, never keywords: each keeps its name
                out[key] = {name: inline(sub, seen) for name, sub in value.items()}
            elif key not in SCHEMA_DROPPED:
                out[key] = inline(value, seen)
        if out.get("type") == "object" or "properties" in out:
            extra = node.get("additionalProperties")
            if isinstance(extra, dict) or ("properties" not in node and extra is not False):
                raise ValueError(f"{reply.__name__} has a mapping field, an object open to any key: structured outputs refuse it (§3)")
            out["type"] = "object"
            out["properties"] = out.get("properties", {})
            out["required"] = list(out["properties"])
            out["additionalProperties"] = False
        return out
    return inline(whole, frozenset())


def schema_hash(schema: dict | None) -> str | None:
    """The sent schema's 16-hex SHA-256, as llm_call.schema_hash holds it; None when none is sent (§1, §3)."""
    if schema is None:
        return None
    return hashlib.sha256(json.dumps(schema, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


def fit_enums(value, schema: dict):
    """The reply with each string the schema lists as an enum value, but in another case, written in
    the schema's case: structured outputs don't guarantee an enum's casing (§3). Anything else is kept."""
    if isinstance(value, str):
        for option in [schema, *schema.get("anyOf", [])]:
            for allowed in option.get("enum", []):
                if isinstance(allowed, str) and allowed != value and allowed.casefold() == value.casefold():
                    return allowed
        return value
    if isinstance(value, list):
        items = schema.get("items") or next((o["items"] for o in schema.get("anyOf", []) if "items" in o), {})
        return [fit_enums(v, items) for v in value]
    if isinstance(value, dict):
        props = schema.get("properties") or next((o["properties"] for o in schema.get("anyOf", []) if "properties" in o), {})
        return {k: fit_enums(v, props.get(k, {})) for k, v in value.items()}
    return value


class InvalidReply(ValueError):
    """A model's reply that holds no usable JSON: the retry rule (§3)."""


def extract_json(text: str) -> dict:
    """The JSON object in a reply: inside a ```json fence when there is one, otherwise from the first {. The first
    complete object is taken and anything after it set aside (`split_json`). Anything else raises InvalidReply (§3)."""
    return split_json(text)[0]


def split_json(text: str) -> tuple[dict, str]:
    """(the reply's first complete JSON object, the text after it, stripped): a reply that holds its JSON and then more
    words, a note or a second object, parses to the JSON, and its trailing text is returned to be kept, never lost
    (§3; issue 1272). Inside a ```json fence when there is one, the text after the fence trailing too; otherwise from
    the first {. A reply with no object, or one that is not JSON from its start, raises InvalidReply."""
    if m := FENCE.search(text):
        candidate, after = m[1], text[m.end():]
        start = len(candidate) - len(candidate.lstrip())
    else:
        candidate, after = text, ""
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end < start:
            raise InvalidReply(f"the reply holds no JSON object: {text[:500]!r}")   # a refusal shows what the model said
    try:
        value, stop = json.JSONDecoder().raw_decode(candidate, start)
    except json.JSONDecodeError as e:
        raise InvalidReply(f"the reply is not JSON: {e}") from None
    if not isinstance(value, dict):
        raise InvalidReply(f"the reply is JSON {type(value).__name__}, not an object")
    rest = "\n".join(part.strip() for part in (candidate[stop:], after) if part.strip())
    return value, rest


@functools.cache
def client():
    """The process's one Anthropic client, built on the first live call: the
    pipeline's own key and BASE_URL passed explicitly, the SDK's default
    retries, a 600 s timeout (§3). HIDDEN_ENV is out of the environment while
    the SDK builds it, so neither can fill an argument the SDK sees as None."""
    key = os.environ.get(KEY_ENV)
    if not key:
        raise RuntimeError(f"{KEY_ENV} is not set (§7)")
    import anthropic
    hidden = {name: os.environ.pop(name) for name in HIDDEN_ENV if name in os.environ}
    try:
        return anthropic.Anthropic(api_key=key, base_url=BASE_URL, timeout=TIMEOUT)
    finally:
        os.environ.update(hidden)


SDK_TRIES = 3                                        # one request and the SDK's two default retries, each of which can be billed (§2.1, §3)
CONNECTION_DEFER = 300                               # seconds a connection error defers a job with nothing paid in its run (§2.1)
connection_failures = 0                              # requests failed on the connection since the last reply; the worker reads it (§2.1)
rate_limited = False                                 # a 429 came back since the last pause; a triage slot reads it (§2.1, Lanes)


def is_connection_error(error: Exception) -> bool:
    """A connection error or timeout, after the SDK's own retries (§2.1). APITimeoutError is an
    APIConnectionError. An unimported SDK raised nothing."""
    kind = getattr(sys.modules.get("anthropic"), "APIConnectionError", None)
    return kind is not None and isinstance(error, kind)


def is_http_reply(error: Exception) -> bool:
    """An HTTP response, an error one included: the API answered, so the connection is up (§2.1)."""
    anthropic = sys.modules.get("anthropic")
    kinds = tuple(k for k in (getattr(anthropic, "APIStatusError", None), getattr(anthropic, "APIResponseValidationError", None)) if k)
    return bool(kinds) and isinstance(error, kinds)


def is_rate_limit(error: Exception) -> bool:
    """A 429, after the SDK's own retries: the API's rate limit (§2.1, Lanes)."""
    return is_http_reply(error) and getattr(error, "status_code", None) == 429


def is_timeout(error: Exception) -> bool:
    """A timed-out request, which may have been billed (§2.1 Budget). An unimported SDK raised nothing."""
    kind = getattr(sys.modules.get("anthropic"), "APITimeoutError", None)
    return kind is not None and isinstance(error, kind)


FREE_TO_REPAY = ("jev_gate", "jev_fields", "jev_options")   # a call a free deferral may repay: a fraction of a cent (§2.1; issues 528, 554, 1791)


def paid_in_run(conn: sqlite3.Connection, job_id: int) -> bool:
    """Has this job's current run a priced call, other than one FREE_TO_REPAY? Counted from its started_at, as its
    ceiling is (§2.1). Jev's gate before a triage costs a fraction of a cent, so a triage whose Claude call can't
    connect still defers free after it (issue 528)."""
    started = db.get(conn, "job", job_id)["started_at"]
    return conn.execute(f"""SELECT 1 FROM llm_call WHERE job_id = ? AND created_at >= ? AND cost IS NOT NULL
                            AND prompt NOT IN ({', '.join('?' * len(FREE_TO_REPAY))}) LIMIT 1""",
                        (job_id, started, *FREE_TO_REPAY)).fetchone() is not None


def repays_in_run(conn: sqlite3.Connection, job_id: int) -> bool:
    """Would this job's current run, started over, pay for a Claude or outside call again (§2.1 Budget; issue 2156)? One
    whose reply a batch request keeps is replayed for nothing, and a decision call costs a fraction of a cent, asked
    again on each run a batch wakes anyway."""
    started = db.get(conn, "job", job_id)["started_at"]
    return conn.execute(f"""SELECT 1 FROM llm_call WHERE job_id = ? AND created_at >= ? AND cost IS NOT NULL
                            AND prompt NOT IN ({', '.join('?' * len(DECISION_PROMPTS))})
                            AND id NOT IN (SELECT llm_call_id FROM batch_request WHERE job_id = ? AND llm_call_id IS NOT NULL
                                           AND state = 'done') LIMIT 1""",
                        (job_id, started, *DECISION_PROMPTS, job_id)).fetchone() is not None


def is_api_error(error: Exception) -> bool:
    """Did the model's API raise this? An unimported SDK raised nothing (§2.6)."""
    anthropic = sys.modules.get("anthropic")
    return anthropic is not None and isinstance(error, anthropic.APIError)


def request_params(model: str, blocks: list[dict], max_tokens: int, effort: str | None = None,
                   thinking: str | None = None, schema: dict | None = None) -> dict:
    """One request's parameters, as messages.create takes them and as a batch carries each request: output_config
    only when the prompt has an effort or a schema, thinking only when the prompt pins it (§3)."""
    config = {**({"effort": effort} if effort else {}), **({"format": {"type": "json_schema", "schema": schema}} if schema else {})}
    return {"model": model, "max_tokens": max_tokens, "messages": [{"role": "user", "content": blocks}],
            **({"output_config": config} if config else {}), **({"thinking": {"type": thinking}} if thinking else {})}


def reply_of(response, model: str, effort: str | None = None, ttl: str | None = None, thinking: str | None = None) -> dict:
    """A message as a recording holds it, from messages.create or a batch's succeeded result. The 1-hour writes come
    from the usage split, or, with none, all the writes when the block asked for an hour (§3)."""
    usage = response.usage
    writes = usage.cache_creation_input_tokens or 0
    split = getattr(usage, "cache_creation", None)
    hour = (getattr(split, "ephemeral_1h_input_tokens", 0) or 0) if split is not None else (writes if ttl == "1h" else 0)
    thought = getattr(getattr(usage, "output_tokens_details", None), "thinking_tokens", None)   # part of output_tokens, never added to it
    return {"model": model, **({"effort": effort} if effort else {}), **({"thinking": thinking} if thinking else {}),
            "text": "".join(b.text for b in response.content if b.type == "text"),
            "stop_reason": response.stop_reason,
            "tokens_in": usage.input_tokens,
            "cache_read_tokens": usage.cache_read_input_tokens or 0,
            "cache_write_tokens": writes,
            "cache_write_1h_tokens": hour,
            "tokens_out": usage.output_tokens,
            **({"thinking_tokens": thought} if thought is not None else {}),
            **(stopped_why(response) if response.stop_reason not in ("end_turn", "max_tokens") else {})}


def stopped_why(response) -> dict:
    """What a reply that stopped for a reason step 4 has no use for (a refusal among them) says about why (issue 872):
    the API's `stop_details`, as a dict or None, and each thinking block's kind and length, never its text. The reply's
    text so far is the recording's `text` already."""
    details = getattr(response, "stop_details", None)
    if details is not None and hasattr(details, "model_dump"):
        details = details.model_dump(mode="json")
    blocks = []
    for b in response.content or []:
        if b.type == "thinking":
            blocks.append({"type": "thinking", "chars": len(getattr(b, "thinking", "") or "")})
        elif b.type == "redacted_thinking":
            blocks.append({"type": "redacted_thinking", "chars": len(getattr(b, "data", "") or "")})
    return {"stop_details": details if isinstance(details, dict) or details is None else str(details),
            "thinking_blocks": blocks}


def send(api, model: str, blocks: list[dict], max_tokens: int, effort: str | None = None, ttl: str | None = None,
         thinking: str | None = None, schema: dict | None = None) -> dict:
    """One live request at the standard price; the reply as a recording holds it (§3)."""
    response = api.messages.create(**request_params(model, blocks, max_tokens, effort, thinking, schema))
    return reply_of(response, model, effort, ttl, thinking)


# ------------------------------------------------------------- the batches, the night's and the day's (§2.1, Batches, day and night)

BATCH_WAIT, BATCH_CUTOFF = 60, 120                   # minutes: policy.batch_wait's and batch_cutoff's when absent (§7)
ROUND_AFTER = 120                                    # seconds after the oldest pending request a round goes anyway
CHECK_EVERY = 60                                     # seconds between two looks at a batch in flight
GIVE_UP_HOURS = 24                                   # a canceled batch not ended this long after its send is no longer read
CANCEL_GRACE = 10                                    # minutes a canceled batch's requests may still end before they go at the standard price
LEAD_WARM = 55                                       # minutes a reply of an hour's cached block keeps it warm: no lead for it (#139)
SHORT_WARM = 4                                       # the same for a block of the API's five minutes (issue 2054)
LEAD_LATE = 10                                       # minutes after its send a lead not ended holds no request (issue 2175)
OUTSTANDING = ("pending", "sent")                    # a request stored and not yet answered
_RUN: dict = {"job": None, "seq": Counter(), "replayed": []}   # the job's run in this process: its requests' order
_CHECKED: dict[int, dt.datetime] = {}               # batch row id -> when this process last looked at it


def looks() -> dict[str, str]:
    """When each batch in flight was last looked at, by its row's id, for the next worker's round (worker.batch_round)."""
    return {str(batch_id): at.isoformat() for batch_id, at in sorted(_CHECKED.items())}


def take_looks(found: dict[str, str]) -> None:
    """Start a round from the last worker's looks (looks), in place of this process's own, which may be older."""
    _CHECKED.clear()
    _CHECKED.update({int(batch_id): dt.datetime.fromisoformat(at) for batch_id, at in found.items()})


def batch_knobs(pol: dict) -> tuple[bool, int, int]:
    """(policy.batch, batch_wait, batch_cutoff): off, 60 and 120 minutes when absent (§7)."""
    wait, cutoff = pol.get("batch_wait", BATCH_WAIT), pol.get("batch_cutoff", BATCH_CUTOFF)
    return (pol.get("batch") is True, wait if _typed(wait, int) and wait >= 1 else BATCH_WAIT,
            cutoff if _typed(cutoff, int) and cutoff >= 0 else BATCH_CUTOFF)


def _stamp(at: dt.datetime) -> str:
    return at.astimezone(dt.timezone.utc).strftime(jobs.TIME_FORMAT)


def batch_open(conn: sqlite3.Connection, pol: dict) -> bool:
    """May an overnight call wait for a batch now: policy.batch on, no benchmark's overlay, the night open (the switch
    on, a budget set, now inside its window) and now before policy.batch_cutoff minutes before the window ends (§2.1)."""
    on, _, cutoff = batch_knobs(pol)
    if not on or OVERLAY is not None:
        return False
    t = tonight(conn, pol)
    return t["open"] and jobs.clock() < jobs._parsed(t["ends"]) - dt.timedelta(minutes=cutoff)


def day_open(conn: sqlite3.Connection, pol: dict, job_id: int | None) -> bool:
    """May a day job's call wait for a batch now (§2.1, Batches, day and night; issue 2077): policy.day_batch on, no
    benchmark's overlay, and a job of jobs.DAY_BATCH_KINDS neither overnight nor asked for at once (`at_once`). Never a
    call with no job. Read again inside the transaction that stores the request, so a Now pressed meanwhile counts."""
    if pol.get("day_batch") is not True or OVERLAY is not None or job_id is None:
        return False
    job = db.get(conn, "job", job_id)
    return job["kind"] in jobs.DAY_BATCH_KINDS and not job["overnight"] and not job["at_once"]


def held_since() -> str:
    """A lead batch sent after this still holds its block's other requests (held)."""
    return _stamp(jobs.clock() - dt.timedelta(minutes=LEAD_LATE))


def held(conn: sqlite3.Connection | None = None) -> str:
    """A pending request held for its block's lead, as SQL (`r` the batch_request row): not sent, and not starting a
    round's clock, while a lead batch of the same block is in flight, not canceled and sent less than LEAD_LATE minutes
    ago (§2.1, Batches, day and night; issue 2175). A round gives `conn`: a block another request's reply has warmed
    since, a late lead's, is held for no longer (issue 2186). A page's read gives none, since no index finds a block's
    replies, and says a request is held until the round that sends it."""
    since = held_since()
    out = [] if conn is None else [r[0] for r in conn.execute(
        "SELECT DISTINCT lead FROM batch WHERE lead IS NOT NULL AND state = 'sent' AND sent_at > ?", (since,))]
    warm = ", ".join(f"'{block}'" for block in out if _answered(conn, block))
    return ("(r.block IS NOT NULL AND EXISTS (SELECT 1 FROM batch b WHERE b.lead = r.block AND b.state = 'sent'"
            f" AND b.sent_at > '{since}')" + (f" AND r.block NOT IN ({warm})" if warm else "") + ")")


def _answered(conn: sqlite3.Connection, block: str) -> bool:
    """Did a request of an hour's cached block get its reply in the last LEAD_WARM minutes, so its entry is warm?"""
    since = _stamp(jobs.clock() - dt.timedelta(minutes=LEAD_WARM))
    return conn.execute("SELECT 1 FROM batch_request WHERE block = ? AND answered_at > ? LIMIT 1",
                        (block, since)).fetchone() is not None


def block_key(model: str, effort: str | None, thinking: str | None, above: str) -> str:
    """A cached block as a lead shares it: the model, the effort, the thinking and the text above the cache mark (§2.1)."""
    return hashlib.sha256(f"{model}\n{effort}\n{thinking}\n{above}".encode()).hexdigest()[:16]


def request_key(model: str, filled: str, effort: str | None, thinking: str | None, max_tokens: int, schema: dict | None) -> str:
    """An exact request: the replay key (model, filled prompt, effort, thinking) with max_tokens and the schema sent (§2.1)."""
    return hashlib.sha256(f"{replay_key(model, filled, effort, thinking)}\n{max_tokens}\n{schema_hash(schema)}".encode()).hexdigest()[:16]


def _run_seq(job: dict, key: str) -> int:
    """This request's place among the job's same requests in this run, from 1: a run asks in the same order each time,
    so the n-th ask of one request in a run is the n-th one stored (votes are one request asked several times)."""
    run = (job["id"], job["started_at"], jobs.runs)
    if _RUN["job"] != run:
        _RUN.update(job=run, seq=Counter(), replayed=[])
    _RUN["seq"][key] += 1
    return _RUN["seq"][key]


def _count_replayed(conn: sqlite3.Connection, job_id: int, call_id: int | None) -> None:
    """A bench batch's reply given to its job again (issue 2071) counts toward the job's ceiling as a replayed row does,
    unless its row was written in the second the run began or after, where `spent` counts it already."""
    row = conn.execute("""SELECT 1 FROM llm_call WHERE id = ? AND created_at < (SELECT started_at FROM job WHERE id = ?)""",
                       (call_id, job_id)).fetchone()
    if row is not None:
        _RUN["replayed"].append(call_id)


def replayed_tokens(conn: sqlite3.Connection, job_id: int, leaving_out: tuple[str, ...] = ()) -> int:
    """The tokens of the rows this run replayed, which its ceiling counts as its own calls, less any prompt in
    `leaving_out` (§2.1 Budget)."""
    ids = _RUN["replayed"] if _RUN["job"] and _RUN["job"][0] == job_id else []
    if not ids:
        return 0
    return conn.execute(f"""SELECT COALESCE(SUM(COALESCE(tokens_in, 0) + COALESCE(cache_read_tokens, 0)
                               + COALESCE(cache_write_tokens, 0) + COALESCE(tokens_out, 0)), 0)
                            FROM llm_call WHERE id IN ({', '.join('?' * len(ids))})
                            AND prompt NOT IN ({', '.join('?' * len(leaving_out))})""", (*ids, *leaving_out)).fetchone()[0]


def outstanding(conn: sqlite3.Connection, night: str | None) -> float:
    """The dollars a night's requests not yet answered may cost, or the day's for None: each one's reserve, as
    batch_reserve set it (§2.1 Budget)."""
    return conn.execute(f"SELECT COALESCE(SUM(reserve), 0) FROM batch_request WHERE night_of IS ? AND state IN {OUTSTANDING}",
                        (night,)).fetchone()[0]


HELD_JOBS = """state = 'queued' AND overnight = 1 AND json_extract(result, '$.reason') = 'nightly_budget'
               AND json_extract(result, '$.night') = ? AND json_extract(result, '$.reserve') IS NOT NULL"""


def lift_held(conn: sqlite3.Connection, pol: dict) -> list[int]:
    """The jobs the night's budget held while its requests were out, claimable again the same night (§2.1 Budget,
    issue 1014): while the night is open, its room, the budget less what it spent, its outstanding reserves and the
    reserves of the held jobs already lifted and not yet claimed, is given to the held jobs in the claim's order, each
    lifted (run_after now) while its kept reserve fits, stopping at the first that doesn't. Its result stays until the
    claim clears it, so a lifted job's reserve counts until then. The ids it lifted."""
    t = tonight(conn, pol)
    if not t["open"]:
        return []
    night = t["night"]
    return _lift(conn, HELD_JOBS, night, lambda: t["budget"] - spent_cost(conn, pol, night=night) - outstanding(conn, night))


HELD_DAY = """state = 'queued' AND overnight = 0 AND json_extract(result, '$.reason') = 'daily_cost_ceiling'
              AND json_extract(result, '$.day') = ? AND json_extract(result, '$.reserve') IS NOT NULL"""


def lift_held_day(conn: sqlite3.Connection, pol: dict) -> list[int]:
    """lift_held for the day (§2.1 Budget; issue 2077): the jobs its ceiling held while its requests were out, claimable
    again the same day as far as the room left allows, a console job's with the overdraft, as check_budget gives it. One
    held on an earlier day goes at its own midnight."""
    if "daily_cost_ceiling" not in pol or "console_overdraft" not in pol:
        return []
    today, _ = budget_day(conn)
    return _lift(conn, HELD_DAY, today, lambda: pol["daily_cost_ceiling"] - spent_cost(conn, pol, since=today) - outstanding(conn, None),
                 overdraft=pol["console_overdraft"])


def _lift(conn: sqlite3.Connection, which: str, of: str, left: Callable[[], float], overdraft: float = 0) -> list[int]:
    """The held jobs `which` names, of the night or day `of`, lifted in the claim's order while each fits what is `left`
    of its budget, `overdraft` more for a console job (lift_held, lift_held_day). The ids it lifted."""
    held = conn.execute(f"""SELECT id, json_extract(result, '$.reserve') AS reserve, run_after <= {db.NOW} AS lifted, priority
                            FROM job WHERE {which} ORDER BY {jobs.CLAIM_ORDER}""", (of,)).fetchall()
    if not any(not r["lifted"] for r in held):
        return []
    lifted = []
    with db.transaction(conn):
        room = left() - sum(r["reserve"] for r in held if r["lifted"])
        for r in held:
            if r["lifted"]:
                continue
            if r["reserve"] > room + (overdraft if r["priority"] >= jobs.CONSOLE_PRIORITY else 0):
                break
            conn.execute(f"UPDATE job SET run_after = {db.NOW} WHERE id = ? AND state = 'queued'", (r["id"],))
            room -= r["reserve"]
            lifted.append(r["id"])
    return lifted


def _ttl_of(params: dict) -> str | None:
    blocks = (params.get("messages") or [{}])[0].get("content") or []
    return "1h" if any((b.get("cache_control") or {}).get("ttl") == "1h" for b in blocks) else None


def _wake(conn: sqlite3.Connection, job_ids) -> None:
    for job_id in sorted(set(job_ids)):
        jobs.wake(conn, job_id)


def _release(conn: sqlite3.Connection, where: str, args: tuple) -> int:
    """Requests that will not be answered by a batch go at the standard price on their job's next run, and the jobs
    waiting on them are queued again, in one transaction (§2.1, Batches, day and night). How many."""
    with db.transaction(conn):
        rows = conn.execute(f"SELECT id, job_id FROM batch_request r WHERE {where}", args).fetchall()
        for r in rows:
            conn.execute("UPDATE batch_request SET state = 'standard' WHERE id = ?", (r["id"],))
        _wake(conn, [r["job_id"] for r in rows])
    return len(rows)


def _send(conn: sqlite3.Connection, api, night: str | None, rows: list, lead: str | None = None) -> int | None:
    """`rows` as one batch (messages.batches.create), its batch row written (`lead`, the block a lead batch warms), the
    batch row's id. Each request is marked sent before the batch is made, and only if it is still pending, so one let go
    or dropped meanwhile is never paid for twice (issue 2077); a worker that dies in between leaves it with no batch, and
    the next round lets it go (rounds). A refused send puts them at the standard price and gives None (§2.1)."""
    ids = [r["id"] for r in rows]
    with db.transaction(conn):
        rows = conn.execute(f"SELECT * FROM batch_request WHERE id IN ({', '.join('?' * len(ids))}) AND state = 'pending'"
                            " ORDER BY id", ids).fetchall()
        conn.executemany("UPDATE batch_request SET state = 'sent' WHERE id = ?", [(r["id"],) for r in rows])
    if not rows:
        return None
    try:
        made = api.messages.batches.create(
            requests=[{"custom_id": f"r{r['id']}", "params": json.loads(r["params"])} for r in rows])
    except Exception as error:                       # the work goes on at the standard price, never stalled
        print(f"batch not sent ({type(error).__name__}): {len(rows)} requests go at the standard price", flush=True)
        _release(conn, f"id IN ({', '.join('?' * len(rows))}) AND state = 'sent'", tuple(r["id"] for r in rows))
        return None
    now = jobs.clock()
    with db.transaction(conn):
        batch_id = db.insert(conn, "batch", {"api_id": made.id, "night_of": night, "size": len(rows), "sent_at": _stamp(now),
                                             **({"lead": lead} if lead is not None else {})})
        conn.execute(f"UPDATE batch_request SET batch_id = ? WHERE id IN ({', '.join('?' * len(rows))})",
                     (batch_id, *(r["id"] for r in rows)))
    _CHECKED[batch_id] = now
    print(f"batch {made.id} sent: {len(rows)} requests{' (a lead)' if lead else ''}", flush=True)
    return batch_id


def needs_lead(conn: sqlite3.Connection, block: str) -> bool:
    """Does a block shared by two or more of a round's requests need a lead (§2.1, Batches, day and night): no request of it got
    its reply in the last LEAD_WARM minutes, so its entry may be cold, and no lead of it ended or was canceled in that
    time, so a lead that errored, expired or was canceled is never followed by a second for the requests it held. One
    still out past LEAD_LATE minutes may be (issue 2175): with two or more to send, a lead's one cache write and the
    others' reads cost less than a write each. Two still out past it are followed by no third: the rest go together
    (issue 2186)."""
    if _answered(conn, block):
        return False
    since = _stamp(jobs.clock() - dt.timedelta(minutes=LEAD_WARM))
    tried = conn.execute("""SELECT 1 FROM batch WHERE lead = ? AND state != 'sent'
                            AND COALESCE(canceled_at, ended_at, sent_at) > ? LIMIT 1""", (block, since)).fetchone()
    late = conn.execute("SELECT count(*) FROM batch WHERE lead = ? AND state = 'sent' AND sent_at <= ?",
                        (block, _stamp(jobs.clock() - dt.timedelta(minutes=LEAD_LATE)))).fetchone()[0]
    return tried is None and late < 2


def _group(night: bool) -> str:
    """A batch_request's group as SQL (§2.1, Batches, day and night; issue 2077): the night's requests, or the day's,
    which name no night. Neither's cutoff, window, release or round touches the other's."""
    return f"r.night_of IS {'NOT ' if night else ''}NULL"


def send_round(conn: sqlite3.Connection, night: str | None, *, api=None) -> list[int]:
    """A round (§2.1, Batches, day and night) of the night's requests, or of the day's for None: every
    pending request of it not held for a lead goes as one batch, but where two or
    more share an hour's cached block (`block`, set only for a prompt whose policy.cache_ttl is 1h) that needs a lead, one
    of them, the oldest, goes first alone in its own batch and the rest are held until it ends, LEAD_LATE minutes at most.
    The batch rows' ids, the leads first; [] when nothing went. A refused send puts its requests at the standard price."""
    rows = conn.execute(f"SELECT * FROM batch_request r WHERE state = 'pending' AND {_group(night is not None)} AND NOT {held(conn)}"
                        " ORDER BY id").fetchall()
    if not rows:
        return []
    shared = Counter(r["block"] for r in rows if r["block"] is not None)
    leads = {block: next(r for r in rows if r["block"] == block) for block, n in shared.items() if n >= 2 and needs_lead(conn, block)}
    rest = [r for r in rows if r["block"] not in leads]
    api = api or client()
    sent = [_send(conn, api, night, [lead], block) for block, lead in leads.items()]
    if rest:
        sent.append(_send(conn, api, night, rest))
    return [b for b in sent if b is not None]


def _result_row(conn: sqlite3.Connection, pol: dict, req: sqlite3.Row, batch_id: int, result) -> tuple[int | None, dict | None]:
    """A batch result as its call's llm_call row: tokens and cost at BATCH_PRICE_FACTOR for a succeeded one, NULL
    tokens for an errored one, no row for one expired or canceled, which never ran. (row id, reply). A request can be
    finished, its text emptied, before its batch ends, so the hour's cache is read from `block`, set for just the
    requests that ask for it (issue 1777); a bench's has none, and its text is whole."""
    row = {"job_id": req["job_id"], "prompt": req["prompt"], "prompt_hash": req["prompt_hash"], "model": req["model"],
           "input_hash": req["input_hash"], "effort": req["effort"], "thinking": req["thinking"],
           "schema_hash": req["schema_hash"], "night_of": req["night_of"], "batch_id": batch_id}
    if result.type == "errored":
        return log_call(conn, **row, tokens_in=None, tokens_out=None), None
    if result.type != "succeeded":
        return None, None
    ttl = "1h" if req["block"] is not None else _ttl_of(json.loads(req["params"]))
    got = reply_of(result.message, req["model"], req["effort"], ttl, req["thinking"])
    counts = {k: got[k] for k in ("tokens_in", "tokens_out", "cache_read_tokens", "cache_write_tokens", "cache_write_1h_tokens")}
    counts["thinking_tokens"] = got.get("thinking_tokens")   # NULL when the usage gives none, as a standard row (§3)
    try:
        dollars = cost(pol, req["model"], tokens_in=got["tokens_in"], tokens_out=got["tokens_out"],
                       cache_read=got["cache_read_tokens"], cache_write=got["cache_write_tokens"],
                       cache_write_1h=got["cache_write_1h_tokens"]) * BATCH_PRICE_FACTOR
    except Exception:                                # a price gone since the request was stored: the row stays
        dollars = None
    return log_call(conn, **row, **counts, cost=dollars), got


def settle(conn: sqlite3.Connection, batch: sqlite3.Row, results, pol: dict) -> None:
    """An ended batch's results, in one transaction: each its call's row, a succeeded reply kept for its job to replay
    (`done`, or `used`, its text emptied, when its job no longer waits), an errored, expired or canceled one at the standard price on the
    job's next run, and every job waiting on the batch queued again (§2.1, Batches, day and night)."""
    by_id = {f"r{r['id']}": r for r in conn.execute("SELECT * FROM batch_request WHERE batch_id = ?", (batch["id"],))}
    woken = []
    with db.transaction(conn):
        for entry in results:
            req = by_id.pop(entry.custom_id, None)
            if req is None:
                continue
            call_id, got = _result_row(conn, pol, req, batch["id"], entry.result)
            fields = {"outcome": entry.result.type, **({"answered_at": _stamp(jobs.clock())} if got is not None else {})}
            if req["state"] == "sent":               # a canceled batch's requests went standard already: only their row stays
                waiting = db.get(conn, "job", req["job_id"])["state"] == "waiting"
                fields.update(state=("done" if waiting else "used") if got is not None else "standard", llm_call_id=call_id,
                              **({"reply": got} if got is not None else {}),
                              **({"params": {}} if got is not None and not waiting else {}))   # finished (issue 1777)
                woken.append(req["job_id"])
            db.update(conn, "batch_request", req["id"], fields)
        for req in by_id.values():                   # a request the batch never answered
            if req["state"] == "sent":
                db.update(conn, "batch_request", req["id"], {"state": "standard"})
                woken.append(req["job_id"])
        if batch["state"] == "sent":
            db.update(conn, "batch", batch["id"], {"state": "ended"})
        db.update(conn, "batch", batch["id"], {"ended_at": _stamp(jobs.clock())})
        _wake(conn, woken)
    _CHECKED.pop(batch["id"], None)


def check_round(conn: sqlite3.Connection, batch: sqlite3.Row, pol: dict, *, api=None) -> str:
    """One look at a batch in flight: ended, its results settled, a canceled one's as any (each succeeded reply used at
    the batch price); past policy.batch_wait minutes from its send, canceled and looked at until it ends; CANCEL_GRACE
    minutes after the cancel, what is still out at the standard price, a reply that comes later only logged; otherwise
    left. What it found: ended, canceled, released, given_up, waiting or unreachable (§2.1)."""
    _, wait, _ = batch_knobs(pol)
    api = api or client()
    _CHECKED[batch["id"]] = jobs.clock()
    try:
        status = api.messages.batches.retrieve(batch["api_id"]).processing_status
        if status == "ended":
            results = list(api.messages.batches.results(batch["api_id"]))   # read in full before the write lock (§1)
            settle(conn, batch, results, pol)
            return "ended"
    except Exception as error:                       # looked at again a minute on; the wait still ends it
        print(f"batch {batch['api_id']} not read ({type(error).__name__})", flush=True)
        status = None
    if batch["state"] == "sent" and jobs.clock() >= jobs._parsed(batch["sent_at"]) + dt.timedelta(minutes=wait):
        try:
            api.messages.batches.cancel(batch["api_id"])
        except Exception as error:
            print(f"batch {batch['api_id']} not canceled ({type(error).__name__})", flush=True)
        db.update(conn, "batch", batch["id"], {"state": "canceled", "canceled_at": _stamp(jobs.clock())})
        print(f"batch {batch['api_id']} canceled after {wait} minutes: the replies it finished are used when it ends", flush=True)
        return "canceled"
    canceled = batch["canceled_at"]                  # NULL on a batch canceled before migration 31: its requests went then
    if (batch["state"] == "canceled" and canceled is not None
            and jobs.clock() >= jobs._parsed(canceled) + dt.timedelta(minutes=CANCEL_GRACE)
            and (n := _release(conn, "batch_id = ? AND state = 'sent'", (batch["id"],)))):
        print(f"batch {batch['api_id']} not ended {CANCEL_GRACE} minutes after its cancel: {n} requests go at the standard price", flush=True)
        return "released"
    if batch["state"] == "canceled" and jobs.clock() >= jobs._parsed(batch["sent_at"]) + dt.timedelta(hours=GIVE_UP_HOURS):
        db.update(conn, "batch", batch["id"], {"ended_at": _stamp(jobs.clock())})   # never read again, out of Activity
        _CHECKED.pop(batch["id"], None)
        print(f"batch {batch['api_id']} given up {GIVE_UP_HOURS} hours after its send: it is no longer read", flush=True)
        return "given_up"
    return "waiting" if status is not None else "unreachable"


def rounds(conn: sqlite3.Connection, *, api=None) -> None:
    """A free worker's look at the batches, on each loop, one worker at a time (worker.batch_round; §2.1, Batches, day
    and night). The night's: while a request may wait for a batch (batch_open), every pending request of the night's goes
    as one batch (a block's lead first, send_round) once no overnight job is claimable, or ROUND_AFTER seconds after the
    oldest not held for a lead was stored; otherwise, past the cutoff, the window or with batch off, each goes at the
    standard price. The day's (issue 2077), the same way, while policy.day_batch is on, once no day job that may store
    one is claimable in any lane. Each batch in flight is looked at every CHECK_EVERY seconds, until it ends, and a lead
    also as it turns late, before the sends (issue 2175). Then the
    jobs a budget held while requests were out are lifted as far as the room left allows (lift_held, lift_held_day)."""
    try:
        pol = policy()
    except Exception:
        pol = {}
    now = jobs.clock()
    # a worker that died between marking a request sent and recording its batch: no other sends now, under the lock
    if n := _release(conn, "state = 'sent' AND batch_id IS NULL", ()):
        print(f"{n} requests were being sent when a worker stopped: they go at the standard price", flush=True)
    # a lead is looked at as it turns late, before anything it held goes: one that ended since its last look warmed the block
    for lead in conn.execute("SELECT * FROM batch WHERE lead IS NOT NULL AND state = 'sent' AND ended_at IS NULL ORDER BY id").fetchall():
        late, last = jobs._parsed(lead["sent_at"]) + dt.timedelta(minutes=LEAD_LATE), _CHECKED.get(lead["id"])
        if now >= late and (last is None or last < late):
            check_round(conn, lead, pol, api=api)
    day_kinds = ", ".join(repr(k) for k in jobs.DAY_BATCH_KINDS)
    for night, may_store in ((True, "overnight = 1"), (False, f"overnight = 0 AND at_once = 0 AND kind IN ({day_kinds})")):
        pending = f"state = 'pending' AND {_group(night)}"
        if conn.execute(f"SELECT 1 FROM batch_request r WHERE {pending} LIMIT 1").fetchone() is None:
            continue
        if not (batch_open(conn, pol) if night else pol.get("day_batch") is True):
            _release(conn, pending, ())
            continue
        oldest = conn.execute(f"SELECT min(stored_at) FROM batch_request r WHERE {pending} AND NOT {held(conn)}").fetchone()[0]
        where, kinds = jobs._claimable()
        busy = conn.execute(f"SELECT count(*) FROM job WHERE {where} AND {may_store}", kinds).fetchone()[0]
        if oldest is not None and (not busy or now >= jobs._parsed(oldest) + dt.timedelta(seconds=ROUND_AFTER)):
            send_round(conn, tonight(conn, pol)["night"] if night else None, api=api)
    for batch in conn.execute("SELECT * FROM batch WHERE ended_at IS NULL ORDER BY id").fetchall():
        last = _CHECKED.get(batch["id"])
        if last is None or now >= last + dt.timedelta(seconds=CHECK_EVERY):
            check_round(conn, batch, pol, api=api)
    if pol:                                          # what an answered request or an ended batch freed (issue 1014)
        lift_held(conn, pol)
        lift_held_day(conn, pol)


def batch_status(conn: sqlite3.Connection) -> dict:
    """Activity's batch line (§5): the jobs waiting for a batch, `day` of them for the day's (issue 2173), the batches in
    flight and when the oldest was sent."""
    waiting, day = conn.execute(f"""SELECT count(*), COALESCE(sum({db.waits_for_night_sql('job')} = 0), 0)
                                   FROM job WHERE state = 'waiting'""").fetchone()
    flying, sent = conn.execute("SELECT count(*), min(sent_at) FROM batch WHERE ended_at IS NULL").fetchone()
    return {"waiting": waiting, "day": day, "in_flight": flying, "sent_at": sent}


def night_batches(conn: sqlite3.Connection, start: str) -> dict:
    """A night's rounds (§5): how many batches it sent, their median minutes from send to end over those that ended,
    the share of the night's calls with tokens that a batch answered, at half price, None with no call, and the
    replies paid for and never used (issue 154): the night's rows with tokens that a batch answered whose request no
    run was given (`delivered` NULL) and none will be (not `done`), counted and in dollars."""
    spans = [(jobs._parsed(e) - jobs._parsed(s)).total_seconds() / 60 for s, e in conn.execute(
        "SELECT sent_at, ended_at FROM batch WHERE night_of = ? AND ended_at IS NOT NULL", (start,))]
    rounds_ = conn.execute("SELECT count(*) FROM batch WHERE night_of = ?", (start,)).fetchone()[0]
    calls, halved = conn.execute("""SELECT count(*), COUNT(batch_id) FROM llm_call
                                    WHERE night_of = ? AND tokens_out IS NOT NULL""", (start,)).fetchone()
    unused, unused_cost = conn.execute("""SELECT count(*), COALESCE(SUM(cost), 0) FROM llm_call c
                                           WHERE night_of = ? AND batch_id IS NOT NULL AND tokens_out IS NOT NULL
                                             AND NOT EXISTS (SELECT 1 FROM batch_request r WHERE r.llm_call_id = c.id
                                                             AND (r.delivered IS NOT NULL OR r.state = 'done'))""",
                                       (start,)).fetchone()
    return {"rounds": rounds_, "median_minutes": round(statistics.median(spans), 1) if spans else None,
            "half_price": round(halved / calls, 3) if calls else None,
            "unused": unused, "unused_cost": round(unused_cost, 4)}


def lone_triage(conn: sqlite3.Connection, job_id: int | None, row: dict, ttl: str | None) -> bool:
    """Is this a triage job's triage call with no other triage job queued or running and no warm block to read (§3,
    Caching; issues 2024 and 2054)? Nothing would read the block it writes, so it is sent with no cache mark. A held
    triage never runs by itself and doesn't count; a call with no job, a check's or a bench's, is never lone. `row` is
    the call's llm_call row so far, `ttl` its block's lifetime."""
    if row["prompt"] != "triage" or job_id is None:
        return False
    company = conn.execute("SELECT 1 FROM job WHERE kind = 'triage_posting' AND state IN ('queued', 'running') AND id != ? LIMIT 1",
                           (job_id,)).fetchone()
    return company is None and not block_warm(conn, row, ttl)


def block_warm(conn: sqlite3.Connection, row: dict, ttl: str | None) -> bool:
    """Did a call of `row`'s prompt, prompt_hash, model, effort and thinking write or read the cache recently enough that
    its block is still there (issue 2054): LEAD_WARM minutes for an hour's block, SHORT_WARM for five minutes'?"""
    since = _stamp(jobs.clock() - dt.timedelta(minutes=LEAD_WARM if ttl == "1h" else SHORT_WARM))
    return conn.execute(
        """SELECT 1 FROM llm_call WHERE created_at > ? AND prompt = ? AND prompt_hash = ? AND model = ? AND effort IS ?
             AND thinking IS ? AND (cache_read_tokens > 0 OR cache_write_tokens > 0) LIMIT 1""",
        (since, *(row[k] for k in ("prompt", "prompt_hash", "model", "effort", "thinking")))).fetchone() is not None


def call(prompt_name: str, *, conn: sqlite3.Connection, job_id: int | None, reply: "type[BaseModel]",
         model: str | None = None, daily_ceiling: bool = True, wording: str | None = None, lean: bool = False,
         followup: str | None = None, **fields) -> Reply:
    """Load, fill, hash, check the budget, call, log, validate (§3). Only
    cli.py passes model or daily_ceiling (§10). `lean` sends a prompt's lean blocks in place of its full ones (issue 152).
    `followup`, a retry told what failed (the mindset's reads, issue 846): a paragraph sent after the filled prompt,
    below its cache mark, the prompt's own text and hash unchanged; the input hash and the replay key cover it."""
    global connection_failures, rate_limited
    refuse_in_request(prompt_name)                   # inside an API request, only a listed route's (§6, issue 405)
    jobs.refuse_in_fetch_lane(conn, job_id)          # the fetch lane makes no model call (§2.1, Lanes)
    if conn.in_transaction:
        raise RuntimeError("no transaction stays open across a model call (§1)")
    pol = policy()
    brief = brief_on(prompt_name, reply, pol)        # policy.brief or a check's --brief, and a reply with something to drop (#133)
    reply = brief_model(reply) if brief else reply
    raw, body = load(prompt_name, brief)             # the full wording, or the brief one (#133)
    body = select_lean(select_variant(body, wording), lean)   # one wording of a prompt with several (build 7.5), lean or full
    phash = variant_hash(raw, wording, lean, brief)
    parts = fill(body, fields)
    if followup:                                     # after everything the prompt says, so its cached part is unchanged
        parts[-1] = f"{parts[-1].rstrip()}\n\n{followup}\n"
    filled = f"{CACHE_MARK}\n".join(parts)
    runs_as = RUNS_AS.get(prompt_name, prompt_name)  # the form read runs on letter_mindset's lines (issue 971, choice 5)
    model = model or knob(pol, "models", runs_as)
    max_tokens = knob(pol, "max_tokens", runs_as)
    if "effort" not in pol:
        raise KeyError("policy has no effort (§7)")
    effort = pol["effort"].get(runs_as)              # no entry sends none (§3)
    if "cache_ttl" not in pol:
        raise KeyError("policy has no cache_ttl (§7)")
    ttl = pol["cache_ttl"].get(runs_as)
    thinking = (pol.get("thinking") or {}).get(runs_as)    # optional: no entry sends none (§3, §7)
    if thinking == "between_tools" and effort not in BETWEEN_TOOLS_EFFORTS:   # the API's 400, refused before anything is sent or logged
        raise ValueError(f"{prompt_name} pins between_tools, which the API takes only at effort {', '.join(BETWEEN_TOOLS_EFFORTS)}, "
                         f"and the effort is {effort or 'unset'} (§3)")
    if thinking == "between_tools" and model not in BETWEEN_TOOLS_MODELS:    # the API's 400 on any other model, refused the same way
        raise ValueError(f"{prompt_name} pins between_tools, which runs only on {', '.join(BETWEEN_TOOLS_MODELS)}, "
                         f"and {prompt_name} runs on {model} (§3)")
    schema = output_schema(reply) if prompt_name in STRUCTURED else None      # sent in output_config.format
    hashed = schema if schema is not None or prompt_name not in HASHED else output_schema(reply)   # logged, sent or not
    if job_id is not None:                           # a job you cancelled stops before its next call (§2.1, Cancelling)
        jobs.stop_point(conn, job_id)
    key = request_key(model, filled, effort, thinking, max_tokens, schema)
    stored, seq = None, 1
    if job_id is not None:                           # this exact request, answered or waiting for this job (§2.1)
        seq = _run_seq(db.get(conn, "job", job_id), key)
        stored = conn.execute("""SELECT * FROM batch_request WHERE job_id = ? AND request_key = ? AND seq = ?
                                 AND state IN ('pending', 'sent', 'done', 'standard') ORDER BY id DESC LIMIT 1""",
                              (job_id, key, seq)).fetchone()
    if stored is not None and stored["state"] in OUTSTANDING:
        raise jobs.AwaitBatch(stored["id"])          # still out: the job waits for its batch again
    replayed = False
    held = BENCH_BATCH
    if held is not None and held["prompts"] is not None and (job_id is not None or prompt_name not in held["prompts"]):
        held = None
    held_key = _held_key(job_id, key, seq)
    if stored is not None and stored["state"] == "done":   # its reply: no call, no new row, no budget check (§2.1)
        got, call_id = json.loads(stored["reply"]), stored["llm_call_id"]
        _RUN["replayed"].append(call_id)
        replayed = stored["delivered"] is not None   # returned to the job in an earlier run: its rows may exist
    elif held is not None and held_key in held["answers"]:   # a bench's batch answered it: its row is written (issue 1168)
        answer = held["answers"][held_key]
        if "failed" in answer:
            raise BenchBatchFailed(answer["failed"])
        got, call_id = answer["reply"], answer["llm_call_id"]
        held["used"].append(call_id)             # the caller counts it among its calls: no new row says so
        if job_id is not None:
            _count_replayed(conn, job_id, call_id)
    else:
        night = check_budget(conn, job_id, prompt_name, max_tokens, pol, model, daily=daily_ceiling and OVERLAY is None,
                             reserved=reserve(pol, model, max_tokens) * BATCH_PRICE_FACTOR
                             if held is not None and job_id is not None else None)
        row = {"job_id": job_id, "prompt": prompt_name, "prompt_hash": phash, "model": model,
               "input_hash": input_hash(filled), "effort": effort, "night_of": night, "thinking": thinking,
               "schema_hash": schema_hash(hashed)}
        waits = (lambda: batch_open(conn, pol)) if night is not None else (lambda: daily_ceiling and day_open(conn, pol, job_id))
        if stored is None and job_id is not None and waits():
            request_id = None
            with db.transaction(conn):               # the request waits for the next batch (§2.1, Batches, day and night)
                if waits():                          # a Now pressed since the look above: it goes at once (issue 2077)
                    request_id = db.insert(conn, "batch_request", {
                        **{k: v for k, v in row.items() if k != "job_id"}, "job_id": job_id, "request_key": key, "seq": seq,
                        "max_tokens": max_tokens, "reserve": batch_reserve(conn, pol, prompt_name, model, max_tokens), "stored_at": _stamp(jobs.clock()),
                        **({"block": block_key(model, effort, thinking, parts[0])} if ttl == "1h" and len(parts) == 2 else {}),
                        "params": request_params(model, content(parts, ttl), max_tokens, effort, thinking, schema)})
            if request_id is not None:
                raise jobs.AwaitBatch(request_id)
        if held is not None:                         # held for the bench's next batch, its most at the batch price
            held["pending"][held_key] = {"row": row, "max_tokens": max_tokens, "filled": filled,
                                    "most": reserve(pol, model, max_tokens) * BATCH_PRICE_FACTOR,
                                    "params": request_params(model, content(parts, ttl), max_tokens, effort, thinking, schema)}
            if REHEARSAL is not None:                # the reply a rehearsal's batch gives it, built now (issue 1300)
                held["pending"][held_key]["rehearsed"] = REHEARSAL.claude(prompt_name, model=model, reply=reply,
                                                                     fields=fields, filled=filled, max_tokens=max_tokens)
            raise BenchPending(held_key)
        marked = not lone_triage(conn, job_id, row, ttl)   # past the batch's return above: a batch keeps its mark (issue 2024)
        got, api = None, None
        if REHEARSAL is not None:                    # a rehearsal: the reply built, nothing sent (issue 1300)
            got = REHEARSAL.claude(prompt_name, model=model, reply=reply, fields=fields, filled=filled,
                                   max_tokens=max_tokens)
        elif REPLAY_DIR is not None:
            path = recording_path(REPLAY_DIR, prompt_name, model, filled, effort, thinking)
            if not path.is_file():
                raise LookupError(f"no recording {path} (§3): record it with cli eval --record")
            got = json.loads(path.read_text(encoding="utf-8"))
            if got.get("model") != model:
                raise ValueError(f"{path} was recorded with {got.get('model')!r}, not {model!r} (§3)")
        else:
            api = client()
        try:
            if api is not None:
                got = send(api, model, content(parts, ttl, marked), max_tokens, effort, ttl, thinking, schema)
            elif (replayed := replayed_error(got)) is not None:   # a recorded failure fails as it did (issue 1300)
                raise replayed
        except Exception as error:
            if api is not None and (said := error_said(error)) is not None:   # kept, as a reply is (issue 1300)
                failed = {"model": model, **({"effort": effort} if effort else {}), "error": said}
                keep_reply("claude", prompt_name, model, filled, failed, effort, thinking)
                if RECORD_DIR is not None:
                    with contextlib.suppress(OSError):
                        path = recording_path(RECORD_DIR, prompt_name, model, filled, effort, thinking)
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text(json.dumps(failed, ensure_ascii=False, indent=2, default=str) + "\n",
                                        encoding="utf-8")
            log_call(conn, **row, tokens_in=None, tokens_out=None,
                     timeout_cost=timeout_cost(pol, model, parts if marked else ["".join(parts)], ttl, max_tokens)
                     if is_timeout(error) else None)
            if is_connection_error(error):
                connection_failures += 1
                if job_id is not None and not paid_in_run(conn, job_id):   # a job, free only while it repays nothing (§2.1)
                    run_after = conn.execute("SELECT strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)",
                                             (f"+{CONNECTION_DEFER} seconds",)).fetchone()[0]
                    raise jobs.Defer(jobs.CONNECTION_ERROR, run_after=run_after) from error
            elif is_http_reply(error):
                connection_failures = 0
                if is_rate_limit(error):             # a triage slot pauses on it (§2.1, Lanes)
                    rate_limited = True
            raise
        if api is not None:
            connection_failures = 0
        counts = {"tokens_in": got["tokens_in"], "tokens_out": got["tokens_out"],
                  "cache_read_tokens": got.get("cache_read_tokens", 0),    # a recording without them read as 0 (§3)
                  "cache_write_tokens": got.get("cache_write_tokens", 0),
                  "cache_write_1h_tokens": got.get("cache_write_1h_tokens", 0)}
        try:
            dollars, priced = cost(pol, model, tokens_in=counts["tokens_in"], tokens_out=counts["tokens_out"],
                                   cache_read=counts["cache_read_tokens"], cache_write=counts["cache_write_tokens"],
                                   cache_write_1h=counts["cache_write_1h_tokens"]), None
        except Exception as e:                       # the call is spent: its row comes first, the error after (§3)
            dollars, priced = None, e
        call_id = log_call(conn, **row, **counts, cost=dollars,
                           thinking_tokens=got.get("thinking_tokens"))   # a recording or usage without them: none, never 0 (§3)
        if job_id is not None and stored is not None:   # one a batch left unanswered, made at once: a later run replays it (§2.1)
            db.update(conn, "batch_request", stored["id"], {"state": "done", "reply": got, "llm_call_id": call_id,
                                                            "answered_at": _stamp(jobs.clock())})
        keep_reply("claude", prompt_name, model, filled, got, effort, thinking)   # a paid bench run's replies/ (issue 1300)
        if priced is not None:
            raise priced
        if REPLAY_DIR is None and RECORD_DIR is not None:  # after the row: a failed write never loses it (§3)
            path = recording_path(RECORD_DIR, prompt_name, model, filled, effort, thinking)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(got, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if job_id is not None:                           # a call of its succeeded: the connection alarm is over for it (§2.1, §5)
        conn.execute("UPDATE job SET connection_deferred_at = NULL WHERE id = ? AND connection_deferred_at IS NOT NULL", (job_id,))
    if job_id is not None:                           # the call in flight is billed and logged; its reply is never used (§2.1, Cancelling)
        jobs.stop_point(conn, job_id)
    if got["stop_reason"] == "max_tokens":
        mark_answered(conn, call_id, False)
        raise jobs.NeedsInput("max_tokens", detail={"prompt": prompt_name, "max_tokens": max_tokens, "llm_call_id": call_id})
    if got["stop_reason"] != "end_turn":                # refusal, and anything step 4 has no use for (§3)
        mark_answered(conn, call_id, False)
        raise jobs.NeedsInput(got["stop_reason"], detail={      # what the model said and why, to be read (issue 872)
            "prompt": prompt_name, "llm_call_id": call_id, "text": got.get("text") or "",
            "stop_details": got.get("stop_details"), "thinking_blocks": got.get("thinking_blocks") or []})
    try:
        parsed, trailing = split_json(got["text"])
        validated = reply.model_validate(fit_enums(parsed, schema) if schema else parsed)   # pydantic's ValidationError is a ValueError
    except Exception:
        mark_answered(conn, call_id, False)
        raise
    mark_answered(conn, call_id, True)
    if stored is not None and stored["delivered"] is None:   # the first time the job is given this reply (§2.1)
        db.update(conn, "batch_request", stored["id"], {"delivered": _stamp(jobs.clock())})
    return Reply(validated.model_dump(), model, phash, call_id, replayed, trailing)


# ---------------------------------------------------------------- decisions: Jev, over Vercel's AI Gateway (§3, Decisions; issue 233)

GATEWAY_URL = "https://ai-gateway.vercel.sh/typesafe/v1/systemone"   # TypeSafe's System One shape, through the gateway (§3, §12)
GATEWAY_KEY_ENV = "JOBAGENT_AI_GATEWAY_API_KEY"     # read only by decide, never logged, never in a row (§3, §7)
PINNED_DECIDER = re.compile(r"[a-z0-9-]+/[a-z0-9-]+-\d+\.\d+\.\d+")   # a pinned version, never the bare alias (§3)
DECIDE_TIMEOUT = 60                                  # seconds per request: a reply takes tens of milliseconds (§3)
DECISION_HEADING = re.compile(r"^## ([A-Za-z_][A-Za-z0-9_]*(?: [A-Za-z_][A-Za-z0-9_]*)*)[ \t]*\n", re.M)   # a choice may be words
# ("an AI assistant"), and a word may hold digits after its first letter, as the topic Marlpit (issue 742)
BLOCK_HEADING = re.compile(r"^# ([^\n]*?)[ \t]*\n", re.M)   # a prompt of blocks: each opens with `# <id>` (§3; issue 526)
BLOCK_ID = re.compile(r"[a-z][a-z0-9_]*")
BLOCK_META = re.compile(r"- ([a-z_]+): (\S.*)")           # a block's key line, read by Python, never sent (§3; issue 526)
BLOCK_SECTIONS = ("instructions", "true", "false")       # a block's sent sections, in this order: one noul (§3)
gateway_transport = None                             # tests only: an httpx.MockTransport in place of the network (§3)


class DecideError(RuntimeError):
    """A decision call the gateway refused or never answered (§3, Decisions): `status` the HTTP status, None for a
    connection error or timeout; `reason` "rate_limited" for a 429, which ends a check run (bench._stop_reason)."""

    def __init__(self, status: int | None, detail: str):
        super().__init__(f"the gateway answered {status}: {detail}" if status is not None else detail)
        self.status, self.detail = status, detail
        self.reason = "rate_limited" if status == 429 else None


@dataclass(frozen=True)
class Decision:
    """A validated decision reply (§3, Decisions): each question's `choice`, `confidence` and `probabilities`, by name;
    for a prompt of blocks, each noul's probability of yes (issue 526)."""
    answers: dict
    model: str
    prompt_hash: str
    llm_call_id: int
    gateway_cost: float | None


def decision_parts(prompt_name: str, wording: str | None = None) -> tuple[str, str, dict]:
    """(raw file, the instructions, {choice: its criteria}) of a decision prompt (§3, Decisions): its body is a
    `## instructions` section, filled per question, then one `## <choice>` section per option, in order, each the
    criteria sent for it; of a prompt with wordings, `wording`'s (issue 712). ValueError on any other shape."""
    raw, body = load(prompt_name)
    body = select_variant(body, wording)
    pieces = DECISION_HEADING.split(body)
    if pieces[0].strip() or len(pieces) < 5 or pieces[1] != "instructions":
        raise ValueError(f"{prompt_name}.md must be a ## instructions section and two or more ## <choice> sections (§3)")
    named = [(name, text.strip()) for name, text in zip(pieces[1::2], pieces[2::2])]
    if len({n for n, _ in named}) != len(named) or not all(t for _, t in named):
        raise ValueError(f"{prompt_name}.md repeats a section or leaves one empty (§3)")
    return raw, named[0][1], dict(named[1:])


def decision_blocks(prompt_name: str) -> list[dict]:
    """A prompt of blocks (§3, Decisions: a prompt of blocks; issue 526), each block one noul: per block, in the file's
    order, {id, meta, instructions, criteria: {true, false}, hash}. [] for a prompt with no `# ` line, a prompt of
    choices; ValueError naming the block for any other shape (parse_blocks)."""
    return parse_blocks(load(prompt_name)[1])


def parse_blocks(body: str) -> list[dict]:
    """A body's blocks (decision_blocks): each `# <id>`, lower case and underscores, unique; then its `- key: value`
    lines, each key once, which are never sent; then `## instructions`, `## true` and `## false`, in that order, each
    with text. `hash` is the first 12 characters of the SHA-256 of [instructions, true, false] as a JSON list, so a
    block's hash moves with its own sent text only, never with its key lines or another block."""
    pieces = BLOCK_HEADING.split(body)
    if len(pieces) == 1:
        return []
    if pieces[0].strip():
        raise ValueError("a prompt of blocks has text before its first # line (§3)")
    blocks, seen = [], set()
    for name, text in zip(pieces[1::2], pieces[2::2]):
        if not BLOCK_ID.fullmatch(name) or name in seen:
            raise ValueError(f"block {name!r}: an id is lower case with underscores and unique (§3)")
        seen.add(name)
        head, *parts = DECISION_HEADING.split(text)
        meta = {}
        for line in filter(None, (line.strip() for line in head.splitlines())):
            m = BLOCK_META.fullmatch(line)
            if m is None or m[1] in meta:
                raise ValueError(f"block {name!r}: {line!r} is no `- key: value` line, or repeats its key (§3)")
            meta[m[1]] = m[2].strip()
        sections = [(n, t.strip()) for n, t in zip(parts[0::2], parts[1::2])]
        if [n for n, _ in sections] != list(BLOCK_SECTIONS) or not all(t for _, t in sections):
            raise ValueError(f"block {name!r}: its sections must be ## instructions, ## true and ## false, each with text (§3)")
        sent = [t for _, t in sections]
        digest = hashlib.sha256(json.dumps(sent, ensure_ascii=False).encode()).hexdigest()[:12]
        blocks.append({"id": name, "meta": meta, "instructions": sent[0], "criteria": {"true": sent[1], "false": sent[2]},
                       "hash": digest})
    return blocks


def decision_request(prompt_name: str, model: str, state: str | dict, questions: dict | list | None,
                     wording: str | None = None) -> tuple[str, dict]:
    """(prompt_hash, the request body) for one decision call, the model pinned, zero data retention asked (§3). A prompt
    of choices: `questions` {name: the fields its instructions take}, each sent as a `choice` question with the
    prompt's criteria. A prompt of blocks (decision_blocks): `questions` the block ids to ask, None for every block,
    each sent as a `noul` question with its own instructions and criteria; `state` may be an object, sent as one. A
    prompt with wordings sends `wording`'s, and its hash is that wording's (variant_hash; issue 712)."""
    if not PINNED_DECIDER.fullmatch(model or ""):
        raise ValueError(f"{model!r} is no pinned version, as typesafe-ai/jev-1.14.0 is: an alias can change version or provider (§3)")
    raw, body = load(prompt_name)
    body = select_variant(body, wording)
    if blocks := parse_blocks(body):
        by_id = {b["id"]: b for b in blocks}
        names = list(by_id) if questions is None else list(questions)
        if not names:
            raise ValueError("a decision call asks at least one question (§3)")
        if unknown := [n for n in names if n not in by_id]:
            raise ValueError(f"{prompt_name}.md has no block {unknown[0]!r} (§3)")
        asked = {n: {"type": "noul", "instructions": by_id[n]["instructions"], "criteria": dict(by_id[n]["criteria"])}
                 for n in names}
    else:
        if not questions:
            raise ValueError("a decision call asks at least one question (§3)")
        raw, instructions, criteria = decision_parts(prompt_name, wording)
        asked = {name: {"type": "choice", "instructions": fill(instructions, fields)[0].strip(), "criteria": dict(criteria)}
                 for name, fields in questions.items()}
    phash = prompt_hash(raw) if wording is None else variant_hash(raw, wording)
    return phash, {"model": model, "state": state, "questions": asked,
                              "providerOptions": {"gateway": {"zeroDataRetention": True}}}


def _gateway_cost(body: dict) -> float | None:
    """provider_metadata.gateway.cost, dollars as a string, read as a number; None where the reply gives none."""
    value = ((body.get("provider_metadata") or {}).get("gateway") or {}).get("cost")
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _answers(body: dict, questions: dict, criteria: dict) -> dict:
    """Each asked question's answer, checked: a choice among the criteria, a confidence and probabilities from 0 to 1.
    InvalidReply naming what is wrong (§3)."""
    got, out = body.get("answers") or {}, {}
    for name in questions:
        a = got.get(name)
        if not isinstance(a, dict) or a.get("type") != "choice" or a.get("choice") not in criteria:
            raise InvalidReply(f"question {name!r}: no choice among {', '.join(criteria)} in the reply")
        conf, probs = a.get("confidence"), a.get("probabilities") or {}
        if not _typed(conf, NUMBER) or not 0 <= conf <= 1 or not isinstance(probs, dict) \
                or not all(_typed(v, NUMBER) and 0 <= v <= 1 for v in probs.values()):
            raise InvalidReply(f"question {name!r}: a confidence or probability outside 0 to 1")
        out[name] = {"choice": a["choice"], "confidence": conf, "probabilities": {k: probs[k] for k in criteria if k in probs}}
    return out


def _noul_answers(body: dict, names) -> dict:
    """Each asked noul's answer, the probability of yes: `{"type": "noul", "noul": 0.98}` under its name, a number from
    0 to 1 (§3; issue 526). InvalidReply naming the question for anything else."""
    got, out = body.get("answers") or {}, {}
    for name in names:
        a = got.get(name)
        value = a.get("noul") if isinstance(a, dict) and a.get("type") == "noul" else None
        if not _typed(value, NUMBER) or not 0 <= value <= 1:
            raise InvalidReply(f"question {name!r}: no noul from 0 to 1 in the reply")
        out[name] = value
    return out


def decide(prompt_name: str, *, conn: sqlite3.Connection, job_id: int | None, model: str, state: str | dict,
           questions: dict | list | None, console: bool = False, wording: str | None = None) -> Decision:
    """One decision call to Jev (§3, Decisions): every question about one `state`, a `choice` among the prompt's
    criteria, or for a prompt of blocks a `noul` per asked block, its answer the probability of yes, POSTed with httpx to Vercel's AI Gateway, the model a pinned version and zero data retention on every
    request; the budget checked first, as for any call, with the input at a token per byte as its most; the llm_call row
    written whatever came back, `cost` at policy.prices and the gateway's own `gateway_cost` beside it; with REPLAY_DIR
    set, the reply read from a recording. A 4xx or 5xx reply writes its row with no tokens and raises DecideError, as an
    API error does (§2.1); the key, JOBAGENT_AI_GATEWAY_API_KEY, is read here only and never logged. `console`, a call
    a console request makes with no job: the day's ceiling with the console's overdraft (issue 554). `wording`, one
    wording of a prompt that holds several, as llm.call's (issue 712)."""
    global connection_failures, rate_limited
    refuse_in_request(prompt_name)                   # inside an API request, only a listed route's (§6, issue 405)
    jobs.refuse_in_fetch_lane(conn, job_id)          # the fetch lane makes no model call (§2.1, Lanes)
    if conn.in_transaction:
        raise RuntimeError("no transaction stays open across a model call (§1)")
    pol = policy()
    phash, body = decision_request(prompt_name, model, state, questions, wording)
    first = next(iter(body["questions"].values()))
    filled = json.dumps(body, ensure_ascii=False, sort_keys=True)
    most = len(filled.encode()) * price(pol, model)["input"] / 1_000_000   # the whole price entry, before any call (§3)
    if job_id is not None:
        jobs.stop_point(conn, job_id)
    kept = BENCH_BATCH["decisions"] if BENCH_BATCH is not None and BENCH_BATCH["prompts"] is None and job_id is not None else None
    asked = f"j{job_id}-{prompt_name}-{input_hash(filled)}"
    if kept is not None and asked in kept:           # an earlier round of this job asked it: its answer, no call (issue 2071)
        return Decision(**kept[asked])
    night = check_budget(conn, job_id, prompt_name, len(filled.encode()), pol, model, daily=OVERLAY is None, reserved=most,
                         console=console)
    row = {"job_id": job_id, "prompt": prompt_name, "prompt_hash": phash, "model": model,
           "input_hash": input_hash(filled), "night_of": night}
    if REHEARSAL is not None:                        # a rehearsal: the reply built, nothing sent (issue 1300)
        got = REHEARSAL.decide(prompt_name, model=model, body=body)
    elif REPLAY_DIR is not None:
        path = recording_path(REPLAY_DIR, prompt_name, model, filled)
        if not path.is_file():
            raise LookupError(f"no recording {path} (§3)")
        got = json.loads(path.read_text(encoding="utf-8"))
        if got.get("model") != model:
            raise ValueError(f"{path} was recorded with {got.get('model')!r}, not {model!r} (§3)")
    else:
        key = os.environ.get(GATEWAY_KEY_ENV)
        if not key:
            raise RuntimeError(f"{GATEWAY_KEY_ENV} is not set (§7)")
        import httpx
        try:
            with httpx.Client(timeout=DECIDE_TIMEOUT, transport=gateway_transport) as http:
                response = http.post(GATEWAY_URL, json=body, headers={"Authorization": f"Bearer {key}"})
        except httpx.HTTPError as error:             # no reply: a connection error or a timeout, which may be billed
            log_call(conn, **row, tokens_in=None, tokens_out=None,
                     timeout_cost=most if isinstance(error, httpx.TimeoutException) else None)
            connection_failures += 1
            if job_id is not None and not paid_in_run(conn, job_id):   # a job, free only while it repays nothing (§2.1)
                run_after = conn.execute("SELECT strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)",
                                         (f"+{CONNECTION_DEFER} seconds",)).fetchone()[0]
                raise jobs.Defer(jobs.CONNECTION_ERROR, run_after=run_after) from None
            raise DecideError(None, f"{type(error).__name__}: no reply from the gateway") from None
        try:
            reply_body = response.json()
        except ValueError:
            reply_body = {"text": response.text[:500]}
        got = {"model": model, "status": response.status_code, "body": reply_body if isinstance(reply_body, dict) else {"text": str(reply_body)[:500]}}
    # The gateway answering says nothing of the model API's connection, which connection_failures counts for the
    # worker's pause (§2.1): a Jev reply before each triage must not reset it while Anthropic can't be reached (issue 528).
    keep_reply("decide", prompt_name, model, filled, got)   # a paid bench run's replies/ (issue 1300)
    reply_body, status = got.get("body") or {}, got.get("status")
    if status != 200:
        log_call(conn, **row, tokens_in=None, tokens_out=None)
        if REPLAY_DIR is None and RECORD_DIR is not None:
            _record_decision(prompt_name, model, filled, got)
        detail = reply_body.get("detail") or reply_body.get("error") or reply_body.get("message") or reply_body.get("text") or ""
        if status == 429:                            # a triage slot pauses on it (§2.1, Lanes)
            rate_limited = True
        raise DecideError(status, json.dumps(detail, ensure_ascii=False)[:500] if not isinstance(detail, str) else detail[:500])
    usage = reply_body.get("usage") or {}
    tokens_in, tokens_out = usage.get("input_tokens"), usage.get("output_tokens")
    try:
        dollars, priced = cost(pol, model, tokens_in=tokens_in, tokens_out=tokens_out), None
    except Exception as e:                           # the call is spent: its row comes first, the error after (§3)
        dollars, priced = None, e
    call_id = log_call(conn, **row, tokens_in=tokens_in, tokens_out=tokens_out, cost=dollars, gateway_cost=_gateway_cost(reply_body))
    if priced is not None:
        raise priced
    if REPLAY_DIR is None and RECORD_DIR is not None:  # after the row: a failed write never loses it (§3)
        _record_decision(prompt_name, model, filled, got)
    if job_id is not None:
        jobs.stop_point(conn, job_id)
    try:
        answers = (_noul_answers(reply_body, body["questions"]) if first["type"] == "noul"
                   else _answers(reply_body, questions, first["criteria"]))
    except Exception:
        mark_answered(conn, call_id, False)
        raise
    mark_answered(conn, call_id, True)
    decided = Decision(answers, model, phash, call_id, _gateway_cost(reply_body))
    if kept is not None:
        kept[asked] = asdict(decided)
    return decided


def _record_decision(prompt_name: str, model: str, filled: str, got: dict) -> None:
    path = recording_path(RECORD_DIR, prompt_name, model, filled)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(got, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- the outside reader, over the gateway (§3, The outside reader; issue 1197)
#
# A model of another maker than the writer's reads one drafted answer or cover letter and comments on its sentences
# (docs/writer/judge/DESIGN.md). It is sent by neither call() nor decide(): one POST with httpx to the gateway's
# OpenAI-compatible chat completions endpoint, with the gateway's key, the reply asked as JSON under the schema of the
# caller's pydantic model, and zero data retention asked on every request (`providerOptions.gateway.zeroDataRetention`,
# the field the gateway's documentation gives for this endpoint). A request that does not ask it is never sent, unless
# policy.outside_reader_zdr is false (issue 1207; Robin, Dec 13): then none asks it, since with it the gateway skips
# the OpenAI key he brought (Bring Your Own Key), and the gateway serves the call on that key.

OUTSIDE_URL = "https://ai-gateway.vercel.sh/v1/chat/completions"   # the gateway's OpenAI-compatible endpoint (§3, §12)
OUTSIDE_READERS = ("report",)                        # policy.outside_reader: absent is off, report the one value (§7)
OUTSIDE_MAX_TOKENS = 4000                            # the reply's most where policy.max_tokens has no read_outside line
OUTSIDE_EFFORT = "low"                               # reasoning asked low (judge/DESIGN.md §4), the gateway's `reasoning.effort`
OUTSIDE_TIMEOUT = 300                                # seconds per request
OUTSIDE_JOB = "## The job"                           # the heading the filled fields start at: the user message from it on
OUTSIDE_NAME = re.compile(r"([a-z0-9][a-z0-9-]*)/([A-Za-z0-9][A-Za-z0-9._-]*)")   # provider/model, as the gateway names it


class ReplyCut(InvalidReply):
    """An outside reply cut at its max_tokens, finish_reason `length`, whether its reasoning or its text used them
    (issue 1300): a reply not read, as call's `max_tokens` stop is."""
    reason = "max_tokens"


class ReplyRefused(InvalidReply):
    """An outside reply whose model declined, `message.refusal` (issue 1300): a reply not read, as call's `refusal`."""
    reason = "refusal"


class OutsideRefused(ValueError):
    """An outside call refused before anything is sent (§3): its model is Anthropic's, is no gateway name or has no
    price, or the request would not ask zero data retention."""


@dataclass(frozen=True)
class Outside:
    """A validated reply of the outside reader (§3): its fields, the model's name as the reply reports it, the prompt's
    hash, the row's id and the gateway's own cost where the reply gives one."""
    fields: dict
    model: str
    prompt_hash: str
    llm_call_id: int
    gateway_cost: float | None


def outside_model_errors(model, pol: dict | None = None) -> list[str]:
    """Why `model` can't be the outside reader's, in plain words, [] when it can (§3, §7): a gateway name, provider/model,
    whose provider is not anthropic and which names no Claude model, and, with `pol`, an entry in policy.prices."""
    out = []
    m = OUTSIDE_NAME.fullmatch(model) if isinstance(model, str) else None
    if isinstance(model, str) and (model.casefold().startswith("anthropic/") or "claude" in model.casefold()):
        out.append(f"{model!r} is Anthropic's: the outside reader is a model of another maker than the writer's")
    elif m is None:
        out.append(f"{model!r} is no gateway name, provider/model, as openai/gpt-6.1-terra is")
    if pol is not None and not (isinstance(pol.get("prices"), dict) and model in pol["prices"]):
        out.append(f"policy.prices has no entry for {model!r}")
    return out


def outside_reader(pol: dict | None = None) -> str | None:
    """policy.outside_reader, None when absent: off (§7)."""
    return (policy() if pol is None else pol).get("outside_reader")


def outside_reader_errors(pol: dict) -> list[str]:
    """The start check's words for policy.outside_reader (§7): absent passes; `report` needs models.read_outside, a model
    of another maker with its price in policy.prices, and its max_tokens; any other value is refused. And
    policy.outside_reader_zdr, absent or a boolean (issue 1207)."""
    zdr = pol.get("outside_reader_zdr", True)
    out = [] if isinstance(zdr, bool) else [f"outside_reader_zdr ({zdr!r}, not true or false; absent is true)"]
    if "outside_reader" not in pol:
        return out
    value = pol["outside_reader"]
    if value not in OUTSIDE_READERS:
        return out + [f"outside_reader ({value!r}, not {' or '.join(OUTSIDE_READERS)}; absent is off)"]
    models = pol.get("models") if isinstance(pol.get("models"), dict) else {}
    tokens = pol.get("max_tokens") if isinstance(pol.get("max_tokens"), dict) else {}
    model = models.get("read_outside")
    if model is None:
        out.append("models.read_outside (missing: outside_reader report needs it)")
    else:
        out += [f"models.read_outside ({why})" for why in outside_model_errors(model)]
        if isinstance(model, str) and not (isinstance(pol.get("prices"), dict) and isinstance(pol["prices"].get(model), dict)):
            out.append(f"prices.{model} (missing: outside_reader report needs it)")
    if not _typed(tokens.get("read_outside", _ABSENT), int):
        out.append("max_tokens.read_outside (missing: outside_reader report needs it)")
    return out


def outside_parts(prompt_name: str) -> tuple[str, str, str]:
    """(raw file, the task text, the part below it) of an outside prompt (§3): its body split at OUTSIDE_JOB, its cache
    mark taken out, since the gateway's request has no cache control (a provider caches a repeated opening itself). The
    task text may hold fields since issue 1273, read_text's material block, the same bytes for every call of a form;
    `outside_request` fills both parts. ValueError on any other shape."""
    if prompt_name not in (*OUTSIDE_PROMPTS, *OUTSIDE_KEPT):
        raise ValueError(f"{prompt_name!r} is no outside: prompt of §3 {OUTSIDE_PROMPTS}")
    raw, body = load(prompt_name)
    task, sep, rest = MARK_LINE.sub("", body).partition(OUTSIDE_JOB + "\n")
    if not sep or not task.strip():
        raise ValueError(f"{prompt_name}.md must hold its task text above a {OUTSIDE_JOB!r} line (§3)")
    return raw, task.strip() + "\n", sep + rest


def outside_request(prompt_name: str, model: str, fields: dict, reply: "type[BaseModel]", max_tokens: int,
                    zdr: bool = True) -> tuple[str, dict]:
    """(prompt_hash, the request body) of one outside call (§3): the task text as the system message, the filled fields
    as the user message, the reply's schema from `reply` (output_schema, strict), the reply's most and low reasoning, and
    zero data retention asked unless `zdr` is false, policy.outside_reader_zdr (issue 1207), when the body carries no
    providerOptions at all. OutsideRefused for a model of Anthropic's or no gateway name."""
    if errors := outside_model_errors(model):
        raise OutsideRefused(errors[0])
    raw, task, below = outside_parts(prompt_name)
    names = lambda part: {n for _, n, _, _ in string.Formatter().parse(part) if n}   # noqa: E731
    above = names(task)
    if missing := (above | names(below)) - set(fields):
        raise KeyError(f"prompt fields missing: {sorted(missing)}")
    task = "".join(fill(task, {k: v for k, v in fields.items() if k in above})).strip() + "\n"
    user = "".join(fill(below, {k: v for k, v in fields.items() if k not in above})).strip() + "\n"
    body = {"model": model,
            "messages": [{"role": "system", "content": task}, {"role": "user", "content": user}],
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": prompt_name, "schema": output_schema(reply), "strict": True}},
            "max_completion_tokens": max_tokens, "reasoning": {"effort": OUTSIDE_EFFORT}}
    if zdr:
        body["providerOptions"] = {"gateway": {"zeroDataRetention": True}}
    return prompt_hash(raw), body


def zero_retention_asked(body: dict) -> bool:
    return ((body.get("providerOptions") or {}).get("gateway") or {}).get("zeroDataRetention") is True


def _outside_cost(body: dict) -> float | None:
    """The gateway's cost where the reply gives one: providerMetadata.gateway.cost, or provider_metadata's, dollars as a
    string; None where it gives none (the raw chat completions reply is not documented to carry it)."""
    for key in ("providerMetadata", "provider_metadata"):
        value = ((body.get(key) or {}).get("gateway") or {}).get("cost")
        if value is not None:
            try:
                return float(value)
            except (TypeError, ValueError):
                return None
    return None


def outside(prompt_name: str, *, conn: sqlite3.Connection, job_id: int | None, model: str, fields: dict,
            reply: "type[BaseModel]", max_tokens: int | None = None) -> Outside:
    """One call of the outside reader (§3, The outside reader): refused in the fetch lane and inside an open transaction;
    `model` refused before anything is sent when it is Anthropic's, no gateway name or has no price; the budget checked
    first in dollars, the request's bytes at a token a byte and its max_tokens at the output price as its most, off the
    job's token ceiling (OFF_CEILING) and inside the day's dollars; one POST with httpx to OUTSIDE_URL, the key in
    JOBAGENT_AI_GATEWAY_API_KEY read here only and never logged; the llm_call row written whatever comes back, with the
    model's name as the reply reports it, `cost` at policy.prices of `model` and `gateway_cost` where the reply gives
    one. A 4xx or 5xx writes its row with no tokens and raises DecideError, as decide does; no reply at all defers a job
    with nothing paid in its run, as decide does, else raises DecideError; a reply not JSON, or not `reply`'s shape,
    raises InvalidReply after its row. With REPLAY_DIR set the reply is read from a recording, and RECORD_DIR records
    it, as decide's. `max_tokens`, the reply's most: policy.max_tokens.read_outside where None, else OUTSIDE_MAX_TOKENS
    (a bench runs with no line). Zero data retention is asked as policy.outside_reader_zdr says, absent true; a value
    not a boolean is refused before anything is sent (issue 1207)."""
    global connection_failures, rate_limited
    refuse_in_request(prompt_name)
    jobs.refuse_in_fetch_lane(conn, job_id)
    if conn.in_transaction:
        raise RuntimeError("no transaction stays open across a model call (§1)")
    pol = policy()
    if errors := outside_model_errors(model, pol):
        raise OutsideRefused("; ".join(errors) + " (§3, §7)")
    if max_tokens is None:
        max_tokens = (pol.get("max_tokens") or {}).get(REVIEW_LINE) or OUTSIDE_MAX_TOKENS
    zdr = pol.get("outside_reader_zdr", True)
    if not isinstance(zdr, bool):
        raise OutsideRefused(f"outside_reader_zdr ({zdr!r}, not true or false; absent is true): not sent (§3, §7)")
    phash, body = outside_request(prompt_name, model, fields, reply, max_tokens, zdr=zdr)
    if zdr and not zero_retention_asked(body):       # never sent without it while the knob asks it (Robin, Dec 12)
        raise OutsideRefused("the request does not ask zero data retention: not sent (§3)")
    filled = json.dumps(body, ensure_ascii=False, sort_keys=True)
    rates = price(pol, model)
    most = (len(filled.encode()) * rates["input"] + max_tokens * rates["output"]) / 1_000_000
    if job_id is not None:
        jobs.stop_point(conn, job_id)
    night = check_budget(conn, job_id, prompt_name, len(filled.encode()) + max_tokens, pol, model,
                         daily=OVERLAY is None, reserved=most)
    row = {"job_id": job_id, "prompt": prompt_name, "prompt_hash": phash, "model": model,
           "input_hash": input_hash(filled), "night_of": night, "effort": OUTSIDE_EFFORT,
           "schema_hash": schema_hash(body["response_format"]["json_schema"]["schema"])}
    import httpx
    no_reply = None
    if REHEARSAL is not None:                        # a rehearsal: the reply built, nothing sent (issue 1300)
        got = REHEARSAL.outside(prompt_name, model=model, reply=reply, body=body, max_tokens=max_tokens)
    elif REPLAY_DIR is not None:
        path = recording_path(REPLAY_DIR, prompt_name, model, filled)
        if not path.is_file():
            raise LookupError(f"no recording {path} (§3)")
        got = json.loads(path.read_text(encoding="utf-8"))
        if got.get("model") != model:
            raise ValueError(f"{path} was recorded with {got.get('model')!r}, not {model!r} (§3)")
        no_reply = replayed_error(got, gateway=True)  # a recorded timeout fails as it did (issue 1300)
    else:
        key = os.environ.get(GATEWAY_KEY_ENV)
        if not key:
            raise RuntimeError(f"{GATEWAY_KEY_ENV} is not set (§7)")
        try:
            with httpx.Client(timeout=OUTSIDE_TIMEOUT, transport=gateway_transport) as http:
                response = http.post(OUTSIDE_URL, json=body, headers={"Authorization": f"Bearer {key}"})
        except httpx.HTTPError as error:
            no_reply = error
            got = {"model": model, "error": error_said(error)}
            keep_reply("gateway", prompt_name, model, filled, got)   # kept, as a reply is (issue 1300)
            if RECORD_DIR is not None:
                _record_decision(prompt_name, model, filled, got)
        else:
            try:
                reply_body = response.json()
            except ValueError:
                reply_body = {"text": response.text[:500]}
            got = {"model": model, "status": response.status_code,
                   "body": reply_body if isinstance(reply_body, dict) else {"text": str(reply_body)[:500]}}
    if no_reply is not None:                         # no reply: a connection error or a timeout, which may be billed
        log_call(conn, **row, tokens_in=None, tokens_out=None,
                 timeout_cost=most if isinstance(no_reply, httpx.TimeoutException) else None)
        connection_failures += 1
        if job_id is not None and not paid_in_run(conn, job_id):
            run_after = conn.execute("SELECT strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)",
                                     (f"+{CONNECTION_DEFER} seconds",)).fetchone()[0]
            raise jobs.Defer(jobs.CONNECTION_ERROR, run_after=run_after) from None
        raise DecideError(None, f"{type(no_reply).__name__}: no reply from the gateway") from None
    keep_reply("gateway", prompt_name, model, filled, got)   # a paid bench run's replies/ (issue 1300)
    reply_body, status = got.get("body") or {}, got.get("status")
    reported = reply_body.get("model") if isinstance(reply_body.get("model"), str) and reply_body.get("model") else model
    if status != 200:
        log_call(conn, **row, tokens_in=None, tokens_out=None)
        if REPLAY_DIR is None and RECORD_DIR is not None:
            _record_decision(prompt_name, model, filled, got)
        error = reply_body.get("error")
        detail = (error.get("message") if isinstance(error, dict) else error) or reply_body.get("detail") \
            or reply_body.get("message") or reply_body.get("text") or ""
        if status == 429:
            rate_limited = True
        raise DecideError(status, json.dumps(detail, ensure_ascii=False)[:500] if not isinstance(detail, str) else detail[:500])
    usage = reply_body.get("usage") or {}
    tokens_in, tokens_out = usage.get("prompt_tokens"), usage.get("completion_tokens")
    try:
        dollars, priced = cost(pol, model, tokens_in=tokens_in, tokens_out=tokens_out), None
    except Exception as e:                           # the call is spent: its row comes first, the error after (§3)
        dollars, priced = None, e
    thinking = ((usage.get("completion_tokens_details") or {}).get("reasoning_tokens"))
    call_id = log_call(conn, **{**row, "model": reported}, tokens_in=tokens_in, tokens_out=tokens_out, cost=dollars,
                       gateway_cost=_outside_cost(reply_body), thinking_tokens=thinking if isinstance(thinking, int) else None)
    if priced is not None:
        raise priced
    if REPLAY_DIR is None and RECORD_DIR is not None:
        _record_decision(prompt_name, model, filled, got)
    if job_id is not None:
        jobs.stop_point(conn, job_id)
    try:
        choices = reply_body.get("choices") or [{}]
        message = (choices[0] or {}).get("message") or {}
        text = message.get("content")
        if isinstance(message.get("refusal"), str) and message["refusal"].strip():   # the model declined (issue 1300)
            raise ReplyRefused(f"the model refused: {message['refusal'][:300]}")
        if (choices[0] or {}).get("finish_reason") == "length":   # cut at max_tokens, its reasoning included (issue 1300)
            reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
            said = lambda n: f"{n:,}" if isinstance(n, int) else str(n)   # noqa: E731
            raise ReplyCut(f"the reply was cut at its max_tokens, {max_tokens:,}: {said(tokens_out)} tokens out"
                           + (f", {said(reasoning)} of them reasoning" if isinstance(reasoning, int) else "")
                           + ("; no text" if not isinstance(text, str) or not text.strip() else ""))
        if not isinstance(text, str) or not text.strip():
            raise InvalidReply("the reply holds no text in choices[0].message.content")
        parsed = reply.model_validate(extract_json(text))
    except Exception as e:
        mark_answered(conn, call_id, False)
        if isinstance(e, InvalidReply):
            raise
        raise InvalidReply(f"the reply is not the shape asked for: {str(e).splitlines()[0][:300]}") from None
    mark_answered(conn, call_id, True)
    return Outside(parsed.model_dump(), reported, phash, call_id, _outside_cost(reply_body))
