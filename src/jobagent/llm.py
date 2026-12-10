"""
The model gateway: prompt files, hashing, the token ceiling, llm_call rows and
replay. Implements the design document, §3, and the Budget paragraph of §2.1.

Every model call goes through call(). It loads a prompt from prompts/, fills
it in, checks the job's ceiling, sends it (or, with REPLAY_DIR set, reads a
recorded reply), writes the llm_call row whatever came back, and validates the
reply against the caller's pydantic model. The anthropic SDK is imported only
for a live call: it takes seconds to import, most processes never make one,
and this release installs without it.

A REDUCED MODULE. The functions here are the working system's, and call() is
its call() with these parts cut, each of which ships with the stage that needs
it: the day's and the night's cost ceilings and the price table behind them,
the overnight batches, the decision model's calls, structured-output schemas,
a prompt's wording variants and brief wording, the console's settings laid
over the file's, and the connection-error deferral. What is left is the
contract every call keeps: one prompt file, one hash, one row, one validated
reply, and a recording that answers exactly one filled prompt.
"""

import functools
import hashlib
import json
import os
import re
import sqlite3
import string
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from jobagent import db, jobs
from jobagent.yamlio import load_yaml  # noqa: F401  llm.load_yaml, as callers name it

if TYPE_CHECKING:                                    # the caller's reply model brings pydantic; the worker's start needn't
    from pydantic import BaseModel

PROMPTS = Path(__file__).resolve().parent / "prompts"
PROFILE = "profile.yaml"                            # in db.config_dir(): its `policy` block is every knob (§7)
REPLAY_DIR: Path | None = None                      # set: replies come from recordings here, never the API (§3)
RECORD_DIR: Path | None = None                      # set: live replies are also written here
KEY_ENV = "JOBAGENT_ANTHROPIC_API_KEY"              # the model key, read only here (§3, §7)
TIMEOUT = 600                                       # seconds per request (§3)
BASE_URL = "https://api.anthropic.com"              # pinned: never read from the environment (§3, §7)
HIDDEN_ENV = ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")   # never reach the client, even as a fallback (§3)
CACHE_MARK = "<!-- cache -->"                       # a line ending a prompt's fixed part (§3)

MARK_LINE = re.compile(r"^" + re.escape(CACHE_MARK) + r"$\n?", re.M)
# The leading notes block, for people only; a line that is exactly the mark is never notes (§3).
NOTES = re.compile(r"\A(?!" + re.escape(CACHE_MARK) + r"$)<!--.*?-->\n?", re.S | re.M)
FENCE = re.compile(r"```json[ \t]*\n(.*?)```", re.S)


@dataclass(frozen=True)
class Reply:
    """A validated reply, with what the caller stamps on the rows it writes (§1, §3)."""
    fields: dict
    model: str
    prompt_hash: str
    llm_call_id: int


def load(prompt_name: str) -> tuple[str, str]:
    """(raw file, body without its leading notes block). An unknown name, or a cache mark with nothing above it,
    raises ValueError (§3)."""
    path = PROMPTS / f"{prompt_name}.md"
    if not re.fullmatch(r"[a-z_]+", prompt_name) or not path.is_file():
        raise ValueError(f"no prompt {prompt_name!r} in {PROMPTS} (§3)")
    raw = path.read_text(encoding="utf-8")
    body = NOTES.sub("", raw, count=1)
    parts = MARK_LINE.split(body)
    if len(parts) > 1 and not parts[0].strip():
        raise ValueError(f"{prompt_name}.md has nothing above its {CACHE_MARK} line (§3)")
    return raw, body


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


def content(parts: list[str], ttl: str | None = None) -> list[dict]:
    """The user message's blocks: the part above the mark cached, for an hour when
    `ttl` says 1h, otherwise for the API's default five minutes, the rest plain (§3)."""
    if len(parts) == 1:
        return [{"type": "text", "text": parts[0]}]
    above, below = parts
    control = {"type": "ephemeral", "ttl": "1h"} if ttl == "1h" else {"type": "ephemeral"}
    blocks = [{"type": "text", "text": above, "cache_control": control}]
    if below.strip():
        blocks.append({"type": "text", "text": below})
    return blocks


_PARSED: dict[str, object] = {}                     # file text -> its parsed YAML; an edit is a new key


def policy(path: str | Path | None = None) -> dict:
    """`policy` from the profile file, read on every call, so an edit applies at once. The parse is reused while
    the text is unchanged; a missing file or block raises (§7)."""
    p = Path(path or db.config_dir() / PROFILE)
    if not p.is_file():
        raise FileNotFoundError(f"{p} not found: llm.py reads policy from it (§7)")
    text = p.read_text(encoding="utf-8")
    if text not in _PARSED:
        _PARSED.clear()
        _PARSED[text] = load_yaml(text)
    pol = (_PARSED[text] or {}).get("policy")
    if not isinstance(pol, dict):
        raise ValueError(f"{p} has no policy block (§7)")
    return json.loads(json.dumps(pol))               # a copy: a caller's change never reaches the next read


def knob(pol: dict, key: str, name: str):
    """policy[key][name], or KeyError naming what is missing. No defaults (§7)."""
    try:
        return pol[key][name]
    except (KeyError, TypeError):
        raise KeyError(f"policy.{key} has no entry for {name!r} (§7)") from None


# Every key of the policy block this release reads, with the type of its value, and the type of each entry of the
# ones keyed by name. A type is exact: true is never an int, and 1 never a bool.
KNOBS = {"empty_streak_alarm": int, "yoe_flag_threshold": int, "evidence_check": bool,
         "token_ceiling": dict, "models": dict, "max_tokens": dict, "effort": dict, "cache_ttl": dict}
ENTRIES = {"token_ceiling": int, "models": str, "max_tokens": int, "effort": str, "cache_ttl": str}
EFFORTS = ("low", "medium", "high", "xhigh", "max")  # output_config.effort's levels; a prompt may have no entry (§3, §7)
CACHE_TTLS = ("5m", "1h")                            # a prompt's cached block; no entry is the API's default, 5m (§3, §7)
PROMPT_NAMES = ("triage", "evidence_check")          # the prompts whose models and max_tokens must be set


def _typed(value, kind) -> bool:
    return type(value) is kind


def knob_errors(pol: dict) -> list[str]:
    """Everything wrong with a policy block, one line each: a missing key, a wrong type, a job kind with no token
    ceiling, a prompt with no model or max_tokens, an effort or cache_ttl that is not a level (§7). The worker refuses
    to start on any of them, so a bad knob is found before a call is paid for."""
    errors = [f"policy has no {key}" for key in KNOBS if key not in pol]
    errors += [f"policy.{key} is {pol[key]!r}, not {kind.__name__}" for key, kind in KNOBS.items()
               if key in pol and not _typed(pol[key], kind)]
    for key, kind in ENTRIES.items():
        entries = pol.get(key) if isinstance(pol.get(key), dict) else {}
        errors += [f"policy.{key}.{name} is {value!r}, not {kind.__name__}" for name, value in entries.items()
                   if not _typed(value, kind)]
    for key, names in (("token_ceiling", jobs.KINDS), ("models", PROMPT_NAMES), ("max_tokens", PROMPT_NAMES)):
        if isinstance(pol.get(key), dict):
            errors += [f"policy.{key} has no entry for {name!r}" for name in names
                       if name not in pol[key] and not (key == "token_ceiling" and name in jobs.FETCH_KINDS)]
    for key, levels in (("effort", EFFORTS), ("cache_ttl", CACHE_TTLS)):
        entries = pol.get(key) if isinstance(pol.get(key), dict) else {}
        errors += [f"policy.{key}.{name} is {value!r}, not one of {', '.join(levels)}" for name, value in entries.items()
                   if isinstance(value, str) and value not in levels]
    return errors


def evidence_check(pol: dict | None = None) -> bool:
    """policy.evidence_check: does the evidence check call its model (§2.4, §7)."""
    pol = policy() if pol is None else pol
    return pol.get("evidence_check") is not False


def check_key() -> None:
    """A live call needs the key; a replayed one never reads it (§7)."""
    if REPLAY_DIR is None and not os.environ.get(KEY_ENV):
        raise RuntimeError(f"{KEY_ENV} is not set (§7)")


def spent(conn: sqlite3.Connection, *, since: str, job_id: int | None = None) -> int:
    """Every token over the llm_call rows since `since`, plain input, cache reads
    and writes and output, NULL as 0, for one job or, with job_id None, for
    every call: what a job's ceiling counts (§2.1 Budget)."""
    sql = ("SELECT COALESCE(SUM(COALESCE(tokens_in, 0) + COALESCE(cache_read_tokens, 0)"
           " + COALESCE(cache_write_tokens, 0) + COALESCE(tokens_out, 0)), 0)"
           " FROM llm_call WHERE created_at >= ?")
    args: tuple = (since,)
    if job_id is not None:
        sql, args = sql + " AND job_id = ?", (*args, job_id)
    return conn.execute(sql, args).fetchone()[0]


def check_budget(conn: sqlite3.Connection, job_id: int | None, prompt_name: str, max_tokens: int, pol: dict) -> None:
    """Before a call: spent tokens plus this prompt's max_tokens against the job's ceiling, which parks the job
    (§2.1 Budget). A call with no job has no ceiling."""
    if job_id is None:
        return
    job = db.get(conn, "job", job_id)
    if job["started_at"] is None:
        raise ValueError(f"job {job_id} has never started; its ceiling counts from started_at (§2.1)")
    ceiling = knob(pol, "token_ceiling", job["kind"])
    used = spent(conn, since=job["started_at"], job_id=job_id)
    if used + max_tokens > ceiling:
        raise jobs.NeedsInput("token_ceiling", detail={"prompt": prompt_name, "spent": used, "ceiling": ceiling})


def log_call(conn: sqlite3.Connection, *, job_id: int | None, prompt: str, prompt_hash: str,
             model: str, tokens_in: int | None, tokens_out: int | None, input_hash: str | None = None,
             cache_read_tokens: int | None = None, cache_write_tokens: int | None = None,
             effort: str | None = None) -> int:
    """Write the llm_call row (§1) and return its id. call() always passes input_hash and the effort it sent,
    and the cache counts with any tokens. The row is written in a transaction, so a patient connection waits out
    the other writers at its BEGIN rather than losing a paid call's row to the busy timeout."""
    with db.transaction(conn):
        return db.insert(conn, "llm_call", {"job_id": job_id, "prompt": prompt, "prompt_hash": prompt_hash,
                                            "model": model, "tokens_in": tokens_in, "tokens_out": tokens_out,
                                            "input_hash": input_hash, "cache_read_tokens": cache_read_tokens,
                                            "cache_write_tokens": cache_write_tokens, "effort": effort})


def replay_key(model: str, filled: str, effort: str | None = None) -> str:
    """A recording's name: the model, the effort when one is sent, and the whole filled prompt, so a different
    effort is a different recording (§3)."""
    head = f"{model}\n{effort}" if effort else model
    return hashlib.sha256(f"{head}\n{filled}".encode()).hexdigest()[:16]


def recording_path(root: Path, prompt_name: str, model: str, filled: str, effort: str | None = None) -> Path:
    return Path(root) / prompt_name / f"{replay_key(model, filled, effort)}.json"


class InvalidReply(ValueError):
    """A model's reply that holds no usable JSON: the retry rule (§3)."""


def extract_json(text: str) -> dict:
    """The JSON object in a reply: inside a ```json fence when there is one,
    otherwise from the first { to the last }. Anything else raises ValueError (§3)."""
    if m := FENCE.search(text):
        candidate = m[1]
    else:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end < start:
            raise InvalidReply(f"the reply holds no JSON object: {text[:500]!r}")   # a refusal shows what the model said
        candidate = text[start:end + 1]
    try:
        value = json.loads(candidate)
    except json.JSONDecodeError as e:
        raise InvalidReply(f"the reply is not JSON: {e}") from None
    if not isinstance(value, dict):
        raise InvalidReply(f"the reply is JSON {type(value).__name__}, not an object")
    return value


@functools.cache
def client():
    """The process's one model client, built on the first live call: the
    pipeline's own key and BASE_URL passed explicitly, the SDK's default
    retries, a 600 s timeout (§3). HIDDEN_ENV is out of the environment while
    the SDK builds it, so neither can fill an argument the SDK sees as None."""
    key = os.environ.get(KEY_ENV)
    if not key:
        raise RuntimeError(f"{KEY_ENV} is not set (§7)")
    try:
        import anthropic
    except ImportError:
        raise RuntimeError("a live call needs the anthropic package: pip install -e '.[live]'") from None
    hidden = {name: os.environ.pop(name) for name in HIDDEN_ENV if name in os.environ}
    try:
        return anthropic.Anthropic(api_key=key, base_url=BASE_URL, timeout=TIMEOUT)
    finally:
        os.environ.update(hidden)


def request_params(model: str, blocks: list[dict], max_tokens: int, effort: str | None = None) -> dict:
    """One request's parameters, as messages.create takes them: output_config only when the prompt has an effort (§3)."""
    return {"model": model, "max_tokens": max_tokens, "messages": [{"role": "user", "content": blocks}],
            **({"output_config": {"effort": effort}} if effort else {})}


def reply_of(response, model: str, effort: str | None = None) -> dict:
    """A message as a recording holds it (§3)."""
    usage = response.usage
    return {"model": model, **({"effort": effort} if effort else {}),
            "text": "".join(b.text for b in response.content if b.type == "text"),
            "stop_reason": response.stop_reason,
            "tokens_in": usage.input_tokens,
            "cache_read_tokens": usage.cache_read_input_tokens or 0,
            "cache_write_tokens": usage.cache_creation_input_tokens or 0,
            "tokens_out": usage.output_tokens}


def send(api, model: str, blocks: list[dict], max_tokens: int, effort: str | None = None) -> dict:
    """One live request; the reply as a recording holds it (§3)."""
    return reply_of(api.messages.create(**request_params(model, blocks, max_tokens, effort)), model, effort)


def call(prompt_name: str, *, conn: sqlite3.Connection, job_id: int | None, reply: "type[BaseModel]",
         model: str | None = None, **fields) -> Reply:
    """Load, fill, hash, check the budget, call, log, validate (§3)."""
    jobs.refuse_in_fetch_lane(conn, job_id)          # the fetch lane makes no model call (§2.1, Lanes)
    if conn.in_transaction:
        raise RuntimeError("no transaction stays open across a model call (§1)")
    pol = policy()
    raw, body = load(prompt_name)
    phash = prompt_hash(raw)
    parts = fill(body, fields)
    filled = f"{CACHE_MARK}\n".join(parts)
    model = model or knob(pol, "models", prompt_name)
    max_tokens = knob(pol, "max_tokens", prompt_name)
    if "effort" not in pol:
        raise KeyError("policy has no effort (§7)")
    effort = pol["effort"].get(prompt_name)          # no entry sends none (§3)
    if "cache_ttl" not in pol:
        raise KeyError("policy has no cache_ttl (§7)")
    ttl = pol["cache_ttl"].get(prompt_name)
    check_budget(conn, job_id, prompt_name, max_tokens, pol)
    row = {"job_id": job_id, "prompt": prompt_name, "prompt_hash": phash, "model": model,
           "input_hash": input_hash(filled), "effort": effort}
    if REPLAY_DIR is not None:
        path = recording_path(REPLAY_DIR, prompt_name, model, filled, effort)
        if not path.is_file():
            raise LookupError(f"no recording {path} (§3): a recording answers exactly one filled prompt")
        got = json.loads(path.read_text(encoding="utf-8"))
        if got.get("model") != model:
            raise ValueError(f"{path} was recorded with {got.get('model')!r}, not {model!r} (§3)")
    else:
        api = client()
        try:
            got = send(api, model, content(parts, ttl), max_tokens, effort)
        except Exception:
            log_call(conn, **row, tokens_in=None, tokens_out=None)   # the attempt is on record whatever came back
            raise
    call_id = log_call(conn, **row, tokens_in=got["tokens_in"], tokens_out=got["tokens_out"],
                       cache_read_tokens=got.get("cache_read_tokens", 0),    # a recording without them read as 0 (§3)
                       cache_write_tokens=got.get("cache_write_tokens", 0))
    if REPLAY_DIR is None and RECORD_DIR is not None:  # after the row: a failed write never loses it (§3)
        path = recording_path(RECORD_DIR, prompt_name, model, filled, effort)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(got, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if got["stop_reason"] == "max_tokens":
        raise jobs.NeedsInput("max_tokens", detail={"prompt": prompt_name, "max_tokens": max_tokens, "llm_call_id": call_id})
    if got["stop_reason"] != "end_turn":             # a refusal, and anything the caller has no use for (§3)
        raise jobs.NeedsInput(got["stop_reason"], detail={"prompt": prompt_name, "llm_call_id": call_id,
                                                          "text": got.get("text") or ""})
    validated = reply.model_validate(extract_json(got["text"]))   # pydantic's ValidationError is a ValueError
    return Reply(validated.model_dump(), model, phash, call_id)
