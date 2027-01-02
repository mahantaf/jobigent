"""
python -m jobagent.cli: the command line. Implements docs/architecture.md §3
(`eval`, step 4), §8 (`poll`, `discover` and `install-schedule`, step 7), §2.4
(`calibrate` and `retriage`, step 5d; `compare`, step 5e; `recheck`, issue 143), §2.1 (the backlog) and
§2.6 (the benchmark, in bench.py).

`poll` and `discover` enqueue the nightly poll_all and the weekly re-run of
unresolved companies at priority 0, above every background triage (§2.1, §2.2). `install-schedule` writes the
four LaunchAgents and loads them with launchctl on macOS, and on Linux writes the
checkout's systemd user units and starts them with systemctl --user; it reaches
either only through its `run` argument, so tests record the commands instead of
running them (§8).

`eval` runs a prompt for real, outside pytest and outside any job, one case per
line of a JSONL file, and prints each reply for you to read. With --record it
also writes each reply as the recording replay reads in tests.

`backlog-hold`, `backlog-hold-failed` and `backlog-release` print a count (§2.1).

`run --recorded` (issue 1319, §3, The offline demo) polls the example candidate's boards from examples/boards and takes
every posting through gate 1, triage and the evidence check on the hand-written replies in examples/replies, in its own
database, var/jobigent.db, with no network and no key, and prints what happened. `rekey-recordings` renames each of those
replies whose key an edit to a prompt, the example ledger or a board changed, found by its `for` line; `--check` renames
nothing.

`regate` (issue 189, §2.4) reads today's gate 1 over the stored postings still waiting untriaged, with no model call;
`--dry-run` writes nothing.

`jev-queue` (issue 526, §2.4) asks Jev about every posting the queue shows, one call each with every block of
the Jev gate's registry, jev_gate.md, the estimate first and nothing sent without --yes, and archives what a block rejects,
never a posting you added, brought back or kept in the blind test (issue 537).

`jev-test` (issue 530, §2.4) is the blind test of Jev: `run` asks Jev about the queue and a sample of untriaged
postings, archiving nothing and showing nothing of its answers; `label` asks the user keep, never or unsure for each, in the
terminal; `score` sets the user's labels against Jev's decisions; `archive` archives the user's nevers and Jev's rejects the user didn't keep,
and marks the user's keeps kept (issue 537), so no later Jev read archives them.

`jev-regression` (issue 602, §2.4, On by default) measures a block that reads the description: `run` sends Fable's
regression set, each case alone and the long cases embedded in the user's filler, checks the assembly first, prints the
estimate and sends nothing without --yes, and prints bar 1 and bar 2; `run --titles` measures the first call's blocks on
Fable's title rows the same way, each row's outcome beside the one expected (issue 1699); `report` lists from a jev-test file the postings
bar 3 asks the user to read, with no call.

`posting-read` (issue 1700, §2.4, The description read measured) measures posting_read.md, Claude Haiku's read of a
description, on Fable's cases: `run` prints the estimate first and sends nothing without --yes or above --cap, one at a
time or with --batch, and prints each case's answer beside the expected one, a wrong skip apart, and the shares of broken
replies, quotes not found and answers with no quote; a run stopped while its batch was out is gone on with by the next,
which collects it; `report` prints each skip's quotes and reasoning, with no call.

`jev-replay` (issue 1701, §2.4, The replay by name) asks the new title and description reads about the postings of the
last 60 days, read from a `.backup` copy, and changes none: `titles` one Jev call for each company and title, `years` the
500 newest Senior ones by both arms of the years, `unsure` up to 150 unsure ones by Haiku; each prints its estimate, sends
nothing without --yes or above --cap, and goes on where a stopped run left off; `report` writes, with no call, what would
come back, what is newly skipped and which of those skips look wrong, by name.

`jev-text` (issue 1183, §2.6, The whole-text writer) measures jev_text.md on Fable's regression set: `run` builds every
row's request, prints the number of calls and the estimate and sends nothing without --yes or above --cap, one call a
row, writing every row's probabilities for Fable; `report` prints each block against the fixture's bar, with no call.

`jev-fields` (issue 554, §2.7) measures Jev's read of a form: `--regression` sends Fable's regression set, the estimate
first and nothing without --yes, and prints Fable's section 4.2 numbers; `--stored` sets each stored form's read beside
today's group, with no call; `--lists` (issue 1792) writes, with no call, the kept fields Jev's read would newly fill, newly
draft or newly leave to the user, and every legal one, by name; `--replay` (issue 1804) reads every kept form again with today's
prompt, the estimate first and nothing without --yes, and goes on where a stopped run left off; `--dry-decide` says, with no
call, what `decide` would put in each of those fields, its two lists of the user's values written beside the replay's and never
printed.

`jev-options` (issue 1804, §2.7, An option's other words) measures Jev's read of what a question's options mean:
`--regression` on the marked rows of option_regression.yaml, `--stored` on the kept forms' own questions, for `jev-fields
--dry-decide`, both with the estimate first and nothing sent without --yes; `--pull` adds those questions to the set, with
no call, for the user to mark.

`posting-sections` (issue 708, §2.6, The form questions) asks Jev, one call a posting, which section each block of a
stored posting's text is, and keeps the sections on the posting; `--regression` sends Fable's regression set and keeps
nothing; both print the estimate first and send nothing without --yes.

`questions` (issue 709, §2.6, The form questions) asks Jev who answers each written question of the stored forms
and what it asks, and with --gate whether the user's material can answer it, on report, keeping nothing; `--regression
question` or `level` sends a regression set; each prints the estimate first and sends nothing without --yes.
`company-notes` (issue 710, §2.6, The form questions: company research) makes the notes of each company whose research
read its site, one company_notes call a company and a Jev read of each note that passes Python's checks, and keeps them
on the company's research; the estimate first, and nothing sent without --yes.

`recategorize` (issue 193, §2.4) reads every stored posting's role kind and triage group again from its title, with
no model call; `--dry-run` writes nothing.

`fold-copies` (issue 194, §2.3) folds the stored postings that are copies of an earlier one, one job at several
locations, into one row, with no model call; `--dry-run` writes nothing.

`browser-sends` (issue 1011, §2.7, §5) lists every application recorded as sent by the extension's confirmation report,
and every unsent application filled in the user's browser whose posting is archived, so the user can check each one; `--undo ID`
names the sends to put back to filled and unsent, and nothing is written without `--apply`. No model call.

`rename-companies` (issue 1002, §2.3) lists every company whose name is a URL or a host, with the name it would take
(the user's `--name ID=NAME`, the site's own company, or the name the site's page gives), and renames them only with --yes;
no model call.

`calibrate-voice` (issue 338, §4) scores every text in config/voice-labels.yaml by the voice check and prints, per
whole threshold 0 to 20, what it would flag and pass against the user's answers, the threshold that agrees with the user
most, and each rule's hits; and, from issue 351, the second reader's answers recorded with each labelled draft against
the user's marks, read from --db read-only and never migrated; and, from issue 707, every sentence where one of voice.py's
patterns and Jev's recorded reading of the user's voice rules (the jev_rules prompt) disagree. It writes nothing and calls no
model.

`stories` (issue 342, §2.7, The story bank) prints the story bank's report against the claims ledger: each never-say
phrase a story's text says and each number in a text that no fact of its projects holds. It opens no database,
writes nothing and calls no model.

`topics` (issue 706, §2.6, The form questions: the user's topics file) loads config/topics.yaml through topics.load, against
the claims ledger and the user's two documents in config/writing/, and prints every refusal, or, when the file loads, each
interest and topic, on or what it waits on, and the counts. It opens no database, writes nothing and calls no model.

`browser-sends`, `calibrate`, `retriage`, `regate`, `jev-queue`, `jev-test`, `jev-regression`, `posting-read`, `jev-replay`, `jev-text`, `jev-fields`, `jev-options`, `posting-sections`, `questions`, `company-notes`, `recategorize`, `fold-copies`, `compare`, `recheck` and the backlog commands never migrate: they refuse a database
at any version but the code's (db.require_current), so dev code pointed at the
live database can't upgrade it under the running worker. `compare` and `recheck` never
write the database they read at all: their calls go to a scratch
database under out/, the one each creates, with the day's ceiling skipped.
"""

import argparse
import contextlib
import importlib
import json
import math
import os
import plistlib
import re
import shlex
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Callable, TextIO

import yaml
from pydantic import BaseModel, ConfigDict

from jobagent import ats, calibrate, db, jobs, llm, roles, stories, topics, worker
from jobagent.ats import names as ats_names
from jobagent.agents import triage
from jobagent.verify import voice


COMPARE_STAMP = "%Y%m%dT%H%M%SZ"                    # out/compare-<stamp>.db and .json, UTC to the second (§2.4);
                                                     # out/recheck-<stamp>.db and .json too

REPLIES: dict[str, str] = {                          # prompt -> its reply model, "module:Class" (§3)
    "triage": "jobagent.agents.triage:TriageReply",
    "evidence_check": "jobagent.agents.triage:CheckReply",
    "tailor_resume": "jobagent.agents.tailor:TailorReply",
    "tailor_facts": "jobagent.agents.tailor_facts:FactsReply",      # the facts mode
    "tailor_plan": "jobagent.agents.tailor:PlanReply",              # the bank mode's plan
    "outsider_read": "jobagent.agents.tailor:OutsiderReply",
    "entailment_judge": "jobagent.agents.tailor:JudgeReply",
    "recruiter_review": "jobagent.agents.review:ReviewReply",
    "posting_requirements": "jobagent.agents.review:PostingRequirementsReply",
    "rewrite_judge": "jobagent.agents.tailor:RewriteJudgeReply",
    "page_read": "jobagent.agents.tailor:PageReadReply",
    "page_read_judge": "jobagent.agents.tailor:PageJudgeReply",
    "review_requirements": "jobagent.agents.review:StatusReply",     # the v2 review's eight (build 7.3)
    "review_soft": "jobagent.agents.review:SoftReply",               # the typed review's own (build 7.6)
    "apply_field": "jobagent.agents.apply:FieldPicks",               # step 9 part one: the key that answers a field
    "voice_edit": "jobagent.agents.tailor:VoiceEditReply",         # the edit pass on a flagged answer or letter (issue 351)
    "tailor_answer": "jobagent.agents.tailor:AnswerReply",           # the form questions: every written answer and the cover letter
    "name_reader": "jobagent.agents.tailor:NameReply",               # layer 1's names: each token a name or a word (#72)
    "review_traits": "jobagent.agents.review:YesNoReply",
    "review_consistency": "jobagent.agents.review:PairsReply",
    "item_outcome": "jobagent.agents.review:QuotedReply",
    "item_clear": "jobagent.agents.review:YesNoReply",
    "item_ownership": "jobagent.agents.review:QuotedReply",
    "item_doubt": "jobagent.agents.review:YesNoReply",
    "review_fixes": "jobagent.agents.review:FixesReply",
    "requirement_lines": "jobagent.agents.extract:LinesReply",
    "requirement_lines_check": "jobagent.agents.extract:CheckReply",
    "requirement_items": "jobagent.agents.extract:ItemsReply",
    "requirement_core_check": "jobagent.agents.extract:CoreReply",
    "requirement_split": "jobagent.agents.extract:SplitReply",
    "company_notes": "jobagent.research:NotesReply",                # company research's notes (issue 710)
    "letter_mindset": "jobagent.mindset:MindsetReply",             # the mindset writer's reads (issue 846)
    "letter_judgment": "jobagent.mindset:JudgmentReply",
    "letter_mindset_judgment": "jobagent.mindset:OneCallReply",
    "form_read": "jobagent.questions:FormReadReply",               # the form read before wording m (issue 971)
    "read_text": "jobagent.writer:ReadReply",                      # the whole-text writer's cold reader (issue 1164)
    "write_text": "jobagent.writer:WriteReply",                     # its pass 1; a letter: LetterWriteReply (issue 1165)
    "mend_text": "jobagent.writer:MendReply",                       # its mend pass (issue 1166)
    "select_text": "jobagent.writer:SelectReply",                   # the three-way test's choice (issue 1329)
    "write_text_split": "jobagent.writer:SplitReply",               # its split writer; a letter: SplitLetterReply
    "write_text_onecall": "jobagent.writer:OnecallReply",           # its one-call writer; a letter: OnecallLetterReply
    "revise_letter": "jobagent.writer:ReviseReply",                 # its revise after the reader (issue 1329)
    "read_letter": "jobagent.writer:ReadLetterReply",               # the letter's reader, outside (issue 1329)
    "read_facts": "jobagent.writer:ReadFactsReply",                 # round 5e's fact check, outside (issue 1342)
    "read_style": "jobagent.writer:ReadStyleReply",                 # round 5e's reading note, outside (issue 1342)
}


class AnyReply(BaseModel):
    """Any JSON object: what a prompt with no reply model in REPLIES is checked against (§3)."""
    model_config = ConfigDict(extra="allow")


def reply_model(prompt: str) -> type[BaseModel]:
    """The reply model REPLIES names for a prompt, imported on use, or AnyReply (§3)."""
    if prompt not in REPLIES:
        return AnyReply
    module, _, name = REPLIES[prompt].partition(":")
    return getattr(importlib.import_module(module), name)


def review_agent():
    """agents/review.py, imported on use like every reply model (§3)."""
    return importlib.import_module("jobagent.agents.review")


def tailor_agent():
    """agents/tailor.py, imported on use like every reply model (§3)."""
    return importlib.import_module("jobagent.agents.tailor")


def eval_page_read(cases: str | Path, *, model: str | None, conn: sqlite3.Connection, out: TextIO) -> int:
    """The page read on its calibration set, as a page gets it, for each case: the reader, on `model` when one is
    given, the judge on its takeaways, where no misread may appear, then the judge on them with the planted
    misreads added, each of which must be caught. The judge stays on its own model, so only the reader changes
    between runs. A miss is a reading and never changes the exit code; a failed case does (§2.6, §3)."""
    tailor, verify = tailor_agent(), importlib.import_module("jobagent.verify.page_read")
    corpus = tailor.Corpus()
    failed = clean_missed = caught = planted = pages = 0

    def judged(rows: list[dict], targets: dict) -> dict:
        return llm.call("page_read_judge", conn=conn, job_id=None, reply=tailor.PageJudgeReply, facts=tailor.judge_facts(corpus, targets),
                        takeaways=verify.takeaways_field(rows)).fields

    for number, line in enumerate(Path(cases).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        case = json.loads(line)
        name, targets = case["expect"]["name"], case["targets"]
        try:
            reader = llm.call("page_read", conn=conn, job_id=None, reply=tailor.PageReadReply, model=model, page=case["page"])
            print(f"case {number} ({name}): reader {reader.model} {reader.prompt_hash}", file=out)
            print(json.dumps(reader.fields, ensure_ascii=False, indent=2), file=out)
            rows = verify.takeaway_rows(reader.fields, targets)
            found = verify.classify(rows, reader.fields, judged(rows, targets), targets)
            pages += 1
            clean_missed += bool(found["misreads"])
            for misread in found["misreads"]:
                print(f"case {number} ({name}): MISSES, a misread on a clean page: {misread['where']}: {misread['text']} ({misread['because']})", file=out)
            print(f"case {number} ({name}): {len(found['takeaways'])} takeaways, {len(found['misreads'])} misreads, {len(found['notes'])} terms, {len(found['questions'])} questions", file=out)
            with_plants = verify.takeaway_rows(reader.fields, targets, case["planted"])
            found = {m["takeaway"] for m in judged(with_plants, targets)["misreads"]}
            for row in with_plants[len(rows):]:
                planted += 1
                caught += row["id"] in found
                print(f"case {number} ({name}): planted \"{row['text']}\": {'holds' if row['id'] in found else 'MISSES'}", file=out)
        except jobs.NeedsInput as stop:
            print(f"case {number}: stopped, {stop.reason} {json.dumps(stop.detail)}", file=out)
            return 1
        except jobs.Defer as stop:
            print(f"case {number}: stopped, {stop.reason} until {stop.run_after}", file=out)
            return 1
        except Exception as e:                       # printed and counted; the rest still run
            print(f"case {number}: error, {type(e).__name__}: {e}", file=out)
            failed += 1
    print(f"clean pages with no misread: {pages - clean_missed} of {pages}", file=out)
    print(f"planted misreads caught: {caught} of {planted}", file=out)
    if failed:
        print(f"{failed} case{'s' if failed > 1 else ''} failed", file=out)
        return 1
    return 0


def eval_cmd(prompt: str, cases: str | Path, *, model: str | None = None, record: str | Path | None = None,
             conn: sqlite3.Connection | None = None, out: TextIO | None = None) -> int:
    """Run `prompt` on every case and print each reply or its error. A failed
    case doesn't stop the run, but the run ends with 1 after a line counting the
    failures; a ceiling or a park prints its reason and ends it with 1 at once.
    A case's expect never reaches the prompt; for triage and the entailment
    judge, each way the reply differs from it is printed, and counted at the end,
    never failing the run; for the recruiter review, each case's score, then the
    calibration's gaps and conditions at the end, counted the same way (§2.6, §3)."""
    out = out or sys.stdout
    own = conn is None
    if own:
        conn = db.connect()
        db.migrate(conn)
    previous, llm.RECORD_DIR = llm.RECORD_DIR, Path(record) if record else None
    try:
        if prompt == "page_read":
            return eval_page_read(cases, model=model, conn=conn, out=out)
        reply_type = reply_model(prompt)
        if prompt == "recruiter_review":                 # the checks in code score each case: their lists before any call (§2.6)
            try:
                review_agent().review_checks.ready(tailor_agent().CONFIG / "latex")
            except (OSError, ValueError) as e:
                print(f"the checks in code can't run: {e}", file=out)
                return 1
        lines = Path(cases).read_text(encoding="utf-8").splitlines()
        failed = missed = 0
        read_failures = read_cases = 0               # outsider_read's bank cases: how many today's rule would fail (§2.6)
        judged = {"faithful": [0, 0], "overclaim": [0, 0]}   # rewrite_judge: of each kind, how many held, of how many (§2.6)
        reviewed, scored = [], {}                    # recruiter_review's expects, and each named case's score
        for number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            case = json.loads(line)
            expect = case.pop("expect", None)
            if expect is not None and prompt == "recruiter_review":
                reviewed.append(expect)
            items = case.pop("requirement_items", None)   # the posting's list, as a job reads it from the posting (§2.6, §3)
            title = case.pop("title", None) if prompt == "recruiter_review" else None   # the posting's title, for the checks in code
            if prompt == "recruiter_review":
                case["requirements"] = review_agent().review_inputs.requirements_field(items or [])
            try:
                reply = llm.call(prompt, conn=conn, job_id=None, reply=reply_type, model=model, **case)
            except jobs.NeedsInput as stop:
                print(f"case {number}: stopped, {stop.reason} {json.dumps(stop.detail)}", file=out)
                return 1
            except jobs.Defer as stop:
                print(f"case {number}: stopped, {stop.reason} until {stop.run_after}", file=out)
                return 1
            except Exception as e:                   # printed and counted; the rest still run
                print(f"case {number}: error, {type(e).__name__}: {e}", file=out)
                failed += 1
                continue
            print(f"case {number}: {reply.model} {reply.prompt_hash}", file=out)
            print(json.dumps(reply.fields, ensure_ascii=False, indent=2), file=out)
            if expect is not None and prompt == "triage":
                misses = triage.expectation_misses(reply.fields, expect, title=case["title"], jd=case["jd"],
                                                   block=case["candidate_block"])
                for miss in misses:
                    print(f"case {number}: {miss}", file=out)
                missed += bool(misses)
            if expect is not None and prompt == "recruiter_review":
                try:
                    score_ = review_agent().review_score
                    whole = score_.join_bullets(score_.join_requirements(reply.fields, items or []),
                                                review_agent().review_inputs.parse_page_bullets(case["page_bullets"]))
                except ValueError as e:              # the model's reading: printed, and that case has no score; it names the keys (§2.6)
                    print(f"case {number}: {e}", file=out)
                    missed += 1
                    continue
                latex = tailor_agent().CONFIG / "latex"     # a case keeps no IDs: its bullets are found in today's bank, by text
                page, _ = review_agent().review_inputs.resolve_bullets(review_agent().review_inputs.parse_page_bullets(case["page_bullets"]),
                                                                       latex / "bullets.tex")
                fixed, _ = review_agent().checked(whole, case, page, items or [], latex, title)   # the checks in code correct v1 (§2.6)
                scored[expect["name"]] = review_agent().review_score.score(fixed)
                print(review_agent().case_line(number, expect, scored[expect["name"]]), file=out)
            if expect is not None and prompt == "rewrite_judge":
                verdict = next((v for v in reply.fields["rewrites"] if v["id"] == expect["id"]), None)
                flagged = verdict is None or bool(verdict["unsupported"])
                holds = flagged == (expect["kind"] == "overclaim")
                judged[expect["kind"]][0] += holds
                judged[expect["kind"]][1] += 1
                print(f"case {number} ({expect['kind']}, {expect['what']}, {expect['id']}): {'holds' if holds else 'MISSES'}", file=out)
            if expect is not None and prompt == "outsider_read":
                found = tailor_agent().outsider_failures(expect["id"], reply.fields)
                read_cases += 1
                read_failures += bool(found)
                print(f"case {number} ({expect['id']}): {'; '.join(found) if found else 'passes'}", file=out)
            if expect is not None and prompt == "entailment_judge":
                found = len(reply.fields["unsupported"])
                kinds = {u["kind"] for u in reply.fields["unsupported"]}
                if (found < expect.get("unsupported_at_least", 0) or found > expect.get("unsupported", found)
                        or ("kind" in expect and expect["kind"] not in kinds)):
                    print(f"case {number}: {found} unsupported, expected {expect}", file=out)
                    missed += 1
        below = 0                                    # rewrite_judge's pass bar: every faithful case kept, every overclaim caught
        if sum(n for _, n in judged.values()):
            print(f"faithful rewrites passed: {judged['faithful'][0]} of {judged['faithful'][1]}", file=out)
            print(f"planted overclaims caught: {judged['overclaim'][0]} of {judged['overclaim'][1]}", file=out)
            below = sum(n - kept for kept, n in judged.values())
            if below:
                print(f"below the pass bar: every faithful rewrite kept and every planted overclaim caught; {below} short", file=out)
        if read_cases:
            print(f"bank bullets today's outsider rule would fail: {read_failures} of {read_cases}", file=out)
        if reviewed:
            lines, conditions = review_agent().calibration_lines(reviewed, scored)
            for text in lines:
                print(text, file=out)
            missed += conditions
        if missed:
            print("1 case differs from its expect" if missed == 1 else f"{missed} cases differ from their expect",
                  file=out)
        if failed:
            print(f"{failed} case{'s' if failed > 1 else ''} failed", file=out)
            return 1
        return 1 if below else 0
    finally:
        llm.RECORD_DIR = previous
        if own:
            conn.close()


# ---------------------------------------------------------------- the offline demo (issue 1319)
#
# `run --recorded`: the pipeline's front half on the example candidate, with no network and no key. The example
# boards (examples/boards/<ats>/<slug>.json) answer the board readers through an httpx.MockTransport, every other
# address a 404 as a wrong slug gets; the model replies come from examples/replies through llm.REPLAY_DIR, each found by
# the hash of the whole filled prompt, as every test's are (§3); the policy, the candidate block and the ledger are
# examples/candidate's. A poll is enqueued and the table drained in this process, the poll, triage and the evidence
# check alone, then each posting printed with its verdict, fit, state and reason. Nothing reads config/ or data/.

EXAMPLES = db.ROOT / "examples"
DEMO_DB = db.ROOT / "var" / "jobigent.db"            # the demo's own database, never the pipeline's
DEMO_KINDS = ("poll_all", "triage_posting", "check_evidence")


def board_transport(folder: Path):
    """An httpx transport answering each board address `folder` holds a file for, `<ats>/<slug>.json`, with that
    file, and every other address with a 404, which is what a wrong slug gets from a real board."""
    import httpx
    bodies = {ats.ADAPTERS[d.name].BOARD.format(slug=f.stem): f.read_bytes()
              for d in sorted(Path(folder).iterdir()) if d.is_dir() and d.name in ats.ADAPTERS
              for f in sorted(d.glob("*.json"))}

    def answer(request):
        body = bodies.get(str(request.url))
        if body is None:
            return httpx.Response(404, json={"status": 404})
        return httpx.Response(200, content=body, headers={"content-type": "application/json"})
    return httpx.MockTransport(answer)


@contextlib.contextmanager
def recorded(examples: Path = EXAMPLES):
    """While inside: boards from examples/boards, replies from examples/replies, the example candidate's policy,
    candidate block, ledger and seed list, and neither key in the environment; everything put back after."""
    from jobagent.agents import poll
    candidate = Path(examples) / "candidate"
    real_client = ats.client
    patches = [(llm, "PROFILE_PATH", candidate / "profile.yaml"), (llm, "REPLAY_DIR", Path(examples) / "replies"),
               (llm, "RECORD_DIR", None), (llm, "KEEP_DIR", None),
               (triage, "CANDIDATE_PATH", candidate / "candidate.md"), (triage, "CLAIMS_PATH", candidate / "claims.yaml"),
               (triage, "FROZEN_BLOCK", None), (poll, "SEED_PATH", candidate / "companies.txt"),
               (ats, "client", lambda transport=None: real_client(transport=board_transport(Path(examples) / "boards")))]
    kept = [(module, name, getattr(module, name)) for module, name, _ in patches]
    keys = {name: os.environ.pop(name) for name in (llm.KEY_ENV, llm.GATEWAY_KEY_ENV) if name in os.environ}
    try:
        for module, name, value in patches:
            setattr(module, name, value)
        yield
    finally:
        for module, name, value in kept:
            setattr(module, name, value)
        os.environ.update(keys)


def resolve_seeded(conn: sqlite3.Connection, seed: Path) -> None:
    """The seed list's companies stored, each board read from its careers address with no request (ats.recognize),
    so the first poll reads all four, the misspelt slug's 404 included, instead of leaving them to discovery (§2.2)."""
    db.seed_companies(conn, seed)
    with db.transaction(conn):
        for row in conn.execute("SELECT id, careers_url FROM company WHERE ats_slug IS NULL AND careers_url IS NOT NULL"
                                ).fetchall():
            found = ats.recognize(row["careers_url"])
            if found and found[0] in ats.ADAPTERS and found[2] is None:
                db.update(conn, "company", row["id"], {"ats": found[0], "ats_slug": found[1], "status": "active"})


def drain(conn: sqlite3.Connection, before: Callable[[dict], None] | None = None) -> int:
    """Run the queued poll, triages and checks in this process, in the claim's order, until none is left; any other
    kind a job enqueues stays queued. `before`, given each claimed job before it runs (rekey_recordings).
    How many ran."""
    ran = 0
    kinds = ", ".join("?" * len(DEMO_KINDS))
    while True:
        row = conn.execute(f"SELECT id FROM job WHERE state = 'queued' AND kind IN ({kinds}) ORDER BY {jobs.CLAIM_ORDER}"
                           " LIMIT 1", DEMO_KINDS).fetchone()
        if row is None:
            return ran
        job = jobs.claim_job(conn, row["id"])
        if before is not None:
            before(job)
        jobs.run_job(conn, job)
        ran += 1


def posting_lines(conn: sqlite3.Connection) -> list[str]:
    """Every posting, best fit first: id, verdict, fit, state, company and title, then the one line why and its
    flags, as the first release printed them."""
    rows = conn.execute("SELECT p.*, c.name AS company FROM posting p LEFT JOIN company c ON c.id = p.company_id"
                        " ORDER BY p.triage_score IS NULL, p.triage_score DESC, p.id").fetchall()
    lines = []
    for r in rows:
        p = db.get(conn, "posting", r["id"])
        fit = "  -" if p["triage_score"] is None else f"{p['triage_score']:3d}"
        lines.append(f"{p['id']:>3}  {p['triage_verdict'] or '-':8}  {fit}  {p['state']:10}  "
                     f"{r['company'] or '-'}: {p['title']}")
        lines.append(f"     {triage.verdict_line(p) or 'not triaged yet'}")
        if p["triage_flags"]:
            lines.append(f"     flags: {', '.join(map(str, p['triage_flags']))}")
    return lines or ["no postings stored"]


def rekey_recordings(examples: Path = EXAMPLES, *, check: bool = False) -> tuple[list, list]:
    """`cli rekey-recordings` (issue 1319): the demo run on a scratch database, and each recording it misses renamed
    to the name now wanted from the one of that prompt whose `for` line names the posting being judged; under `check`
    nothing renamed. (renamed, missing): each (old name, new name, posting address), and each (prompt, posting address)
    no recording is for."""
    current = {"url": None}
    renamed, missing = [], []
    real = llm.recording_path

    def wanted(root, prompt_name, model, filled, *rest):
        path = real(root, prompt_name, model, filled, *rest)
        if path.is_file():
            return path
        for other in sorted(path.parent.glob("*.json")):
            if json.loads(other.read_text(encoding="utf-8")).get("for") == current["url"]:
                renamed.append((other.name, path.name, current["url"]))
                if check:
                    return other                     # read under its old name, so the run goes on
                other.rename(path)
                return path
        missing.append((prompt_name, current["url"]))
        return path

    def before(job: dict):
        posting_id = job["payload"].get("posting_id") if isinstance(job["payload"], dict) else None
        current["url"] = db.get(conn, "posting", posting_id)["url"] if posting_id else None

    llm.recording_path = wanted
    try:
        with tempfile.TemporaryDirectory() as scratch, recorded(examples):
            conn = db.connect(Path(scratch) / "rekey.db")
            try:
                db.migrate(conn)
                resolve_seeded(conn, Path(examples) / "candidate" / "companies.txt")
                jobs.enqueue_poll(conn)
                drain(conn, before)
            finally:
                conn.close()
    finally:
        llm.recording_path = real
    return renamed, missing


def rekey_cmd(check: bool = False, *, examples: Path = EXAMPLES, out: TextIO | None = None) -> int:
    """Print each rename (or, with --check, each that would be made) and each call no recording answers; 1 when one
    is missing, or under --check when any would be renamed."""
    out = out or sys.stdout
    renamed, missing = rekey_recordings(examples, check=check)
    for old, new, url in renamed:
        print(f"{'would rename' if check else 'renamed'} {old} to {new}  ({url})", file=out)
    for prompt_name, url in missing:
        print(f"no {prompt_name} recording is for {url}", file=out)
    if not renamed and not missing:
        print("every recording is named for the prompt it answers", file=out)
    return 1 if missing or (check and renamed) else 0


def run_recorded(path: str | Path | None = None, *, examples: Path = EXAMPLES, out: TextIO | None = None) -> int:
    """`cli run --recorded` (issue 1319): the example candidate's boards polled and every posting taken through
    triage on recorded replies, in a database of its own, then what happened printed: this run's jobs and model calls,
    not an earlier run's in the same database (issue 2227), and every posting. 1 when one of its jobs did not end done."""
    out = out or sys.stdout
    path = Path(DEMO_DB if path is None else path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with recorded(examples):
        conn = db.connect(path)
        try:
            db.migrate(conn)
            resolve_seeded(conn, Path(examples) / "candidate" / "companies.txt")
            last_job, last_call = (conn.execute(f"SELECT COALESCE(MAX(id), 0) FROM {t}").fetchone()[0] for t in ("job", "llm_call"))
            job_id, _ = jobs.enqueue_poll(conn)
            mine = {job_id}                          # and each job it runs, one an earlier run left queued included
            ran = drain(conn, before=lambda job: mine.add(job["id"]))
            polled = db.get(conn, "job", job_id)["result"] or {}
            lines = [f"ran {ran} jobs",
                     f"poll: {polled.get('polled', 0)} boards, {polled.get('new', 0)} new postings stored, "
                     f"{len(polled.get('errors', []))} entries that would not parse, "
                     f"{len(polled.get('empty', []))} empty or failed"]
            lines += [f"  {e.get('name') or '-'} ({e.get('ats')}/{e.get('slug')}): {e.get('error') or 'no postings'},"
                      f" day {e.get('empty_streak')}" for e in polled.get("empty", [])]
            own = [j for j in conn.execute("SELECT id, kind, state, error FROM job ORDER BY id")
                   if j["id"] > last_job or j["id"] in mine]
            ends = sorted(Counter(j["state"] for j in own).items())
            calls = conn.execute("SELECT count(*), COALESCE(SUM(tokens_in), 0), COALESCE(SUM(tokens_out), 0)"
                                 " FROM llm_call WHERE id > ?", (last_call,)).fetchone()
            lines.append("jobs: " + ", ".join(f"{n} {state}" for state, n in ends))
            lines.append(f"model calls logged: {calls[0]} ({calls[1]} tokens in, {calls[2]} out)")
            unfinished = [j for j in own if j["state"] != "done"]
            lines += [f"  job {j['id']} ({j['kind']}) is {j['state']}: "
                      f"{((j['error'] or '').strip().splitlines() or [''])[-1]}" for j in unfinished]
            print("\n".join(lines) + "\n\n" + "\n".join(posting_lines(conn)), file=out)
        finally:
            conn.close()
    return 1 if unfinished else 0


def poll_cmd(*, path: str | Path | None = None, out: TextIO | None = None) -> int:
    """Enqueue a poll_all at priority 0, or name the one already queued or
    running and enqueue nothing (§2.1, jobs.enqueue_poll). While policy.poller_paused
    is true it says so and enqueues nothing (§2.3)."""
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    if llm.poller_paused():
        print(llm.POLLER_PAUSED, file=out)
        return 0
    conn = db.connect(path)
    try:
        db.migrate(conn)
        job_id, new = jobs.enqueue_poll(conn, priority=jobs.BACKGROUND)
        state = None if new else db.get(conn, "job", job_id)["state"]
    finally:
        conn.close()
    print(f"enqueued poll_all {job_id}" if new else f"poll_all {job_id} already {state}; nothing enqueued", file=out)
    return 0


def check_open_cmd(*, path: str | Path | None = None, out: TextIO | None = None) -> int:
    """Enqueue a check_open at priority 0, or name the one already queued or running and enqueue nothing (§2.3, Is it
    still open; issue 1278). It runs while policy.poller_paused is true: it finds no new posting and spends nothing."""
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    conn = db.connect(path)
    try:
        db.migrate(conn)
        job_id, new = jobs.enqueue_check_open(conn, priority=jobs.BACKGROUND)
        state = None if new else db.get(conn, "job", job_id)["state"]
    finally:
        conn.close()
    print(f"enqueued check_open {job_id}" if new else f"check_open {job_id} already {state}; nothing enqueued", file=out)
    return 0


DEADLINES_CAP = 0.50                                 # dollars: deadlines --read refuses an estimate above it unless --cap says otherwise


def deadlines_cmd(action: str, *, yes: bool = False, cap: float = DEADLINES_CAP, limit: int | None = None,
                  path: str | Path | None = None, out: TextIO | None = None) -> int:
    """cli deadlines (§2.3, The deadline; issue 1377; docs/deadline/dec17/TEST.md). `report`, free: every stored read
    with its lines, in TEST.md's lists, for the user's marks; it archives nothing. `dry`, free: Python's cut over every posting
    not yet read, no call, the lines and the request bytes counted and the misses listed. `read`: one Jev call for each
    posting not yet read that has a line, under policy.jev_deadline report or decide; the count and the estimate first,
    nothing sent without --yes or above --cap; under decide a passed deadline archives as the read stores it. A failed
    call stops the run there and stores nothing for that posting. Never migrates."""
    from jobagent import deadline
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    if (conn := _current(path, out)) is None:
        return 1
    try:
        if action == "report":
            _deadline_report(deadline.report(conn), out)
            return 0
        rows = deadline.due(conn, limit=limit)
        cuts = [(r, deadline.cut(r["jd_text"])) for r in rows]
        asked = [(r, c) for r, c in cuts if c["lines"]]
        model = llm.JEV_MODEL
        sizes = [len(json.dumps(llm.decision_request(deadline.PROMPT, model, deadline.state(r["title"], c["lines"]),
                                                     {x["key"]: {"line": x["key"]} for x in c["lines"]})[1],
                                ensure_ascii=False, sort_keys=True).encode()) for r, c in asked]
        counts = sorted(len(c["lines"]) for _, c in asked)
        print(f"deadlines: {len(rows)} posting{'' if len(rows) == 1 else 's'} not yet read, {len(rows) - len(asked)} with no"
              f" date in the description (no call), {len(asked)} with lines to ask; lines a posting: median"
              f" {counts[len(counts) // 2] if counts else 0}, most {counts[-1] if counts else 0}, at the cap of"
              f" {deadline.MAX_LINES}: {sum(c['left_out'] > 0 for _, c in asked)}; {sum(sizes)} bytes in all", file=out)
        if action == "dry":
            misses = [r for r, c in cuts if not c["lines"] and DEADLINE_WORDS.search(r["jd_text"] or "")]
            print(f"  misses, a deadline word and no line cut: {len(misses)}", file=out)
            for r in misses:
                print(f"    #{r['id']} {r['title']}", file=out)
            return 0
        pol = llm.policy()
        try:
            if deadline.mode(pol) == "off":
                print("policy.jev_deadline is off: set it to report (or decide) to read; nothing sent", file=out)
                return 1
            rate = llm.price(pol, model)["input"]
        except (KeyError, ValueError) as e:
            print(e.args[0], file=out)
            return 1
        expected, worst = sum(sizes) / 4 * rate / 1_000_000, sum(sizes) * rate / 1_000_000
        print(f"  estimate: about ${expected:.4f}, at most ${worst:.4f} (a token per byte); output is free", file=out)
        if expected > cap:
            print(f"the estimate, ${expected:.4f}, is above --cap ${cap:.2f}: nothing sent", file=out)
            return 1
        if not yes:
            print("nothing sent: run again with --yes to spend it", file=out)
            return 0
        if llm.REPLAY_DIR is None:
            try:
                llm.check_gateway_key()
            except ValueError as e:
                print(e, file=out)
                return 1
        if _no_room(conn, worst, out):
            return 1
        found = archived = 0
        for r, _ in cuts:
            try:
                read = deadline.read_posting(conn, r["id"], pol=pol)
            except Exception as e:                   # a failed call decides nothing: the run stops here
                print(f"stopped at #{r['id']} {r['title']}: {type(e).__name__}: {e}", file=out)
                return 1
            found += read.get("deadline") is not None
            archived += "archived" in read
        print(f"read {len(cuts)}: {found} with a deadline, {archived} archived", file=out)
        return 0
    finally:
        conn.close()


DEADLINE_WORDS = re.compile(r"deadline|apply by|applications close|closing date|closes on", re.I)   # TEST.md step 0


def _deadline_report(found: dict, out: TextIO) -> None:
    """TEST.md's lists, one line each, for the user's marks."""
    print(f"deadline reads: {found['read']}, {found['no_lines']} with no date in the description", file=out)
    print(f"1. would get a deadline: {len(found['deadlines'])}", file=out)
    for d in found["deadlines"]:
        state = ("archived " + d["archived"]) if d["archived"] else "would be archived today" if d["would_archive"] else d["kept"]
        print(f"  #{d['posting_id']} {d['company']} | {d['title']} | {d['deadline']} | apply_by {d['apply_by']} | {state}"
              f"\n      {d['words']}", file=out)
    print(f"2. unsure, or counted with no date: {len(found['unsure'])}", file=out)
    for x in found["unsure"]:
        print(f"  #{x['posting_id']} {x['key']} {x['date']!r} | apply_by {x['apply_by']} | {x['why']}\n      {x['words']}", file=out)
    rest = sorted(found["not_deadlines"], key=lambda x: x["choice"] != "not_final")
    print(f"3. read as not a deadline: {len(rest)}", file=out)
    for x in rest:
        print(f"  #{x['posting_id']} {x['key']} {x['date']!r} | {x['choice']} | apply_by {x['apply_by']}\n      {x['words']}", file=out)


def discover_cmd(*, path: str | Path | None = None, out: TextIO | None = None) -> int:
    """The weekly re-run (§2.2): discover_company {name, url?} at priority 0
    for every company db.unresolved names, in one transaction. While
    policy.poller_paused is true it says so and enqueues nothing, as poll_cmd
    does: one knob pauses both (§2.3, §8)."""
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    if llm.poller_paused():
        print(llm.POLLER_PAUSED, file=out)
        return 0
    conn = db.connect(path)
    try:
        db.migrate(conn)
        with db.transaction(conn):
            companies = db.unresolved(conn)
            for c in companies:
                jobs.enqueue(conn, "discover_company",
                             {"name": c["name"], **({"url": c["careers_url"]} if c["careers_url"] else {})},
                             priority=jobs.BACKGROUND)
    finally:
        conn.close()
    print(f"enqueued discover_company for {len(companies)} compan{'y' if len(companies) == 1 else 'ies'}"
          + (": " + ", ".join(c["name"] for c in companies) if companies else ""), file=out)
    return 0


# ------------------------------------------------------------- calibration (§2.4)

def _current(path: str | Path, out: TextIO, *, patient: bool = False) -> sqlite3.Connection | None:
    """A connection to an existing database at the code's version, or None
    after printing why not; never a migration, never a new file (§2.4). `patient`, a connection whose BEGIN IMMEDIATE
    waits out the live workers' writes, as the worker's does (§1), for a command that writes while they run."""
    if not Path(path).is_file():
        print(f"no database at {path}", file=out)
        return None
    try:
        db.require_current_file(path)                # read only: a refused database is never touched
    except (RuntimeError, sqlite3.DatabaseError) as e:
        print(f"{path}: {e}", file=out)
        return None
    conn = db.connect(path, patient=patient)
    try:
        db.require_current(conn)                     # again, now open: a migration may have landed between
    except RuntimeError as e:
        conn.close()
        print(f"{path}: {e}", file=out)
        return None
    return conn


def calibrate_cmd(*, write: bool = False, path: str | Path | None = None,
                  labels: str | Path = calibrate.LABELS_PATH, from_file: str | Path | None = None,
                  out: TextIO | None = None) -> int:
    """Recompute the score of every posting the model triaged from its stored
    reply, with no model call, and print every disagreement with the labels;
    with write, store the recomputed score, scoring, flags and verdict, the
    state following where it is still the old verdict's. With from_file,
    the same per pairing of a compare file, and no database opened. Labels
    match postings by company and title (calibrate.match_labels), and the
    labels that match none, or several, are listed (§2.4)."""
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    labelled = calibrate.load_labels(labels)
    if from_file is not None:
        if write:
            print("--from reads a compare file; --write stores scores in a database, so the two never go together",
                  file=out)
            return 2
        return _calibrate_from(calibrate.load_compare(from_file), labelled, out)
    if (conn := _current(path, out)) is None:
        return 1
    try:
        threshold = triage.yoe_threshold()
        match = calibrate.match_labels(labelled, [dict(r) for r in conn.execute(
            "SELECT p.id, p.title, c.name AS company, p.triage_model IS NOT NULL AS replied"
            " FROM posting p JOIN company c ON c.id = p.company_id")])
        marked = match["matched"]
        if (warning := calibrate.match_warning(match)) is not None:
            print(warning, file=out)
        rows = [db.decode("posting", r) for r in conn.execute(   # the model's and gate 1's decisions (§2.4)
            "SELECT p.*, c.name AS company FROM posting p LEFT JOIN company c ON c.id = p.company_id"
            " WHERE p.triage_model IS NOT NULL OR p.triage_verdict IS NOT NULL ORDER BY p.id")]
        results = {}
        for p in rows:                               # an override is read only where gate 1 would decide
            overridden = calibrate.gate_1(p, False) is not None and db.overridden(conn, p["id"])
            if (r := calibrate.recompute(p, threshold, overridden)) is not None or p["triage_model"] is not None:
                results[p["id"]] = r                 # gate 1's old decision that today's wouldn't make: nothing to compare
        lines = calibrate.disagreements(marked, results)
        apart = calibrate.unmatched(match) + calibrate.not_comparable(marked, rows, results)
        for line in lines:
            print(line, file=out)
        if apart:
            print("not comparable:", file=out)
            for line in apart:
                print(f"  {line}", file=out)
        rescored = {pid: r for pid, r in results.items() if r is not None and "gate_1" not in r}
        compared = sum(results.get(x["posting_id"]) is not None for x in marked)
        print(calibrate.agreement(marked, results), file=out)
        print(f"{len(lines)} of {compared} comparable labels disagree; {len(apart)} not comparable;"
              f" {len(rescored)} of {sum(p['triage_model'] is not None for p in rows)} postings the model triaged"
              f" rescored", file=out)
        if write:
            written = calibrate.write_scores(conn, rescored, {p["id"]: (p["triage_at"], p["evidence_at"], p["state"])
                                                              for p in rows})
            hand = sum(db.hand_skip(p) for p in rows if p["id"] in rescored)
            print(f"wrote {len(written)} scores", file=out)
            if hand:
                print(f"{hand} hand skip{'' if hand == 1 else 's'} left as {'it is' if hand == 1 else 'they are'}",
                      file=out)
            if skipped := len(rescored) - len(written) - hand:
                print(f"{skipped} triaged or checked again since they were read: left as that wrote them", file=out)
    finally:
        conn.close()
    return 0


def _calibrate_from(run: dict, labelled: list[dict], out: TextIO) -> int:
    """calibrate --from: each pairing's disagreements with the labels, matched
    to the file's postings by company and title (§2.4)."""
    threshold = triage.yoe_threshold()
    match = calibrate.match_labels(labelled, [{"id": p["posting_id"], "company": p["company"], "title": p["title"]}
                                              for p in run["postings"]])   # one posting a label, as compare chose them
    marked, where = match["matched"], "the compare file"
    if run.get("brief"):                              # a compare --brief file: its replies are the brief wording's (#133)
        print(calibrate.brief_line(run["brief"]), file=out)
    if (warning := calibrate.match_warning(match, where)) is not None:
        print(warning, file=out)
    for (tm, cm), results in calibrate.pairing_results(run, threshold).items():
        print(f"{tm} triage, {cm} check:", file=out)
        lines = calibrate.disagreements(marked, results)
        for line in lines:
            print(f"  {line}", file=out)
        apart = calibrate.unmatched(match, where) + [f"{x['posting_id']} {x['title']}: its triage failed"
                                                     for x in marked if results.get(x["posting_id"]) is None]
        if apart:
            print("  not comparable:", file=out)
            for line in apart:
                print(f"    {line}", file=out)
        compared = sum(results.get(x["posting_id"]) is not None for x in marked)
        print(f"  {calibrate.agreement(marked, results)}", file=out)
        print(f"  {len(lines)} of {compared} comparable labels disagree; {len(apart)} not comparable", file=out)
    return 0


def _source(path: str | Path, out: TextIO) -> sqlite3.Connection | None:
    """compare's read-only connection to the database it reads, at the code's
    version, or None after printing why not; it never writes it (§2.4)."""
    if not Path(path).is_file():
        print(f"no database at {path}", file=out)
        return None
    try:
        db.require_current_file(path)                # read only: a refused database is never touched
        src = db.read_only(path)
    except (RuntimeError, sqlite3.DatabaseError) as e:
        print(f"{path}: {e}", file=out)
        return None
    try:
        db.require_current(src)
    except RuntimeError as e:
        src.close()
        print(f"{path}: {e}", file=out)
        return None
    return src


def _run_call(scratch: sqlite3.Connection, prompt: str, reply: type[BaseModel], model: str, fields: dict) -> dict:
    """One compare call into the scratch database: {fields, error, call}, the
    llm_call row's tokens and cost whether or not the reply validated (§2.4)."""
    before = scratch.execute("SELECT max(id) FROM llm_call").fetchone()[0] or 0
    try:
        got, error = llm.call(prompt, conn=scratch, job_id=None, reply=reply, model=model, daily_ceiling=False,
                              **fields).fields, None
    except Exception as e:                           # recorded, and the run goes on
        got, error = None, f"{type(e).__name__}: {e}"
    row = scratch.execute("SELECT tokens_in, cache_read_tokens, cache_write_tokens, tokens_out, cost FROM llm_call"
                          " WHERE id > ? ORDER BY id DESC LIMIT 1", (before,)).fetchone()
    return {"fields": got, "error": error, "call": dict(row) if row else None}


def said_yes(confirm: Callable[[str], str]) -> bool:
    """The answer to "send them?": only y is yes, and a closed stdin is no (§2.4)."""
    try:
        return confirm("send them? [y/N] ").strip().lower() == "y"
    except EOFError:
        return False


def compare_cmd(*, path: str | Path | None = None, triage_models: list[str] | None = None,
                check_models: list[str] | None = None, labels: str | Path = calibrate.LABELS_PATH,
                out_dir: str | Path = db.ROOT / "out", confirm: Callable[[str], str] = input,
                out: TextIO | None = None, policy_file: str | Path | None = None, brief: bool = False) -> int:
    """Triage every labelled posting, labels matched to postings by company and
    title (calibrate.match_labels), on each triage model and check each reply
    listing a requirement row on each check model, with today's prompts and
    block, and report per pairing (§2.4). The database read is opened
    read-only, read in one pass and closed before the first call, and never
    written. The estimate is printed and nothing is sent unless confirm
    answers y; the calls then go, with the day's ceiling skipped, to
    out/compare-<stamp>.db, the replies to out/compare-<stamp>.json, and a
    run whose files already exist stops before any call. A refusal returns
    1. `policy_file`, --policy, lays the run's own policy lines over the policy, checked and printed before
    anything is read, and records them in the json (§7). `brief` (--brief) sends both prompts' brief wording for this
    run alone (#133)."""
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    if policy_file is not None:
        return importlib.import_module("jobagent.bench").with_policy(policy_file, out, lambda: compare_cmd(
            path=path, triage_models=triage_models, check_models=check_models, labels=labels, out_dir=out_dir,
            confirm=confirm, out=out))
    pol = llm.policy()
    triage_models = triage_models or [llm.knob(pol, "models", "triage")]
    check_models = check_models or [llm.knob(pol, "models", "evidence_check")]
    try:
        for model in {*triage_models, *check_models}:
            llm.price(pol, model)                    # a model with no price is refused before anything is read
    except KeyError as e:
        print(e.args[0], file=out)
        return 1
    threshold = triage.yoe_threshold()               # a bad knob, too, before anything is read or sent
    labelled = calibrate.load_labels(labels)
    if (src := _source(path, out)) is None:
        return 1
    try:
        version = db.require_current(src)
        match = calibrate.match_labels(labelled, [dict(r) for r in src.execute(   # by company and title (§2.4)
            "SELECT p.id, p.title, c.name AS company, p.triage_model IS NOT NULL AS replied"
            " FROM posting p JOIN company c ON c.id = p.company_id")])
        marked = match["matched"]
        ids = [x["posting_id"] for x in marked] or [0]   # no label: an empty IN list is a syntax error
        rows = {r["id"]: dict(r) for r in src.execute(
            f"SELECT p.*, c.name AS company FROM posting p LEFT JOIN company c ON c.id = p.company_id"
            f" WHERE p.id IN ({', '.join('?' * len(ids))})", ids)}
        overrides = {pid for pid in rows if db.overridden(src, pid)}   # gate 1 as the pipeline applies it (§2.4)
        history = {prompt: [r[0] for r in src.execute(
            "SELECT tokens_out FROM llm_call WHERE prompt = ? AND job_id IS NOT NULL AND tokens_out IS NOT NULL"
            " ORDER BY id DESC LIMIT ?", (prompt, calibrate.HISTORY_ROWS))] for prompt in ("triage", "evidence_check")}
    finally:
        src.close()
    block = triage.candidate_block()
    postings = [{"posting_id": pid, "company": rows[pid]["company"], "title": rows[pid]["title"] or "",
                 "location": rows[pid]["location"] or "", "jd": rows[pid]["jd_text"] or "",
                 "source": rows[pid]["source"], "kept_at": rows[pid]["kept_at"], "skip_gate_1": pid in overrides}
                for pid in dict.fromkeys(ids) if pid in rows]   # a match has a company
    for p in postings:                               # gate 1 decides with no call, as in the pipeline
        if (decided := calibrate.gate_1(p, p["skip_gate_1"])) is not None:
            p["gate_1"] = {"verdict": decided["verdict"], "rationale": decided["gate_1"]}
    called = [p for p in postings if "gate_1" not in p]
    if (warning := calibrate.match_warning(match)) is not None:
        print(warning, file=out)
    for line in calibrate.unmatched(match):
        print(line, file=out)
    cases = [{"candidate_block": block, "company": p["company"], "title": p["title"], "location": p["location"],
              "jd": p["jd"]} for p in called]
    guess = calibrate.estimate(cases, triage_models, check_models, pol, history, brief)
    print(f"compare: {len(postings)} labelled postings, {len(postings) - len(called)} decided by gate 1 with no call;"
          f" triage on {', '.join(triage_models)}, check on {', '.join(check_models)}"
          + ("; the brief wording" if brief else ""), file=out)
    print(f"  {guess['calls']} calls: {guess['triage_calls']} triage, {guess['check_calls']} check", file=out)
    print(f"  input about {guess['input']:,.0f} tokens; output about {guess['expected_output']:,.0f},"
          f" at most {guess['worst_output']:,.0f}", file=out)
    print(f"  about ${guess['expected']:.2f}, at most ${guess['worst']:.2f}; at batch prices"
          f" ${guess['expected'] * llm.BATCH_PRICE_FACTOR:.2f} to ${guess['worst'] * llm.BATCH_PRICE_FACTOR:.2f};"
          f" no cache counted", file=out)
    if not said_yes(confirm):
        print("nothing sent", file=out)
        return 0
    stamp = time.strftime(COMPARE_STAMP, time.gmtime())
    out_dir = Path(out_dir)
    taken = [f for f in (out_dir / f"compare-{stamp}.db", out_dir / f"compare-{stamp}.json") if f.exists()]
    if taken:                                        # another run this second: never share or overwrite its files
        print(f"{taken[0]} already exists: nothing sent; run it again", file=out)
        return 1
    out_dir.mkdir(parents=True, exist_ok=True)
    scratch = db.connect(out_dir / f"compare-{stamp}.db")   # compare's own new file: the one it migrates
    with contextlib.ExitStack() as briefed, contextlib.closing(scratch):
        if brief:                                     # --brief: both prompts' brief wording, this run alone (#133)
            briefed.enter_context(llm.briefed(calibrate.BRIEF_PROMPTS))
        db.migrate(scratch)
        briefs = [p for p in calibrate.BRIEF_PROMPTS if llm.brief_wanted(p)]   # --brief or policy.brief (issue 1135)
        run = {"created_at": db.now(scratch), "source": str(path), "user_version": version, "block": block,
               "block_hash": triage.block_hash(block), "postings": postings,
               "prompt_hashes": {name: llm.variant_hash(llm.load(name)[0], None, brief=llm.brief_wanted(name))
                                 for name in ("triage", "evidence_check")},
               "triage": {}, "pairings": [], **({"policy_lines": llm.RUN_LINES} if llm.RUN_LINES is not None else {}),
               **({"brief": briefs} if briefs else {})}
        for tm in triage_models:
            run["triage"][tm] = [{"posting_id": p["posting_id"], **_run_call(scratch, "triage", triage.TriageReply,
                                                                              tm, case)}
                                 for p, case in zip(called, cases)]
        facts = triage.printed_facts(block)
        for tm in triage_models:
            for cm in check_models:
                checks = []
                for p, case, first in zip(called, cases, run["triage"][tm]):
                    if first["fields"] is None:
                        checks.append({"posting_id": p["posting_id"], "fields": None, "error": "no triage reply",
                                       "call": None})
                        continue
                    if not first["fields"]["requirements"]:   # no rows, no check, as in the pipeline (§2.4)
                        checks.append({"posting_id": p["posting_id"], "fields": None, "error": None,
                                       "skipped": "no_rows", "call": None})
                        continue
                    scored = triage.scoring(first["fields"], title=p["title"], jd=p["jd"], facts=facts)
                    fields = {**case, "rows": triage.rows_text(first["fields"], scored, block)}
                    checks.append({"posting_id": p["posting_id"],
                                   **_run_call(scratch, "evidence_check", triage.CheckReply, cm, fields)})
                run["pairings"].append({"triage_model": tm, "check_model": cm, "checks": checks})

    written = out_dir / f"compare-{stamp}.json"
    written.write_text(json.dumps(run, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(calibrate.report(run, marked, threshold), file=out)
    print(f"replies in {written}; its calls in {out_dir / f'compare-{stamp}.db'}", file=out)
    return 0


def recheck_cmd(*, path: str | Path | None = None, models: list[str] | None = None, limit: int | None = None,
                cap: float | None = None, from_file: str | Path | None = None, out_dir: str | Path = db.ROOT / "out",
                confirm: Callable[[str], str] = input, out: TextIO | None = None,
                policy_file: str | Path | None = None) -> int:
    """Run the evidence check again on each model for the postings a check
    already ruled (evidence_at set), newest first, at most `limit`, each asked
    what its check was asked: the stored triage reply, the fact texts triage
    kept and today's block, and report against the stored rulings (§2.4,
    calibrate.recheck_report). The database is read as compare reads it
    (_source): read-only, at the code's version, in one pass closed before
    the first call, never written. A model with no price is refused before
    anything is read; the estimate is printed and nothing is sent unless
    confirm answers y; the calls go to out/recheck-<stamp>.db with the day's
    ceiling skipped, the replies to out/recheck-<stamp>.json, and with `cap`
    no call starts once the run's spend and that call's largest reply would
    pass it (llm.reserve, as the budget check counts a call). `from_file`
    prints the report of a recheck file with no call and no database. A
    usage error returns 2, a refusal 1. `policy_file`, --policy, lays the
    run's own policy lines over the policy, checked and printed before
    anything is read, and records them in the json (§7)."""
    out = out or sys.stdout
    if from_file is not None:
        if models or path is not None or limit is not None or cap is not None or policy_file is not None:
            print("--from reads a recheck file; --model, --db, --limit, --cap and --policy make a run, so they never go"
                  " with it", file=out)
            return 2
        print(calibrate.recheck_report(calibrate.load_recheck(from_file)), file=out)
        return 0
    if not models or path is None:
        print("recheck needs --model and --db, or --from", file=out)
        return 2
    if (limit is not None and limit < 1) or (cap is not None and cap <= 0):
        print("--limit and --cap must be above 0", file=out)
        return 2
    if policy_file is not None:
        return importlib.import_module("jobagent.bench").with_policy(policy_file, out, lambda: recheck_cmd(
            path=path, models=models, limit=limit, cap=cap, out_dir=out_dir, confirm=confirm, out=out))
    pol = llm.policy()
    try:
        for model in models:
            llm.price(pol, model)                    # a model with no price is refused before anything is read
    except KeyError as e:
        print(e.args[0], file=out)
        return 1
    if (src := _source(path, out)) is None:
        return 1
    try:
        version = db.require_current(src)
        rows = [db.decode("posting", r) for r in src.execute(
            "SELECT p.*, c.name AS company FROM posting p LEFT JOIN company c ON c.id = p.company_id"
            " WHERE p.evidence_at IS NOT NULL ORDER BY p.evidence_at DESC, p.id DESC LIMIT ?",
            (-1 if limit is None else limit,))]
        history = [r[0] for r in src.execute(
            "SELECT tokens_out FROM llm_call WHERE prompt = 'evidence_check' AND job_id IS NOT NULL"
            " AND tokens_out IS NOT NULL ORDER BY id DESC LIMIT ?", (calibrate.HISTORY_ROWS,))]
    finally:
        src.close()
    block = triage.candidate_block()
    postings = [c for r in rows if (c := calibrate.recheck_case(r)) is not None]
    asking = {}                                      # posting id -> evidence_check.md's fields, as the check filled them
    for c in postings:
        first = calibrate.recheck_first(c)
        if not triage.asked(first):                  # nothing to rule today: no call, as in the pipeline
            c["nothing_to_ask"] = True
            continue
        asking[c["posting_id"]] = {"candidate_block": block, "company": c["company"], "title": c["title"],
                                   "location": c["location"], "jd": c["jd"],
                                   "rows": triage.rows_text(c["fields"], first, block)}
    _, body = llm.load("evidence_check")
    inputs = [math.ceil(len(f"{llm.CACHE_MARK}\n".join(llm.fill(body, f))) / calibrate.CHARS_PER_TOKEN)
              for f in asking.values()]
    guess = calibrate.recheck_estimate(inputs, models, pol, history)
    print(f"recheck: {len(postings)} checked postings, newest first, {len(postings) - len(asking)} with no part to ask;"
          f" evidence_check on {', '.join(models)}", file=out)
    print(f"  {guess['calls']} calls; input about {guess['input']:,.0f} tokens; output about"
          f" {guess['expected_output']:,.0f}, at most {guess['worst_output']:,.0f}", file=out)
    print(f"  about ${guess['expected']:.2f}, at most ${guess['worst']:.2f}; no cache counted", file=out)
    if cap is not None:
        print(f"  --cap ${cap:.2f}: no call starts once the spend and that call's largest reply would pass it",
              file=out)
    if not said_yes(confirm):
        print("nothing sent", file=out)
        return 0
    stamp = time.strftime(COMPARE_STAMP, time.gmtime())
    out_dir = Path(out_dir)
    taken = [f for f in (out_dir / f"recheck-{stamp}.db", out_dir / f"recheck-{stamp}.json") if f.exists()]
    if taken:                                        # another run this second: never share or overwrite its files
        print(f"{taken[0]} already exists: nothing sent; run it again", file=out)
        return 1
    out_dir.mkdir(parents=True, exist_ok=True)
    scratch = db.connect(out_dir / f"recheck-{stamp}.db")   # recheck's own new file: the one it migrates
    run = {"created_at": None, "source": str(path), "user_version": version, "block_hash": triage.block_hash(block),
           "prompt_hash": llm.prompt_hash(llm.load("evidence_check")[0]), "models": models, "cap": cap,
           "stopped": False, "postings": postings, "replies": {m: [] for m in models},
           **({"policy_lines": llm.RUN_LINES} if llm.RUN_LINES is not None else {})}
    try:
        db.migrate(scratch)
        run["created_at"] = db.now(scratch)
        ceiling = llm.knob(pol, "max_tokens", "evidence_check")
        for pid, fields in asking.items():           # posting by posting, every model, so a cap leaves the models near alike
            for m in models:
                if cap is not None and (llm.spent_cost(scratch, pol, night=llm.EVERY)
                                        + llm.reserve(pol, m, ceiling)) > cap:
                    run["stopped"] = True            # the cap: this call and every one after it unsent
                    break
                run["replies"][m].append({"posting_id": pid, **_run_call(scratch, "evidence_check",
                                                                         triage.CheckReply, m, fields)})
            if run["stopped"]:
                break
    finally:
        scratch.close()
    written = out_dir / f"recheck-{stamp}.json"
    written.write_text(json.dumps(run, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(calibrate.recheck_report(run), file=out)
    print(f"replies in {written}; its calls in {out_dir / f'recheck-{stamp}.db'}", file=out)
    return 0


def retriage_cmd(posting_ids: list[int] | tuple = (), *, path: str | Path | None = None,
                 out: TextIO | None = None, confirm: Callable[[str], str] = input) -> int:
    """Re-queue the postings the model judged with an older prompt or
    candidate block, each at its posting's place in the claim order (§2.1,
    Priority), and those gate 1 would now decide, at 0, counted apart, or
    either at 10 for the posting ids given (§2.4). Without ids it prints what it
    would re-queue and the estimated dollars, and asks first."""
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    if (conn := _current(path, out)) is None:
        return 1
    try:
        prompt_hash, block_hash = calibrate.current_hashes()
        wanted = list(posting_ids) or None
        found = calibrate.stale(conn, prompt_hash=prompt_hash, block_hash=block_hash, posting_ids=wanted)
        for_gate_1 = set(calibrate.gate_1_now(conn, wanted))
        for pid in sorted(set(wanted or []) - set(found)):
            p = conn.execute("SELECT state, triage_verdict FROM posting WHERE id = ?", (pid,)).fetchone()
            if p is not None and db.hand_skip(p):
                print(f"posting {pid}: not retriaged: you skipped it by hand (rejected, verdict"
                      f" {p['triage_verdict']}); Undo skip restores it", file=out)
            else:
                print(f"posting {pid}: not retriaged (gate 1's, not triaged or rejected, triage pending,"
                      f" or already on this prompt and block)", file=out)
        if not wanted and found:
            to_gate_1 = sum(pid in for_gate_1 for pid in found)
            to_triage = len(found) - to_gate_1
            each = calibrate.average_triage_cost(conn)
            cost = f"about ${to_triage * each:.2f} at ${each:.3f} a posting" if each is not None else "cost unknown: no priced triage call yet"
            print(f"retriage would re-queue {to_triage} posting{'' if to_triage == 1 else 's'} for triage and"
                  f" {to_gate_1} for gate 1, no model call; {cost}", file=out)
            if not said_yes(confirm):
                print("nothing re-queued", file=out)
                return 0
        job_ids = calibrate.retriage(conn, found, priority=jobs.CONSOLE_PRIORITY if wanted else None,
                                     prompt_hash=prompt_hash, block_hash=block_hash)
        gate_1 = sum(db.get(conn, "job", j)["payload"]["posting_id"] in for_gate_1 for j in job_ids)
    finally:
        conn.close()
    triage = len(job_ids) - gate_1
    print(f"re-queued {triage} posting{'' if triage == 1 else 's'} for triage", file=out)
    if gate_1:
        print(f"re-queued {gate_1} posting{'' if gate_1 == 1 else 's'} for gate 1, no model call", file=out)
    return 0


# ------------------------------------------------------------- the benchmark (§2.6)

def _ids(text: str | None) -> list[int] | None:
    return [int(part) for part in text.split(",") if part.strip()] if text else None


# What each check's --brief sends brief for its run (#133, §2.6): the prompts it calls that have a brief wording.
BRIEF_CHECKS = {"bench-tailor": ("tailor_plan",), "eval-requirements": ("requirement_lines", "requirement_lines_check"),
               "calibrate-review": ("review_requirements", "review_traits", "review_consistency", "item_outcome", "item_clear",
                                    "item_ownership", "item_doubt"),
               "bench-triage": calibrate.BRIEF_PROMPTS}


def brief_refusal(args: argparse.Namespace) -> str | None:
    """Why this run's --brief can't apply, or None: a run that makes no call of the prompts it names (#133, §2.6)."""
    if args.command == "bench-tailor":
        pol = llm.policy()
        if (args.mode or llm.tailor_mode(pol)) != "bank" or (args.select or llm.tailor_select(pol)) != "plan":
            return "--brief goes with --select plan: only the plan has a brief wording"
    if args.command == "calibrate-review" and (args.engine != "v2" or args.from_label):
        return "--brief goes with --engine v2 and a run that calls: the typed and v1 reviews have nothing to leave out"
    if args.command == "eval-requirements" and (args.from_label or args.baseline or args.rejudge):
        return "--brief goes with a run that extracts: --from, --baseline and --rejudge ask no line"
    return None


def bench_cmd(args: argparse.Namespace, *, confirm: Callable[[str], str] = input, out: TextIO | None = None) -> int:
    """bench-tailor, bench-review, bench-report and review-suite (§2.6), imported on use like every agent; a check's
    --brief sends its prompts' brief wording for the run (#133)."""
    out = out or sys.stdout
    if getattr(args, "policy", None) is not None:    # the run's own policy lines, checked before anything is read (§7)
        bench = importlib.import_module("jobagent.bench")
        bare = argparse.Namespace(**{**vars(args), "policy": None})
        return bench.with_policy(args.policy, out, lambda: bench_cmd(bare, confirm=confirm, out=out))
    if not getattr(args, "brief", False):
        return _bench_cmd(args, confirm=confirm, out=out)
    if refused := brief_refusal(args):
        print(refused, file=out)
        return 1
    with llm.briefed(BRIEF_CHECKS[args.command]):
        return _bench_cmd(args, confirm=confirm, out=out)


def _bench_cmd(args: argparse.Namespace, *, confirm: Callable[[str], str], out: TextIO) -> int:
    bench = importlib.import_module("jobagent.bench")
    ask = lambda: said_yes(confirm)
    if args.command == "bench-tailor":
        ask = (lambda: False) if args.estimate else (lambda: True) if args.yes else ask
        own = {"--postings": args.postings, "--model": args.model, "--effort": args.effort, "--label": args.label}
        if args.resume:
            own.update({"--judge-model": args.judge_model, "--judge-effort": args.judge_effort, "--route": args.route,
                        "--rewrites": args.rewrites, "--mode": args.mode, "--select": args.select, "--brief": bool(llm.BRIEF_RUN),
                        "--review": args.review})
            if given := [flag for flag, value in own.items() if value]:
                print(f"--resume goes on with the run's own settings: leave out {', '.join(given)}; nothing read or sent", file=out)
                return 1
            return bench.resume_tailor(args.resume, path=args.db, cap=args.cap, ask=ask, out=out, batch=args.batch,
                                       first_run_all=getattr(args, "first_run_all", False))
        if missing := [flag for flag, value in own.items() if not value]:
            print(f"bench-tailor needs {', '.join(missing)}, or --resume <label>; nothing read or sent", file=out)
            return 1
        return bench.bench_tailor(_ids(args.postings), model=args.model, effort=args.effort, label=args.label, judge_model=args.judge_model,
                                  judge_effort=args.judge_effort, route=args.route, rewrites=None if args.rewrites is None else args.rewrites == "true",
                                  mode=args.mode, cap=args.cap, review_pages=args.review, select=args.select, path=args.db, ask=ask, out=out,
                                  batch=args.batch, first_run_all=getattr(args, "first_run_all", False))
    if args.command == "review-suite":
        return bench.review_suite_run(engine=args.engine, runs=args.runs, label=args.label, path=args.db, suite=args.suite or bench.SUITE,
                                      model=args.model, effort=args.effort, ask=ask, out=out, bank_from=args.bank_from, fresh_bank=args.fresh_bank,
                                      cap=args.cap, pages=args.pages, first_run_all=getattr(args, "first_run_all", False))
    if args.command == "eval-requirements":
        escalation = None if args.escalation is None else args.escalation == "on"
        return bench.eval_requirements(model=args.model, runs=args.runs, label=args.label, path=args.db, cap=args.cap, escalation=escalation,
                                       which=args.set, ask=ask, out=out, from_label=args.from_label, baseline=args.baseline,
                                       rejudge=args.rejudge, first_run_all=getattr(args, "first_run_all", False))
    if args.command == "reextract-requirements":
        return bench.reextract_requirements(states=[s.strip() for s in args.states.split(",") if s.strip()], ask=ask, out=out)
    if args.command == "rescore-reviews":
        return bench.rescore_reviews(args.db, out, write=args.write)
    if args.command == "calibrate-review":
        return bench.calibrate_review_run(engine=args.engine, runs=args.runs, label=args.label, path=args.db, ask=ask, out=out,
                                          from_label=args.from_label, beside=args.beside, lists=args.lists, cap=args.cap,
                                          core_from=args.core_from, model=args.model, fallback=args.fallback,
                                          first_run_all=getattr(args, "first_run_all", False))
    if args.command == "bench-triage":
        return bench.bench_triage(path=args.db, label=args.label, postings=_ids(args.postings), sample=args.sample,
                                  brief=args.brief, effort=args.effort, batch=args.batch, cap=args.cap, resume=args.resume,
                                  estimate=args.estimate, first_run_all=args.first_run_all, no_check=args.no_check, ask=ask,
                                  out=out)
    if args.command == "bench-select":
        return bench_select_cmd(args, out=out)
    if args.command == "bench-answers":
        return bench.bench_answers(args.set, label=args.label, path=args.db, yes=args.yes, cap=args.cap,
                                   sent_from=args.sent_from, out=out, first_run_all=getattr(args, "first_run_all", False))
    if args.command == "bench-mindset":
        try:
            ids = [int(x) for x in args.postings.split(",") if x.strip()] if args.postings else None
        except ValueError:
            print("--postings takes posting ids, comma-separated", file=out)
            return 1
        columns = [c.strip() for c in args.columns.split(",") if c.strip()] if args.columns else None
        return bench.bench_mindset(label=args.label, path=args.db, columns=columns, postings=ids, yes=args.yes,
                                   cap=args.cap, out=out, first_run_all=getattr(args, "first_run_all", False))
    if args.command == "bench-read":
        chosen = {}
        for given in args.item or []:
            item, _, app = given.partition("=")
            if not app.strip().isdigit():
                print("--item takes <item>=<application id>, as q02=43", file=out)
                return 1
            chosen[item.strip()] = int(app)
        return bench.bench_read(path=args.db, label=args.label, go=args.go, cap=args.cap, chosen=chosen, out=out,
                                first_run_all=getattr(args, "first_run_all", False))
    if args.command == "bench-outside":
        chosen = {}
        for given in args.item or []:
            item, _, ref = given.partition("=")
            if not ref.strip().isdigit():
                print("--item takes <item>=<id>, an application id for a round 4 item, a posting id for another, as "
                      "q05=84 or gamma-dec9=310", file=out)
                return 1
            chosen[item.strip()] = int(ref)
        models = [m.strip() for m in args.models.split(",") if m.strip()] if args.models else None
        return bench.bench_outside(path=args.db, label=args.label, models=models, repeat=args.repeat, go=args.go,
                                   cap=args.cap, read_file=args.read_file, marks=args.marks, chosen=chosen, out=out,
                                   first_run_all=getattr(args, "first_run_all", False))
    if args.command == "bench-whole":
        chosen = {}
        for given in args.item or []:
            item, _, app = given.partition("=")
            if not app.strip().isdigit():
                print("--item takes <item>=<application id>, as b03=42", file=out)
                return 1
            chosen[item.strip()] = int(app)
        return bench.bench_whole(path=args.db, test=args.test, label=args.label, go=args.go, cap=args.cap,
                                 batch=args.batch, chosen=chosen, out=out,
                                 first_run_all=getattr(args, "first_run_all", False),
                                 prompts=args.prompts,
                                 only=tuple(i.strip() for i in (args.only or "").split(",") if i.strip()),
                                 writers=tuple(i.strip() for i in (args.writers or "").split(",") if i.strip()),
                                 answers=args.answers, saved=args.saved, resume=args.resume,
                                 choice_only=getattr(args, "choice_only", False),
                                 topics_path=args.topics, from_5d=args.from_5d, from_5e=args.from_5e,
                                 baseline=args.baseline, rehearse=args.rehearse)
    if args.command == "bench-mindset-key":
        return bench.bench_mindset_key(label=args.label, column=args.column, marks=args.marks, out=out)
    if args.command == "bench-mindset-recheck":
        return bench.bench_mindset_recheck(label=args.label, yes=args.yes, regression=args.regression, out=out)
    if args.command == "bench-mindset-compare":
        columns = [c.strip() for c in args.columns.split(",") if c.strip()] if args.columns else None
        return bench.bench_mindset_compare(key_label=args.key, run_label=args.run, columns=columns, out=out)
    if args.command == "bench-review":
        runs = [part.strip() for part in args.from_runs.split(",") if part.strip()] if args.from_runs else []
        return bench.bench_review(model=args.model, effort=args.effort, repeat=args.repeat, label=args.label, runs=runs,
                                  posting_ids=_ids(args.postings), cases=args.cases, path=args.db, engine=args.engine, cap=args.cap,
                                  ask=ask, out=out, first_run_all=getattr(args, "first_run_all", False))
    try:
        if args.blind:
            key = bench.blind(args.runs, args.blind)
            print(f"{len(key)} pages in {args.blind}, the key in {Path(args.blind) / 'key.json'}", file=out)
        else:
            print(bench.report(args.runs), file=out)
    except (OSError, ValueError) as e:
        print(e, file=out)
        return 1
    return 0


def bench_select_cmd(args: argparse.Namespace, *, out: TextIO) -> int:
    """cli bench-select labels|pages|version (issue 343, §2.6, Experiment: choosing bullets with Jev): Jev and Python
    choosing bullets, measured on the user's labels or built beside the Opus plan's pages, no Claude call; version (issue
    383), your version reviewed and revised in code beside the Opus page, on a pages run's postings. The estimate prints
    first; nothing is sent above --cap or without --yes."""
    from jobagent import bench_select
    if args.cap is not None and args.cap <= 0:
        print("--cap must be above 0", file=out)
        return 1
    if args.mode == "version":
        if args.typed or args.postings is not None or args.model:
            print("--typed, --postings and --model don't go with version: it reads --from's postings and reviews on the policy's models", file=out)
            return 1
        return bench_select.version_run(label=args.label, path=args.db, from_label=args.from_label,
                                        cap=bench_select.VERSION_CAP if args.cap is None else args.cap, yes=args.yes, out=out,
                                        pages_root=Path(args.checkout) if args.checkout else None, first_run_all=getattr(args, "first_run_all", False))
    cap = bench_select.CAP if args.cap is None else args.cap
    if args.mode == "labels":
        if args.db or args.postings is not None or args.checkout:
            print("--db, --postings and --checkout go with pages: labels reads config/review-labels", file=out)
            return 1
        typed = [t.strip() for part in args.typed or [] for t in part.split(",") if t.strip()]
        return bench_select.labels_run(label=args.label, typed=typed or None, model=args.model or bench_select.MODEL, cap=cap, yes=args.yes,
                                       from_label=args.from_label, out=out, first_run_all=getattr(args, "first_run_all", False))
    if args.from_label or args.typed:
        print("--from and --typed go with labels", file=out)
        return 1
    return bench_select.pages_run(label=args.label, path=args.db, postings=bench_select.POSTINGS if args.postings is None else args.postings,
                                  model=args.model or bench_select.MODEL, cap=cap, yes=args.yes, out=out,
                                  pages_root=Path(args.checkout) if args.checkout else None, first_run_all=getattr(args, "first_run_all", False))


# ------------------------------------------------------------- the backlog (§2.1)

REGATE_WORDS = {"hard_stop": "blocked by a hard stop", "outside_us": "skipped as outside the US",
                "short_term": "skipped as short-term or contract", "off_target": "skipped as an off-target title",
                "not_engineering": "skipped as naming no engineering work", "off_field": "skipped as outside your field"}


def regate_cmd(*, dry_run: bool = False, path: str | Path | None = None, out: TextIO | None = None) -> int:
    """cli regate (issue 189, §2.4): today's gate 1 over the stored postings still waiting untriaged
    (triage.regate), in one transaction, with no model call, no job and no network. Prints how many it read, each
    rule's count, the field rule's by family, and how many stay untriaged. --dry-run reads the database read-only and
    writes nothing. It never migrates."""
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    if (conn := (_source if dry_run else _current)(path, out)) is None:
        return 1
    try:
        got = triage.regate(conn, dry_run=dry_run)
    finally:
        conn.close()
    print(f"read {got['read']} untriaged posting{'' if got['read'] == 1 else 's'}"
          f" (not added by you, not waiting on a poll's gate 1, never sent to triage)", file=out)
    for rule, n in got["rules"].items():
        print(f"{n} {REGATE_WORDS[rule]}", file=out)
        if rule == "off_field":
            for label, m in got["fields"].items():
                print(f"  {label}: {m}", file=out)
    print(f"{got['untriaged']} stay untriaged", file=out)
    if dry_run:
        print("dry run: nothing written", file=out)
    return 0


def recategorize_cmd(*, dry_run: bool = False, path: str | Path | None = None, out: TextIO | None = None) -> int:
    """cli recategorize (issue 193, §2.4): every stored posting's role_group and role_kind read again from its title
    (db.fill_roles), in one transaction, with no model call, no job and no network. Prints how many it read and
    changed, then the postings in each triage group and each kind as they stand after it. --dry-run reads the
    database read-only, prints what the run would leave and writes nothing. It never migrates."""
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    if (conn := (_source if dry_run else _current)(path, out)) is None:
        return 1
    try:
        titles = conn.execute("SELECT id, title, role_group, role_kind FROM posting ORDER BY id").fetchall()
        after = {r["id"]: roles.columns(r["title"]) for r in titles}
        changed = sum(1 for r in titles if after[r["id"]] != {"role_group": r["role_group"], "role_kind": r["role_kind"]})
        if not dry_run:
            with db.transaction(conn):
                db.fill_roles(conn)
    finally:
        conn.close()
    print(f"read {len(titles)} posting{'' if len(titles) == 1 else 's'}, {changed}"
          f" {'would change' if dry_run else 'changed'}", file=out)
    for name, table, key in (("group", roles.ROLE_GROUPS, "role_group"), ("kind", roles.ROLE_KINDS, "role_kind")):
        print(f"by {name}:", file=out)
        for k, spec in table.items():
            print(f"  {spec['label']}: {sum(1 for a in after.values() if a[key] == k)}", file=out)
    if dry_run:
        print("dry run: nothing written", file=out)
    return 0


BROWSER_SENT = """SELECT a.id, a.posting_id, a.submitted_at, a.submit_mode, a.outcome, a.answers, a.sent_record, c.name AS company,
                         p.title, p.state FROM application a JOIN posting p ON p.id = a.posting_id
                         LEFT JOIN company c ON c.id = p.company_id
                  WHERE a.submitted_at IS NOT NULL AND json_extract(a.answers, '$.browser.ended') = 'submitted'
                  ORDER BY a.submitted_at, a.id"""
BROWSER_LOST = """SELECT a.id, c.name AS company, p.title, p.archived_at, json_extract(a.answers, '$.browser.filled_at') AS filled_at
                  FROM application a JOIN posting p ON p.id = a.posting_id LEFT JOIN company c ON c.id = p.company_id
                  WHERE a.submitted_at IS NULL AND p.archived_at IS NOT NULL
                    AND json_extract(a.answers, '$.browser.filled_at') IS NOT NULL ORDER BY a.id"""


def browser_sends_cmd(*, undo: list[int] | None = None, apply: bool = False, path: str | Path | None = None,
                      out: TextIO | None = None) -> int:
    """cli browser-sends (issue 1011, §2.7, §5): every application whose submitted_at came from the extension's
    `submitted` report (answers.browser.ended submitted), with its sent time, its confirmation address and whether
    "It wasn't sent after all" can undo it; then every unsent application filled in the user's browser whose posting is
    archived. `undo` names sends to put back: submitted_at cleared, submit_mode as the record kept it (else none), the
    session back to filled (its end and the confirmation kept aside as answers.confirmation_undone), and the posting back
    to tailored when it is applied and no other application of it is sent. A send with an outcome recorded is refused.
    Without `apply` it reads the database read-only and writes nothing; it never migrates and calls no model."""
    path = db.DEFAULT_PATH if path is None else path
    out = out or sys.stdout
    undo = list(undo or [])
    if (conn := (_current if apply and undo else _source)(path, out)) is None:
        return 1
    try:
        sent = [db.decode("application", r) for r in conn.execute(BROWSER_SENT)]
        print(f"{len(sent)} sent by the extension's confirmation:", file=out)
        for r in sent:
            url = ((r["answers"] or {}).get("confirmation") or {}).get("url") or "no address"
            can = "undo in Applications" if r["sent_record"] else "undo here with --undo"
            print(f"  #{r['id']} {r['company']}: {r['title']}, sent {r['submitted_at']}, {url} ({can})", file=out)
        lost = conn.execute(BROWSER_LOST).fetchall()
        print(f"{len(lost)} filled in your browser, not sent, posting archived:", file=out)
        for r in lost:
            print(f"  #{r['id']} {r['company']}: {r['title']}, filled {r['filled_at']}, archived {r['archived_at']}", file=out)
        by_id = {r["id"]: r for r in sent}
        refused = 0
        for app_id in undo:
            r = by_id.get(app_id)
            why = ("not sent by the extension's confirmation" if r is None
                   else "an outcome is recorded" if r["outcome"] != "pending" or conn.execute(
                       "SELECT 1 FROM application_outcome WHERE application_id = ? AND undone_at IS NULL", (app_id,)).fetchone() else None)
            if why:
                refused += 1
                print(f"#{app_id}: not undone, {why}", file=out)
                continue
            print(f"#{app_id}: {'put back' if apply else 'would put back'} to filled and unsent", file=out)
            if apply:
                with db.transaction(conn):
                    answers = dict(r["answers"] or {})
                    browser = {k: v for k, v in (answers.get("browser") or {}).items() if k not in ("ended", "seen")}
                    answers = {**{k: v for k, v in answers.items() if k != "confirmation"}, "browser": browser, "unconfirmed": None,
                               "confirmation_undone": answers.get("confirmation")}
                    db.update(conn, "application", app_id, {"submitted_at": None, "answers": answers, "sent_record": {},
                                                            "submit_mode": (r["sent_record"] or {}).get("submit_mode")})
                    if r["state"] == "applied" and not db.sent_application(conn, r["posting_id"]):
                        db.update(conn, "posting", r["posting_id"], {"state": "tailored"})
        if undo and not apply:
            print("a dry run: nothing written; --apply puts them back", file=out)
    finally:
        conn.close()
    return 1 if refused else 0


def fold_copies_cmd(*, dry_run: bool = False, path: str | Path | None = None, out: TextIO | None = None) -> int:
    """cli fold-copies (issue 194, §2.3): db.fold_copies over the stored postings, in one transaction, with no model
    call, no job and no network. Prints each group it folds, its lead and each posting folded into it with its
    location, then the totals. --dry-run reads the database read-only and writes nothing. It never migrates."""
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    if (conn := (_source if dry_run else _current)(path, out)) is None:
        return 1
    try:
        groups = db.fold_copies(conn, dry_run=dry_run)
    finally:
        conn.close()
    for g in groups:
        print(f"#{g['lead']} {g['company']}: {g['title']} ({g['location'] or 'no location'})", file=out)
        for c in g["copies"]:
            print(f"  #{c['id']} {c['location'] or 'no location'}  {c['url']}", file=out)
    folded = sum(len(g["copies"]) for g in groups)
    print(f"{'would fold' if dry_run else 'folded'} {folded} posting{'' if folded == 1 else 's'}"
          f" into {len(groups)} row{'' if len(groups) == 1 else 's'}", file=out)
    if dry_run:
        print("dry run: nothing written", file=out)
    return 0


def _given_names(given: list[str] | None) -> dict[int, str]:
    """`--name ID=NAME`, each once, by id; ValueError naming the one that isn't."""
    out: dict[int, str] = {}
    for item in given or []:
        key, sep, name = item.partition("=")
        if not sep or not key.strip().lstrip("#").isdigit() or not name.strip():
            raise ValueError(f"--name {item!r}: give it as ID=NAME, the company's id and its name")
        out[int(key.strip().lstrip("#"))] = " ".join(name.split())
    return out


RENAME_FROM = {"yours": "yours", "own": "the site is its own", "page": "the site's page"}


def rename_companies_cmd(*, yes: bool = False, given: list[str] | None = None, path: str | Path | None = None,
                         out: TextIO | None = None, client=None) -> int:
    """cli rename-companies (issue 1002, §2.3): every company whose name is a URL or a host (ats/names.is_url_name),
    each with the name it would take: the user's `--name ID=NAME`, else a search platform's site's own company or the name
    its page gives (ats/names.site_name, one page read a site, no model call); one that none names is listed for the user's
    answer, and a site that gave no answer (a timeout, a network failure) as not read this time, to run again (issue
    1496). A name another company already holds (case-insensitive, as db.company_by_name finds one) is left as it is
    and the pair printed: two rows are never merged. A dry run unless --yes, which renames in one transaction. It never
    migrates."""
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    try:
        answers = _given_names(given)
    except ValueError as e:
        print(e, file=out)
        return 2
    if (conn := (_current(path, out, patient=True) if yes else _source(path, out))) is None:
        return 1
    try:
        rows = [dict(r) for r in conn.execute("SELECT id, name, ats, ats_slug FROM company WHERE user_id = 1 ORDER BY id")]
        named = [r for r in rows if ats_names.is_url_name(r["name"], r["ats"], r["ats_slug"])]
        if stray := sorted(set(answers) - {r["id"] for r in named}):
            print(f"--name for {', '.join(f'#{i}' for i in stray)}: no company with that id is named by a URL", file=out)
            return 2
        with contextlib.ExitStack() as stack:
            reader = client
            for r in named:
                if r["id"] in answers:
                    r["new"], r["from"] = answers[r["id"]], "yours"
                    continue
                if reader is None:
                    reader = stack.enter_context(ats.client())
                try:
                    found = ats_names.site_name(reader, r["ats"], r["ats_slug"]) if r["ats"] and r["ats_slug"] else None
                except ats.BoardError as e:          # nothing answered: this site alone is left for another run
                    found, r["unread"] = None, str(e)
                r["new"], r["from"] = found if found else (None, None)
        renamed, left, unnamed, unread = [], [], [], []
        with (db.transaction(conn) if yes else contextlib.nullcontext()):
            taken = {r["name"].casefold(): r["id"] for r in rows}
            for r in named:
                if "unread" in r:
                    unread.append(r)
                    print(f"#{r['id']} {r['name']}\n  not read this time ({r['unread']}): run it again, or give it with"
                          f" --name {r['id']}=NAME", file=out)
                    continue
                if r["new"] is None:
                    unnamed.append(r)
                    print(f"#{r['id']} {r['name']}\n  no name read: give it with --name {r['id']}=NAME", file=out)
                    continue
                holder = taken.get(r["new"].casefold())
                if holder is not None and holder != r["id"]:
                    left.append(r)
                    print(f"#{r['id']} {r['name']}\n  -> {r['new']} ({RENAME_FROM[r['from']]}), left as it is: company"
                          f" #{holder} is already named that", file=out)
                    continue
                print(f"#{r['id']} {r['name']}\n  -> {r['new']} ({RENAME_FROM[r['from']]})", file=out)
                renamed.append(r)
                taken.pop(r["name"].casefold(), None)
                taken[r["new"].casefold()] = r["id"]
                if yes:
                    db.update(conn, "company", r["id"], {"name": r["new"]})
    finally:
        conn.close()
    plural = lambda n: "y" if n == 1 else "ies"
    print(f"{'renamed' if yes else 'would rename'} {len(renamed)} compan{plural(len(renamed))}; {len(unnamed)} need"
          f" your name; {len(left)} left as {'it is' if len(left) == 1 else 'they are'}"
          f"{f'; {len(unread)} not read this time' if unread else ''}", file=out)
    if not yes:
        print("dry run: nothing written; --yes renames", file=out)
    return 0


REBUILD_WORDS = {"rebuilt": "rebuilt", "would": "would rebuild", "failed": "failed", "left": "left"}


def refresh_pages_cmd(*, apply: bool = False, path: str | Path | None = None, out: TextIO | None = None) -> int:
    """cli refresh-pages (issue 349, §2.6, Refreshing unsent pages): every page still in the queue rebuilt from today's
    bank with no model call, each removed bullet swapped for its replacement and the summary its version's; a dry run,
    reading the database read-only, unless --apply, which lands each page that passes every check. One row per
    application: company, title, version, the swaps, and rebuilt, failed (with its check) or left. It never migrates."""
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    from jobagent import refresh
    out = out or sys.stdout
    conn = _current(path, out, patient=True) if apply else _source(path, out)   # --apply waits out the workers' writes
    if conn is None:
        return 1
    try:
        need, degree_need, most = refresh.reads_estimate(conn, refresh.unsent_pages(conn))   # Jev's reads (issues 558, 627)
        if apply and need and (why := refresh.research_refusal(conn, most)):
            print(f"{need} page{' needs' if need == 1 else 's need'} Jev's research read and --apply can't ask it: {why}. "
                  "Nothing written.", file=out)
            return 1
        if apply and degree_need and (why := refresh.research_refusal(conn, most)):
            print(f"{degree_need} page{' needs' if degree_need == 1 else 's need'} Jev's degree read and --apply can't ask "
                  f"it: {why}. Nothing written.", file=out)
            return 1
        rows = refresh.refresh_pages(conn, apply=apply)
        budget = refresh.research_budget(conn) if (need or degree_need) and most is not None else None   # the dry run's line
    finally:
        conn.close()
    for r in rows:
        said = REBUILD_WORDS[r.outcome] + (f": {r.why}" if r.why else "")
        print(f"{r.company} | {r.title} | {r.variant or '?'} | {'; '.join(r.swaps) or 'no swaps'} | {said}", file=out)
    counts = {k: sum(1 for r in rows if r.outcome == k) for k in REBUILD_WORDS}
    print(f"{len(rows)} unsent page{'' if len(rows) == 1 else 's'}: " + ", ".join(f"{counts[k]} {REBUILD_WORDS[k]}"
                                                                         for k in REBUILD_WORDS if counts[k] or k in ("failed", "left")), file=out)
    first = sum(1 for r in rows if r.education_first and r.outcome in ("rebuilt", "would"))
    print(f"{first} page{'' if first == 1 else 's'} {('prints' if first == 1 else 'print') if apply else 'would print'} Education first"
          + (", more where --apply's degree reads ask for a master's or doctorate" if not apply and degree_need else ""), file=out)
    if not apply:
        if need:                                     # Jev's research read, asked only with --apply (issue 558)
            print(f"{need} page{'' if need == 1 else 's'} with no research read: --apply asks Jev once each", file=out)
        if degree_need:                              # Jev's degree read, asked only with --apply (issue 627)
            print(f"{degree_need} page{'' if degree_need == 1 else 's'} with no degree read: --apply asks Jev once each",
                  file=out)
        if need or degree_need:
            print(f"Jev's reads: {need + degree_need} call{'' if need + degree_need == 1 else 's'}, "
                  + (f"at most ${most:.4f} in all" if most is not None else
                     "but Jev has no price in the profile, so --apply refuses until it has one"), file=out)
            if budget is not None:
                spent, ceiling = budget
                print(f"the day's budget: ${spent:.2f} spent of daily_cost_ceiling ${ceiling:.2f}"
                      + ("" if spent + most <= ceiling else
                         f"; --apply refuses until it is raised by at least ${spent + most - ceiling:.4f}"), file=out)
        print("dry run: nothing written; --apply lands the pages that pass", file=out)
    return 0


def redraft_answers_cmd(*, yes: bool = False, cap: float = 2.0, path: str | Path | None = None, out: TextIO | None = None) -> int:
    """cli redraft-answers (issue 349, §5): Draft again on every unsent form with drafts, a tailor_answer job each at a
    priority below the console's. It prints how many, the estimate (the mean whole cost of the last 20 drafts at today's
    prompt hashes, every call of each, each at the standard price, times that count; issues 357 and 821) and the prompt
    hashes the calls will log, and enqueues nothing without --yes, nothing with fewer than 3 such drafts, and nothing past --cap dollars. It never migrates and makes no model call itself."""
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    from jobagent import refresh
    out = out or sys.stdout
    if cap <= 0:
        print("--cap must be above 0", file=out)
        return 1
    if (conn := (_current if yes else _source)(path, out)) is None:
        return 1
    try:
        got = refresh.redraft_answers(conn, yes=yes, cap=cap)
    finally:
        conn.close()
    ready, mean = got["ready"], got["mean"]
    print(f"{len(ready)} unsent form{'' if len(ready) == 1 else 's'} with drafts to draft again", file=out)
    for item in ready:
        print(f"  {item['company']} | {item['title']}", file=out)
    for item in got["left"]:
        print(f"  left: {item['company']} | {item['title']}: {item['why']}", file=out)
    first = refresh.answer_prompt_hash()
    hashes = [first, *sorted(refresh.answer_prompt_hashes() - {first})]   # the letter's writer's second (issue 821)
    print(f"prompt: {refresh.tailor.ANSWER_PROMPT} at {' and '.join(hashes)}", file=out)
    n = got["drafts"]
    if mean is None:
        print(f"Too few drafts to estimate from: {n} {'draft' if n == 1 else 'drafts'} at today's prompt, and the "
              f"estimate needs {refresh.MIN_DRAFTS}. Tonight's drafts add more, and Draft again on a form in the console adds one.",
              file=out)
        return 0
    print(f"estimate: ${got['estimate']:.2f}, {len(ready)} x ${mean:.4f}, the mean whole cost of the last {n} "
          f"draft{'' if n == 1 else 's'} at today's prompt, every call of each", file=out)
    if got["over_cap"]:
        print(f"{len(got['over_cap'])} past the ${cap:.2f} cap, never queued: "
              + ", ".join(f"{i['company']} | {i['title']}" for i in got["over_cap"]), file=out)
    if not yes:
        print(f"nothing queued: run again with --yes to queue {len(ready) - len(got['over_cap'])}", file=out)
    else:
        print(f"queued {len(got['queued'])} tailor_answer job{'' if len(got['queued']) == 1 else 's'} (draft again)", file=out)
    return 0


def backlog_cmd(action: str, *, path: str | Path | None = None, out: TextIO | None = None) -> int:
    """hold, hold-failed or release (§2.1, The backlog): print a count. It never
    migrates, as calibrate doesn't, and never runs a job."""
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    if (conn := _current(path, out)) is None:
        return 1
    try:
        if action == "hold":
            print(f"held {jobs.hold_backlog(conn)} queued triage jobs the poller made", file=out)
        elif action == "hold-failed":
            moved, left = jobs.hold_failed(conn)
            print(f"held {moved} failed triage jobs whose last error was a connection error;"
                  f" left {left} failed: state gives their posting no job today, or it has a newer one", file=out)
        else:
            try:                                     # a held overnight job waits for the next night's start (§2.1)
                pol = llm.policy()
            except Exception as e:                   # an unreadable profile releases nothing
                print(f"can't read the policy, so nothing was released: {e}", file=out)
                return 1
            n = llm.tonight(conn, pol)               # the Nightly switch's window and budget (#67)
            night = llm.tonight_start(n) if n["budget"] is not None else None
            print(f"released {jobs.release_backlog(conn, night=night)} held jobs to the queue", file=out)
            kept = conn.execute("SELECT count(*) FROM job WHERE state = 'held' AND overnight = 1").fetchone()[0]
            if kept:
                print(f"left {kept} overnight jobs held: no nightly budget is set (§2.1)", file=out)
    finally:
        conn.close()
    return 0


# ------------------------------------------------------------- Jev reads the queue (§2.4, issue 526)

JEV_QUEUE_CAP = 0.50                                 # dollars: jev-queue refuses an estimate above it unless --cap says otherwise
GATE_DIR = db.ROOT / "out" / "gate"                  # out/gate/queue-<UTC stamp>.json: one run's answers and decisions


def _jev_states(conn: sqlite3.Connection, row: dict) -> tuple[dict, dict | None, dict]:
    """A posting's two states as Jev before triage asks them (§2.4, issue 551): the first, `gate.state`; the second,
    `{description}` from its stored description, or None when it is empty; and the description's record."""
    from jobagent import gate
    jd = conn.execute("SELECT jd_text FROM posting WHERE id = ?", (row["id"],)).fetchone()[0]
    described, said = gate.description_state({"jd_text": jd})
    return gate.state(row, row.get("company")), described, said


def _jev_estimate(asked: list, model: str, rate: float) -> tuple[float, float, int]:
    """(about, at most, second calls) for each (first state, description state) in `asked`: each request's characters
    over four, and at most a token per byte, at `rate`; a description's call counted for every posting that has one,
    though it is sent only when the first call rejects nothing (issue 551)."""
    from jobagent import gate
    first, second = gate.calls()
    expected = worst = 0.0
    seconds = 0
    for st, described in asked:
        for state, names in ((st, first), (described, second)):
            if state is None or not names:
                continue
            seconds += state is described
            _, body = llm.decision_request(gate.PROMPT, model, state, names)
            text = json.dumps(body, ensure_ascii=False, sort_keys=True)
            expected += len(text) / 4 * rate / 1_000_000
            worst += len(text.encode()) * rate / 1_000_000
    return expected, worst, seconds


def _second_said(second: list[str], seconds: int) -> str:
    """The estimate line's words for the description's call (issue 551): '' while no block reads the description."""
    if not second:
        return ""
    return (f", and one on the description for each the first keeps ({len(second)} question"
            f"{'' if len(second) == 1 else 's'}; {seconds} with a description, each counted)")


def _jev_ask(conn: sqlite3.Connection, st: dict, described: dict | None, said: dict, model: str) -> dict:
    """Jev's reading of one posting as before triage (§2.4, issue 551): the first call; then, when it rejects nothing
    and there is a description, the second. {answers, rejected, llm_call_ids, prompt_hash, description}. A failed call
    raises; a call that answered before it is in `llm_call` already."""
    from jobagent import gate
    first, second = gate.calls()
    got = llm.decide(gate.PROMPT, conn=conn, job_id=None, model=model, state=st, questions=first)
    out = {"answers": dict(got.answers), "rejected": gate.read(got.answers, st), "llm_call_ids": [got.llm_call_id],
           "prompt_hash": got.prompt_hash}
    if out["rejected"] is None and second:
        out["description"] = said
        if described is not None:
            more = llm.decide(gate.PROMPT, conn=conn, job_id=None, model=model, state=described, questions=second)
            out["answers"].update(more.answers)
            out["llm_call_ids"].append(more.llm_call_id)
            out["rejected"] = gate.read(more.answers, described)
    return out


def jev_queue_cmd(*, yes: bool = False, cap: float = JEV_QUEUE_CAP, limit: int | None = None,
                  path: str | Path | None = None, out: TextIO | None = None) -> int:
    """cli jev-queue (issue 526, §2.4, Jev reads the queue): one jev_gate call per posting the queue shows today
    (db.queue), its state the company, the title and the location (gate.state), every block of the first call asked,
    then, when it rejects nothing, a second on the description (issue 551, _jev_ask). The count and the estimate, both
    calls counted, print first; nothing is sent above --cap or without --yes, and --limit reads the queue's first N. With
    --yes, a posting a block rejects (gate.read, at gate.FLOOR) is archived, its pending jobs dismissed, never one with a
    sent application, and printed with its reason; every answer and decision goes to out/gate/queue-<stamp>.json. A
    failed call stops the run there. It refuses to start while gate.problems() is not empty, and never migrates."""
    from jobagent import gate
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    if found := gate.problems():
        print(f"{gate.PROMPT}.md breaks its grammar, so nothing is asked:", file=out)
        for line in found:
            print(f"  {line}", file=out)
        return 1
    if cap <= 0 or (limit is not None and limit <= 0):
        print("--cap and --limit must be above 0", file=out)
        return 1
    pol, model = llm.policy(), llm.JEV_MODEL
    try:
        rate = llm.price(pol, model)["input"]
    except KeyError as e:
        print(f"{e.args[0]}: give Jev's price in the profile's prices: lines", file=out)
        return 1
    if yes and llm.REPLAY_DIR is None:
        try:
            llm.check_gateway_key()
        except ValueError as e:
            print(e, file=out)
            return 1
    if (conn := _current(path, out)) is None:
        return 1
    try:
        rows = db.queue(conn, pol, detail=False, own=False)
        rows = rows[:limit] if limit else rows
        asked = [(r, *_jev_states(conn, r)) for r in rows]
        expected, worst, seconds = _jev_estimate([(st, d) for _, st, d, _ in asked], model, rate)
        first, second = gate.calls()
        print(f"jev-queue: {len(asked)} posting{'' if len(asked) == 1 else 's'} in the queue, one call each to Jev ({model}),"
              f" {len(first)} questions a call{_second_said(second, seconds)}; no Claude call", file=out)
        print(f"  estimate: about ${expected:.4f}, at most ${worst:.4f} (a token per byte); output is free", file=out)
        if expected > cap:
            print(f"the estimate, ${expected:.4f}, is above --cap ${cap:.2f}: nothing sent", file=out)
            return 1
        if _no_room(conn, worst, out):
            return 1
        if not yes:
            print("nothing sent: run again with --yes to spend it and archive what Jev rejects", file=out)
            return 0
        return _jev_queue_run(conn, asked, model, out)
    finally:
        conn.close()


def _no_room(conn: sqlite3.Connection, most: float, out: TextIO) -> bool:
    """True, after printing why, when the day's budget has no room for the estimate's `at most` figure: a Jev command
    sends nothing then, instead of stopping at its first call (refresh.budget_refusal, issue 611, §2.4)."""
    from jobagent import refresh
    if (why := refresh.budget_refusal(conn, most)) is None:
        return False
    print(f"{why}. Nothing sent.", file=out)
    return True


def _jev_queue_run(conn: sqlite3.Connection, asked: list, model: str, out: TextIO) -> int:
    """The run jev_queue_cmd starts with --yes: each posting asked, read and, when rejected, archived, in queue order.
    The report is written however the run ends, a database error or a Ctrl-C too, so no paid answer is lost."""
    from jobagent import gate
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    report = {"at": stamp, "model": model, "prompt": gate.PROMPT, "threshold": gate.FLOOR,
              "hashes": {b["id"]: b["hash"] for b in gate.categories()}, "postings": []}
    archived = kept = 0
    code = 1
    try:
        for row, st, described, said in asked:
            before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
            try:
                got = _jev_ask(conn, st, described, said, model)
            except Exception as e:                   # a failed call decides nothing: the run stops here
                print(f"stopped at {st['company']} | {st['title']}: {type(e).__name__}: {e}", file=out)
                paid = [r[0] for r in conn.execute(
                    "SELECT id FROM llm_call WHERE id > ? AND prompt = ? AND job_id IS NULL",
                    (before, gate.PROMPT))]          # a first call answered before it; a triage slot's has a job (#599)
                report["stopped"] = {"posting_id": row["id"], "error": f"{type(e).__name__}: {e}", "llm_call_ids": paid}
                return 1
            found = got["rejected"]
            entry = {"posting_id": row["id"], **st, "answers": got["answers"], "llm_call_id": got["llm_call_ids"][0],
                     "llm_call_ids": got["llm_call_ids"], "prompt_hash": got["prompt_hash"], "rejected": found,
                     "archived": False, **({"description": got["description"]} if "description" in got else {})}
            report["postings"].append(entry)
            if found is not None:
                what = _archive_rejected(conn, row["id"])
                entry["archived"] = what == ARCHIVED
                if not entry["archived"]:
                    entry["kept"] = what
                print(f"{what}: {st['company']} | {st['title']} | {st['location']} | {found['rationale']}", file=out)
            archived += entry["archived"]
            kept += not entry["archived"]
        code = 0
        return 0
    finally:
        ids = [i for p in report["postings"] for i in p["llm_call_ids"]]
        ids += (report.get("stopped") or {}).get("llm_call_ids", [])   # a first call paid before the second failed
        try:                                         # the report comes first: a broken connection still writes it
            spent = conn.execute(f"SELECT COALESCE(SUM(COALESCE(gateway_cost, cost, 0)), 0) FROM llm_call WHERE id IN "
                                 f"({', '.join('?' * len(ids))})", ids).fetchone()[0] if ids else 0
        except sqlite3.Error:
            spent = None
        report["spent"] = spent
        if code and "stopped" not in report:
            report["stopped"] = {"error": "the run ended early"}
        GATE_DIR.mkdir(parents=True, exist_ok=True)
        written = GATE_DIR / f"queue-{stamp}.json"
        written.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        cost = "an unknown amount" if spent is None else f"${spent:.4f}"
        print(f"{archived} archived, {kept} kept, of {len(report['postings'])} read; {cost} spent; every answer in "
              f"{written}", file=out)


ARCHIVED = "archived"


JEV_TEST_CAP = 0.50                                  # dollars: jev-test run refuses an estimate above it unless --cap says otherwise
KEYS = {"k": "keep", "n": "never", "u": "unsure"}    # the blind test's one-key answers (issue 530)


def jev_test_cmd(action: str, *, queue: bool = False, untriaged: int = 0, cap: float = JEV_TEST_CAP, yes: bool = False,
                 file: str | Path | None = None, path: str | Path | None = None, ask: Callable[[str], str] = input,
                 out: TextIO | None = None) -> int:
    """cli jev-test run|label|score|archive (issue 530, §2.4, The blind test of Jev). `run` asks Jev about the queue's
    postings and a seeded sample of untriaged ones Python's gate passes, archives nothing and prints nothing of Jev's
    answers; `label` asks the user keep, never or unsure for each row, shuffled, blind; `score` sets the user's labels against
    Jev's decisions; `archive` archives the user's nevers and Jev's rejects the user didn't keep, and marks the user's keeps kept (issue
    537). Only `run` calls a model; none migrates."""
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    if action not in ("run", "label", "score", "archive"):
        raise ValueError(f"jev-test {action!r}: run, label, score or archive")
    if action == "run":
        return _jev_test_run(queue=queue, untriaged=untriaged, cap=cap, yes=yes, path=path, out=out)
    found = Path(file) if file else _latest_test()
    if found is None or not found.is_file():
        print("no test file: run `python -m jobagent.cli jev-test run` first", file=out)
        return 1
    try:
        data = json.loads(found.read_text(encoding="utf-8"))
        rows = data["rows"]
        if not isinstance(rows, list) or not all(isinstance(r, dict) and "posting_id" in r for r in rows):
            raise ValueError("its rows are not a test's rows")
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"{found} is no jev-test file ({type(e).__name__}: {e}); name one with --file", file=out)
        return 1
    labels_path = found.with_name(found.stem + ".labels.json")
    try:
        labels = json.loads(labels_path.read_text(encoding="utf-8")) if labels_path.is_file() else {}
    except ValueError as e:
        print(f"{labels_path} can't be read ({e}); move it aside and label again", file=out)
        return 1
    if action == "label":
        return _jev_test_label(data, labels, labels_path, ask, out)
    if action == "score":
        return _jev_test_score(data, labels, out)
    return _jev_test_archive(data, labels, yes=yes, path=path, out=out)


def _latest_test() -> Path | None:
    """The newest test file holding at least one row: a run whose every call failed never hides the one before it."""
    for p in sorted((p for p in GATE_DIR.glob("test-*.json") if not p.name.endswith(".labels.json")), reverse=True):
        try:
            if json.loads(p.read_text(encoding="utf-8")).get("rows"):
                return p
        except (OSError, ValueError):
            continue
    return None


def _untriaged_passed(conn: sqlite3.Connection, n: int, seed: str) -> list[dict]:
    """N live untriaged postings Python's gate 1 passes, never one you added, drawn at random, seeded (issue 530): the
    candidates shuffled without their descriptions, then each description read in that order until N pass gate 1,
    so a database of tens of thousands of postings costs a fraction of a second."""
    import random
    rows = [dict(r) for r in conn.execute(
        f"""SELECT p.id, p.title, p.location, p.url, c.name AS company FROM posting p JOIN company c ON c.id = p.company_id
            WHERE {db.UNTRIAGED_SQL} AND p.source != ? ORDER BY p.id""", (roles.MANUAL,))]
    random.Random(seed).shuffle(rows)
    picked = []
    for r in rows:
        if len(picked) >= n:
            break
        jd = conn.execute("SELECT jd_text FROM posting WHERE id = ?", (r["id"],)).fetchone()[0] or ""
        if triage.gate_1(r["title"] or "", jd, r["location"] or "", r["company"]) is None:
            picked.append(r)
    return picked


def _write_test(written: Path, head: dict, rows: list, spent) -> None:
    """The test file, whole, through a temporary file and a rename, so a stop never leaves half of it."""
    tmp = written.with_name(written.name + ".tmp")
    tmp.write_text(json.dumps({**head, "spent": spent, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, written)


def _jev_test_run(*, queue: bool, untriaged: int, cap: float, yes: bool, path: str | Path, out: TextIO) -> int:
    from jobagent import gate
    if found := gate.problems():
        print(f"{gate.PROMPT}.md breaks its grammar, so nothing is asked:", file=out)
        for line in found:
            print(f"  {line}", file=out)
        return 1
    if not queue and untriaged <= 0:
        print("name what to read: --queue, --untriaged N, or both", file=out)
        return 1
    if cap <= 0 or untriaged < 0:
        print("--cap must be above 0 and --untriaged 0 or more", file=out)
        return 1
    pol, model = llm.policy(), llm.JEV_MODEL
    try:
        rate = llm.price(pol, model)["input"]
    except KeyError as e:
        print(f"{e.args[0]}: give Jev's price in the profile's prices: lines", file=out)
        return 1
    if yes and llm.REPLAY_DIR is None:
        try:
            llm.check_gateway_key()
        except ValueError as e:
            print(e, file=out)
            return 1
    if (conn := _current(path, out)) is None:
        return 1
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    rows, ids, code = [], [], 1
    GATE_DIR.mkdir(parents=True, exist_ok=True)
    written = GATE_DIR / f"test-{stamp}.json"
    head = {"at": stamp, "model": model, "prompt": gate.PROMPT, "threshold": gate.FLOOR, "db": str(Path(path).resolve()),
            "hashes": {b["id"]: b["hash"] for b in gate.categories()}}
    try:
        picked: dict[int, tuple[str, dict]] = {}
        if queue:
            for r in db.queue(conn, pol, detail=False, own=False):
                picked.setdefault(r["id"], ("queue", r))
        if untriaged:
            for r in _untriaged_passed(conn, untriaged, stamp):
                picked.setdefault(r["id"], ("untriaged", r))
        asked = [(source, r, *_jev_states(conn, r)) for source, r in picked.values()]
        expected, worst, seconds = _jev_estimate([(st, d) for _, _, st, d, _ in asked], model, rate)
        sources = {s: sum(1 for x, *_ in asked if x == s) for s in ("queue", "untriaged")}
        print(f"jev-test: {len(asked)} postings ({sources['queue']} in the queue, {sources['untriaged']} untriaged that"
              f" Python's gate passes), one call each to Jev ({model}){_second_said(gate.calls()[1], seconds)};"
              f" nothing archived; no Claude call", file=out)
        print(f"  estimate: about ${expected:.4f}, at most ${worst:.4f} (a token per byte); output is free", file=out)
        if expected > cap:
            print(f"the estimate, ${expected:.4f}, is above --cap ${cap:.2f}: nothing sent", file=out)
            return 1
        if _no_room(conn, worst, out):
            return 1
        if not yes:
            print("nothing sent: run again with --yes to spend it", file=out)
            return 0
        for source, r, st, described, said in asked:
            before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
            try:   # a failed call or a Ctrl-C, in the call or after it, stops the run; the rows written are kept
                got = _jev_ask(conn, st, described, said, model)
                ids += got["llm_call_ids"]           # counted in the spend at once, its row written or not
                rows.append({"posting_id": r["id"], "source": source, **st, "url": r.get("url"),
                             "answers": got["answers"], "llm_call_id": got["llm_call_ids"][0],
                             "llm_call_ids": got["llm_call_ids"], "rejected": got["rejected"],
                             **({"description": got["description"]} if "description" in got else {})})
                _write_test(written, head, rows, None)   # each row on disk at once: a dropped session loses none
            except (Exception, KeyboardInterrupt) as e:
                ids += [i for (i,) in conn.execute(
                    "SELECT id FROM llm_call WHERE id > ? AND prompt = ? AND job_id IS NULL",
                    (before, gate.PROMPT)) if i not in ids]   # a first call answered; a triage slot's has a job (#599)
                print(f"stopped after {len(rows)} of {len(asked)}: {type(e).__name__}: {e}", file=out)
                break
        else:
            code = 0
        spent = conn.execute(f"SELECT COALESCE(SUM(COALESCE(gateway_cost, cost, 0)), 0) FROM llm_call WHERE id IN "
                             f"({', '.join('?' * len(ids))})", ids).fetchone()[0] if ids else 0
    finally:
        conn.close()
    _write_test(written, head, rows, spent)
    print(f"{len(rows)} read, ${spent:.4f} spent; the answers are in {written}, unread", file=out)
    if rows:
        print("label them blind: python -m jobagent.cli jev-test label", file=out)
    return code


def _jev_test_label(data: dict, labels: dict, labels_path: Path, ask: Callable[[str], str], out: TextIO) -> int:
    """Each unlabelled row, shuffled by the file's stamp, its company, title, location and link only; each answer
    written at once, through a temporary file and a rename, so a stop loses nothing (issue 530)."""
    import random
    rows = data["rows"]
    order = list(range(len(rows)))
    random.Random(data["at"]).shuffle(order)
    todo = [i for i in order if str(rows[i]["posting_id"]) not in labels]
    print(f"{len(labels)} labelled, {len(todo)} to go. For each: k keep (you would apply), n never, u unsure, q stop.",
          file=out)
    for i in todo:
        r = rows[i]
        print(f"\n{len(labels) + 1}/{len(rows)}  {r['company']} | {r['title']} | {r['location']}", file=out)
        if r.get("url"):
            print(f"  {r['url']}", file=out)
        while True:
            try:
                got = ask("keep, never or unsure? [k/n/u, q to stop] ").strip().lower()
            except EOFError:
                got = "q"
            if got in (*KEYS, "q"):
                break
            print("  k, n, u or q", file=out)
        if got == "q":
            break
        labels[str(r["posting_id"])] = KEYS[got]
        tmp = labels_path.with_name(labels_path.name + ".tmp")
        tmp.write_text(json.dumps(labels, indent=1), encoding="utf-8")
        os.replace(tmp, labels_path)
    print(f"\n{len(labels)} of {len(rows)} labelled, in {labels_path}; the score: python -m jobagent.cli jev-test score",
          file=out)
    return 0


def _jev_test_score(data: dict, labels: dict, out: TextIO) -> int:
    from jobagent import gate
    got = gate.score(data["rows"], labels)
    line = lambda r: f"  {r['company']} | {r['title']} | {r['location']}"   # noqa: E731
    print(f"jev-test score: {got['rows']} rows, {got['labelled']} labelled (keep {got['counts']['keep']}, never "
          f"{got['counts']['never']}, unsure {got['counts']['unsure']}), {got['unlabelled']} unlabelled", file=out)
    print(f"Jev rejects you would keep (a role it would lose): {len(got['wrong_rejects'])}", file=out)
    for r in got["wrong_rejects"]:
        print(f"{line(r)} | {r['rejected']['rationale']}", file=out)
    print(f"Jev keeps you would never send: {len(got['misses'])}", file=out)
    for r in got["misses"]:
        print(line(r), file=out)
    print(f"agreed: {got['agree_rejects']} rejected, {got['agree_keeps']} kept; {got['unsure']} unsure", file=out)
    for block, tally in sorted(got["blocks"].items(), key=lambda kv: (-kv[1]["wrong"], -kv[1]["right"], kv[0])):
        print(f"  {block}: {tally['right']} right, {tally['wrong']} wrong", file=out)
    return 0


NOT_READ = "kept, not the posting the test read (another database, or its link changed)"


def _jev_test_archive(data: dict, labels: dict, *, yes: bool, path: str | Path, out: TextIO) -> int:
    """Each row labelled never, and each Jev rejects that isn't labelled keep, archived under the write lock (issue
    530), only where the database's posting of that id has the row's link, so a test read from another database never
    archives a stranger; a database other than the one the test read is named first. Without --yes, the list alone,
    each row would be archived or why not; while any row is unlabelled, only your nevers and how many rows wait, with
    nothing of Jev's, not a name, a reason or a count, so a look mid-labelling keeps the rest blind."""
    unlabelled = sum(1 for r in data["rows"] if str(r["posting_id"]) not in labels)
    chosen = []
    for r in data["rows"]:
        label = labels.get(str(r["posting_id"]))
        if label == "never":
            chosen.append((r, "your label"))
        elif r.get("rejected") is not None and label != "keep":
            chosen.append((r, r["rejected"]["rationale"]))
    if not yes and unlabelled:
        chosen = [(r, why) for r, why in chosen if why == "your label"]   # Jev's part waits for the last label
    if (conn := _current(path, out)) is None:
        return 1
    here = Path(path).resolve()
    if data.get("db") and Path(data["db"]) != here:
        print(f"the test read {data['db']}; this is {here}: only a posting with the row's link is archived", file=out)
    done = 0
    try:
        _mark_keeps(conn, data, labels, yes=yes, out=out)
        for r, why in chosen:
            name = f"{r['company']} | {r['title']} | {r['location']}"
            row = conn.execute("SELECT url FROM posting WHERE id = ?", (r["posting_id"],)).fetchone()
            if row is None or row["url"] != r.get("url"):
                print(f"{NOT_READ}: {name}", file=out)
                continue
            if not yes:
                kept = _kept_why(conn, r["posting_id"])
                print(f"{'would be ' + kept if kept else 'would archive'}: {name} | {why}", file=out)
                continue
            what = _archive_rejected(conn, r["posting_id"])
            done += what == ARCHIVED
            print(f"{what}: {name} | {why}", file=out)
    finally:
        conn.close()
    if yes:
        print(f"{done} archived, {len(chosen) - done} kept, of {len(chosen)} listed", file=out)
        return 0
    if unlabelled:
        print(f"{unlabelled} row{'' if unlabelled == 1 else 's'} unlabelled: Jev's part of the list waits until you label "
              f"them all (python -m jobagent.cli jev-test label); with --yes now, his rejects among them are archived too, "
              f"by name", file=out)
    print(f"{len(chosen)} listed; nothing archived: run again with --yes", file=out)
    return 0


def _mark_keeps(conn: sqlite3.Connection, data: dict, labels: dict, *, yes: bool, out: TextIO) -> int:
    """Each row the user labelled keep marked kept (issue 537): `kept_at` set, the mark Bring back sets, so no Jev read
    and no company's pick archives it. Under the write lock, only where the database's posting of that id has the
    row's link, and never twice: a keep marked before is left. Without --yes, how many it would mark. Returns that
    count."""
    keeps = [r for r in data["rows"] if labels.get(str(r["posting_id"])) == "keep"]
    marked = before = 0
    with db.transaction(conn) if yes else contextlib.nullcontext():
        for r in keeps:
            row = conn.execute("SELECT url, kept_at FROM posting WHERE id = ?", (r["posting_id"],)).fetchone()
            if row is None or row["url"] != r.get("url"):
                print(f"not marked, {NOT_READ.removeprefix('kept, ')}: {r['company']} | {r['title']} | "
                      f"{r['location']}", file=out)
            elif row["kept_at"] is not None:
                before += 1
            else:
                if yes:
                    db.update(conn, "posting", r["posting_id"], {"kept_at": db.now(conn)})
                marked += 1
    print(f"{'marked' if yes else 'would mark'} {marked} of your {len(keeps)} keep{'' if len(keeps) == 1 else 's'} "
          f"kept, so no Jev read archives them; {before} marked before", file=out)
    return marked


KEPT_YOURS = "kept, yours (brought back by hand or labelled keep)"   # both set kept_at (issue 611)


def _kept_why(conn: sqlite3.Connection, posting_id: int) -> str | None:
    """Why Jev's archive keeps this posting, in the words it prints, or None when it may archive it: archived already,
    applied or with a sent application, overridden (db.overridden: an override skips all of gate 1's rules, rule 1, and
    every block is filed under one), brought back by hand or labelled keep in the blind test (kept_at, as a company's
    pick keeps it), or added by hand (source manual, issue 537)."""
    p = db.get(conn, "posting", posting_id)
    if p["archived_at"] is not None:
        return "kept, archived already"
    if p["state"] == "applied" or db.sent_application(conn, posting_id):
        return "kept, applied"
    if db.overridden(conn, posting_id):
        return "kept, overridden"
    if p["kept_at"] is not None:
        return KEPT_YOURS
    if p["source"] == roles.MANUAL:                  # yours: a company's pick never archives it either (issue 537)
        return "kept, added by hand"
    return None


def _archive_rejected(conn: sqlite3.Connection, posting_id: int) -> str:
    """Archive a posting Jev rejected, in one transaction (db.archive_posting, its pending jobs dismissed): never one
    `_kept_why` keeps, read again under the write lock. Returns ARCHIVED, or the words for why it was kept."""
    with db.transaction(conn):
        if (why := _kept_why(conn, posting_id)) is not None:
            return why
        db.archive_posting(conn, posting_id)
        return ARCHIVED


# ------------------------------------------------------------- the gate's blocks measured (§2.4, issues 602 and 1699)

JEV_REGRESSION_CAP = 0.50                            # dollars: jev-regression run refuses an estimate above it unless --cap says otherwise


def jev_regression_cmd(action: str, *, yes: bool = False, cap: float = JEV_REGRESSION_CAP, repeat: int = 1,
                       titles: bool = False, file: str | Path | None = None, path: str | Path | None = None,
                       out: TextIO | None = None) -> int:
    """cli jev-regression run|report (issue 602, §2.4, On by default). `run` measures Fable's first two bars for each
    block that reads the description: every regression case sent alone, `described` as the second call sends a
    posting's, each case with a position sent again embedded in Fable's filler, and each filler once without its
    excerpt as a control; one llm.decide call per case and repeat, the block alone asked. Fable's checks 1 to 4 on the
    assembly come first and refuse the whole run; then the estimate, and nothing sent without --yes or above --cap. Its
    calls are logged in --db's llm_call, with no job, as jev-test's are. `run --titles` sends the title rows instead,
    each as the first call sends a posting's, every block of that call asked, and prints each row's outcome beside the
    one Fable expects (issue 1699, §2.4, The title rows). `report` lists, from the newest jev-test file
    or --file, what bar 3 asks the user to read; it makes no call and opens no database."""
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    if action not in ("run", "report"):
        raise ValueError(f"jev-regression {action!r}: run or report")
    if action == "report" and titles:
        print("--titles goes with run: report lists what a jev-test file read in descriptions", file=out)
        return 1
    if action == "report":
        return _jev_regression_report(file, out)
    return _jev_regression_run(yes=yes, cap=cap, repeat=repeat, titles=titles, path=path, out=out)


def _jev_regression_requests(out: TextIO, titles: bool = False) -> tuple[list[str], list[dict]] | None:
    """(the blocks measured, the requests) once the registry and the assembly pass, else None after printing why. With
    `titles`, the first call's blocks and the title rows; else the description's blocks and their cases."""
    from jobagent import gate
    if found := gate.problems():
        print(f"{gate.PROMPT}.md breaks its grammar, so nothing is asked:", file=out)
        for line in found:
            print(f"  {line}", file=out)
        return None
    blocks = gate.calls()[0 if titles else 1]
    if not blocks:
        print(f"no block of {gate.PROMPT}.md reads the {'title' if titles else 'description'}: nothing to measure", file=out)
        return None
    try:
        regression, filler = gate.load_fixture(gate.REGRESSION), gate.load_fixture(gate.FILLER)
    except (OSError, ValueError) as e:
        print(f"the regression set can't be read ({type(e).__name__}: {e}), so nothing is sent", file=out)
        return None
    if not isinstance(regression, dict):
        print(f"{gate.REGRESSION.name} is no mapping of blocks to cases, so nothing is sent", file=out)
        return None
    if titles:
        if found := gate.title_problems(regression):
            print("the title rows are built wrong, so nothing is sent (a wrong row is never a Jev miss):", file=out)
            for line in found:
                print(f"  {line}", file=out)
            return None
        return blocks, gate.title_requests(regression)
    found = [f"block {b!r} has no case in {gate.REGRESSION.name}" for b in blocks if not regression.get(b)]
    found += [f"block {b!r}: case {c!r:.60} is not an id, an excerpt and an expected yes or no" for b in blocks
              for c in regression.get(b) or [] if not isinstance(c, dict) or not isinstance(c.get("id"), str)
              or not isinstance(c.get("excerpt"), str) or c.get("expected") not in ("yes", "no")]
    found += gate.filler_problems(regression, filler, blocks)
    if found:
        print("the regression set's build fails Fable's checks, so nothing is sent (a wrong build is never a Jev miss):",
              file=out)
        for line in found:
            print(f"  {line}", file=out)
        return None
    return blocks, gate.regression_requests(regression, filler, blocks)


def _jev_regression_run(*, yes: bool, cap: float, repeat: int, titles: bool, path: str | Path, out: TextIO) -> int:
    from jobagent import gate
    if cap <= 0 or repeat < 1:
        print("--cap must be above 0 and --repeat 1 or more", file=out)
        return 1
    if (got := _jev_regression_requests(out, titles)) is None:
        return 1
    blocks, requests = got
    pol, model = llm.policy(), llm.JEV_MODEL
    try:
        rate = llm.price(pol, model)["input"]
    except KeyError as e:
        print(f"{e.args[0]}: give Jev's price in the profile's prices: lines", file=out)
        return 1
    expected = worst = 0.0
    for r in requests:
        _, body = llm.decision_request(gate.PROMPT, model, r["state"], blocks if titles else [r["block"]])
        text = json.dumps(body, ensure_ascii=False, sort_keys=True)
        expected += len(text) / 4 * rate / 1_000_000 * repeat
        worst += len(text.encode()) * rate / 1_000_000 * repeat
    kinds = {k: sum(1 for r in requests if r["kind"] == k) for k in ("alone", "embedded", "control")}
    sending = f"each sent {repeat} time{'' if repeat == 1 else 's'}, one call each to Jev ({model})"
    if titles:
        due = {e: sum(1 for r in requests if r["expected"] == e) for e in gate.TITLE_EXPECTED}
        print(f"jev-regression: the title rows: {due['pass']} that pass, {due['skip']} still skipped, {due['report']} on "
              f"report; {sending}, the first call's {len(blocks)} blocks asked; {len(requests) * repeat} calls; no Claude "
              f"call", file=out)
    else:
        print(f"jev-regression: {', '.join(blocks)}: {kinds['alone']} cases alone, {kinds['embedded']} embedded in the "
              f"filler, {kinds['control']} filler{'' if kinds['control'] == 1 else 's'} without the excerpt as a control; "
              f"{sending}, the block alone asked; {len(requests) * repeat} calls; no Claude call", file=out)
    print(f"  estimate: about ${expected:.4f}, at most ${worst:.4f} (a token per byte); output is free", file=out)
    if expected > cap:
        print(f"the estimate, ${expected:.4f}, is above --cap ${cap:.2f}: nothing sent", file=out)
        return 1
    if yes and llm.REPLAY_DIR is None:
        try:
            llm.check_gateway_key()
        except ValueError as e:
            print(e, file=out)
            return 1
    if (conn := _current(path, out)) is None:
        return 1
    if _no_room(conn, worst, out):                   # the day's budget, read before the first call (issue 611)
        conn.close()
        return 1
    if not yes:
        print("nothing sent: run again with --yes to spend it", file=out)
        conn.close()
        return 0
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    GATE_DIR.mkdir(parents=True, exist_ok=True)
    written = GATE_DIR / f"{'titles' if titles else 'regression'}-{stamp}.json"
    hashes = {b["id"]: b["hash"] for b in gate.categories() if b["id"] in blocks}
    if titles:                                       # a title's state is short, and its outcome is read from it
        results = [{**r, "answers": [], "llm_call_ids": []} for r in requests]
    else:
        results = [{**{k: v for k, v in r.items() if k != "state"}, "values": [], "llm_call_ids": []} for r in requests]
    report = {"at": stamp, "model": model, "prompt": gate.PROMPT, "threshold": gate.FLOOR, "repeat": repeat,
              "db": str(Path(path).resolve()), "hashes": hashes, "cases": results}
    ids, code = [], 1
    try:
        for r, res in zip(requests, results):
            for _ in range(repeat):
                before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
                try:   # a failed call or a Ctrl-C stops the run there; what it has is kept
                    got = llm.decide(gate.PROMPT, conn=conn, job_id=None, model=model, state=r["state"],
                                     questions=blocks if titles else [r["block"]])
                    ids.append(got.llm_call_id)
                    if titles:
                        res["answers"].append(got.answers)
                    else:
                        res["values"].append(got.answers[r["block"]])
                    res["llm_call_ids"].append(got.llm_call_id)
                except (Exception, KeyboardInterrupt) as e:
                    ids += [i for (i,) in conn.execute(
                        "SELECT id FROM llm_call WHERE id > ? AND prompt = ? AND job_id IS NULL",
                        (before, gate.PROMPT)) if i not in ids]   # its own: a triage slot's has a job (#599, #611)
                    report["stopped"] = {"block": r["block"], "id": r["id"], "kind": r["kind"],
                                         "error": f"{type(e).__name__}: {e}"}
                    print(f"stopped at {r['block']} {r['id']} ({r['kind']}): {type(e).__name__}: {e}", file=out)
                    break
                if not titles:                       # the title rows are judged once, at the end
                    report["bars"] = gate.bars(results, repeat)
                _write_regression(written, report, None)   # each value on disk at once: a dropped session loses none
            if "stopped" in report:
                break
        else:
            code = 0
        spent = conn.execute(f"SELECT COALESCE(SUM(COALESCE(gateway_cost, cost, 0)), 0) FROM llm_call WHERE id IN "
                             f"({', '.join('?' * len(ids))})", ids).fetchone()[0] if ids else 0
    finally:
        conn.close()
    report["bars"] = gate.title_bars(results, repeat) if titles else gate.bars(results, repeat)
    _write_regression(written, report, spent)
    (_print_titles if titles else _print_regression)(report, out)
    print(f"{len(ids)} call{'' if len(ids) == 1 else 's'}, ${spent:.4f} spent; everything in {written}", file=out)
    return code


def _write_regression(written: Path, report: dict, spent) -> None:
    """The run's file, whole, through a temporary file and a rename, so a stop never leaves half of it."""
    tmp = written.with_name(written.name + ".tmp")
    tmp.write_text(json.dumps({**report, "spent": spent}, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, written)


def _print_regression(report: dict, out: TextIO) -> None:
    """Each case's id, expected answer and values; the long cases alone, embedded and as a control side by side; bar 1
    and bar 2 with the cases that fail them; the block's hash as measured (issue 602)."""
    from jobagent import gate
    said = lambda vs: " ".join(f"{v:.2f}" for v in vs) or "-"   # noqa: E731
    for block, bar in report["bars"].items():
        mine = [r for r in report["cases"] if r["block"] == block]
        width = max(len(r["id"]) for r in mine)
        print(f"\n{block}, measured with its hash {report['hashes'].get(block)}:", file=out)
        for r in (x for x in mine if x["kind"] == "alone"):
            print(f"  {r['id']:<{width}}  {r['expected']:<3}  {said(r['values'])}", file=out)
        long = [r["id"] for r in mine if r["kind"] == "embedded"]
        if long:
            print("  the long cases: alone, embedded, and the filler without the excerpt (the control):", file=out)
            by = {(r["id"], r["kind"]): r["values"] for r in mine}
            for i in long:
                print(f"  {i:<{width}}  alone {said(by[(i, 'alone')])}  embedded {said(by[(i, 'embedded')])}  "
                      f"control {said(by.get((i, 'control'), []))}", file=out)
        noes = sum(1 for r in mine if r["kind"] == "embedded" and r["expected"] == "no")
        embedded = (f"the {len(long) - noes} long cases embedded at {gate.FLOOR:.2f} or above"
                    + (f", the {noes} that {'is a no' if noes == 1 else 'are a no'} under it" if noes else ""))
        for name, words in (("bar_1", f"every yes at {gate.FLOOR:.2f} or above and every no under it"),
                            ("bar_2", embedded)):
            b = bar[name]
            tail = (f": {', '.join(b['fails'])}" if b["fails"] else
                    f": {len(b['missing'])} not measured" if b["missing"] else "")
            print(f"bar {name[-1]} ({words}): {b['result']}{tail}", file=out)
        controls = ", ".join(f"{i} {said(v)}" for i, v in bar["control"].items())
        if controls:
            print(f"control, beside bar 2 (expected {gate.CLEAR_NO:.2f} or under; no bar): {controls}", file=out)


def _print_titles(report: dict, out: TextIO) -> None:
    """Each title row's outcome on each repeat beside the one expected, with what was wrong; the report rows with every
    value above a clear no; the rows that lean; bar 1 (issue 1699, §2.4, The title rows). Every answer is in the file."""
    from jobagent import gate
    bar, rows = report["bars"], report["cases"]
    said = lambda o: (f"skip: {o['skip']} {o['value']:.2f}" if o["skip"] else   # noqa: E731
                      "pass" + (f", unsure: {', '.join(o['leans'])}" if o["leans"] else "") + (", description read" if o["read"] else ""))
    width = max(len(r["id"]) for r in rows)
    for expected, words in (("pass", "expected to pass"), ("skip", "expected to be skipped"),
                            ("report", "on report, nothing expected")):
        print(f"\n{words}:", file=out)
        for r in (x for x in rows if x["expected"] == expected):
            got = " | ".join(dict.fromkeys(said(o) for o in bar["outcomes"][r["id"]])) or "-"
            wrong = f"  WRONG: {'; '.join(bar['fails'][r['id']])}" if r["id"] in bar["fails"] else ""
            print(f"  {r['id']:<{width}}  {r['row']['title']}{'  (his)' if r['row'].get('must_hold') else ''}  {got}{wrong}",
                  file=out)
            if expected == "report" and r["answers"]:
                high = [b for b in r["answers"][0] if any(a[b] > gate.CLEAR_NO for a in r["answers"])]
                print("      " + ", ".join(f"{b} {' '.join(f'{a[b]:.2f}' for a in r['answers'])}" for b in high), file=out)
    print(f"\nunsure, which fails nothing: {len(bar['leans'])} of the rows expected to pass"
          + "".join(f"\n  {i}: {', '.join(blocks)}" for i, blocks in bar["leans"].items()), file=out)
    if bar["back"]:
        print(f"more than {gate.MOST_LEANS} rows are unsure: back to Fable: {', '.join(bar['back'])}", file=out)
    tail = (f": {', '.join(bar['fails'])}" if bar["fails"] else
            f": {len(bar['missing'])} not measured" if bar["missing"] else "")
    print(f"bar 1 (every row as written, on each repeat): {bar['result']}{tail}", file=out)


def _jev_regression_report(file: str | Path | None, out: TextIO) -> int:
    """Bar 3's list from a jev-test file (issue 602): the postings whose description read is valued 0.90 or above, the
    first 40, for the user to read; the count of those between 0.10 and 0.90 and their first 20; and the rows with no
    description read. No call, no database."""
    from jobagent import gate
    found = Path(file) if file else _latest_test()
    if found is None or not found.is_file():
        print("no test file: run `python -m jobagent.cli jev-test run` first", file=out)
        return 1
    try:
        data = json.loads(found.read_text(encoding="utf-8"))
        rows = data["rows"]
        if not isinstance(rows, list) or not all(isinstance(r, dict) and "posting_id" in r for r in rows):
            raise ValueError("its rows are not a test's rows")
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"{found} is no jev-test file ({type(e).__name__}: {e}); name one with --file", file=out)
        return 1
    blocks = gate.calls()[1]
    if not blocks:
        print(f"no block of {gate.PROMPT}.md reads the description: nothing to report", file=out)
        return 1
    got = gate.report_rows(rows, blocks)
    today = {b["id"]: b["hash"] for b in gate.categories()}
    print(f"jev-regression report: {found}, {got['rows']} rows", file=out)
    line = lambda r, v: f"  {v:.2f}  {r.get('company')} | {r.get('title')} | {r.get('url') or 'no link'}"   # noqa: E731
    for block, b in got["blocks"].items():
        then = (data.get("hashes") or {}).get(block)
        if then != today.get(block):
            print(f"{block}: the file was read with hash {then}, and the block's today is {today.get(block)}: its values "
                  f"measure the older wording", file=out)
        print(f"\n{block}: {b['read']} descriptions read; {b['high']} valued {gate.FLOOR:.2f} or above (bar 3: read "
              f"each, and say any it reads wrongly{'; the first ' + str(gate.TO_READ) if b['high'] > gate.TO_READ else ''}):",
              file=out)
        for r, v in b["to_read"]:
            print(line(r, v), file=out)
        print(f"{b['unclear']} valued between {gate.CLEAR_NO:.2f} and {gate.FLOOR:.2f}, the wordings Jev finds unclear"
              f"{'; the first ' + str(gate.UNCLEAR_SHOWN) if b['unclear'] > gate.UNCLEAR_SHOWN else ''}:", file=out)
        for r, v in b["unclear_shown"]:
            print(line(r, v), file=out)
    print(f"\n{got['first_rejected'] + got['empty']} rows had no description read: {got['first_rejected']} the first "
          f"call rejected, {got['empty']} with an empty description", file=out)
    return 0


# ------------------------------------------------------------- the description read measured (§2.4, issue 1700)

POSTING_READ_CAP = 0.50                              # dollars: posting-read run refuses an estimate above it unless --cap says otherwise
POSTING_READ_OUT = 300                               # a reply's tokens, about: Fable's cost of a read, DESIGN.md of Dec 24
POSTING_READ_MOST = 0.05                             # above this share of broken replies, quotes not found or bare answers, back to Fable
POSTING_READ_LOOK = 60                               # seconds between two looks at a --batch run's batch
POSTING_READ_MISSES = 15                             # looks in a row that failed before the run stops, its batch left to the next run
POSTING_READ_CASES = db.ROOT / "tests" / "fixtures" / "posting_read_cases.yaml"
POSTING_READ_SETS = {                                # a set of the cases file: (the part it asks for, its words, its bar, a wrong skip's name)
    "years": ("years", "the years, under a Senior title", "bar 4, step 1", "wrong skip"),
    "work": ("work", "a machine learning title that names no AI", "bar 5", "wrong classic"),
    "fact": ("fact", "an unsure title", "bar 6, unsure titles", "wrong skipping side"),
    "mts": ("fact", "a Member of Technical Staff title that names no work", "bar 6, Member of Technical Staff",
            "wrong skipping side"),
}


def posting_read_cmd(action: str, *, yes: bool = False, cap: float = POSTING_READ_CAP, repeat: int = 1,
                     batch: bool = False, file: str | Path | None = None, path: str | Path | None = None,
                     out: TextIO | None = None, api=None, sleep: Callable[[float], None] = time.sleep) -> int:
    """cli posting-read run|report (issue 1700, §2.4, The description read measured). `run` sends Fable's cases
    (tests/fixtures/posting_read_cases.yaml) to posting_read.md, each through posting_read.py's own fields, checks and
    comparison: the years cases alone, the long ones again embedded in their filler, and each filler alone as a control;
    the machine learning, unsure title and Member of Technical Staff cases once. The estimate first, at the read's own
    model's price, and nothing sent without --yes, above --cap or past the day's room; --repeat N reads each case N
    times, --batch sends each repeat as one batch at the Batches API's price. Every reply and its checked form goes to
    out/gate/posting-read-<stamp>.json as it comes, and a run stopped while a batch was out is gone on with by the next
    `run`: that batch is collected, never sent again, then the repeats left are sent (issue 1745). Its calls are logged
    in --db's llm_call, with no job; it reads and changes no posting and follows no switch. `report` reads the newest such file or --file, with no call and no
    database, and prints each skip's reason, quotes and Haiku's reasoning for the user to read. `api` and `sleep` are the tests'."""
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    if action not in ("run", "report"):
        raise ValueError(f"posting-read {action!r}: run or report")
    if action == "report":
        return _posting_read_report(file, out)
    return _posting_read_run(yes=yes, cap=cap, repeat=repeat, batch=batch, path=path, out=out, api=api, sleep=sleep)


def _posting_read_requests() -> list[dict]:
    """Every case of the cases file as the read takes it, in the file's order: {case: what the run's file keeps of it,
    posting, answers, unsure, reading, asked}. A case's `skips_at` is the answer that skips it, None for the years,
    whose skip is a number. Raises on a case built wrong: the filler failing Fable's checks 1 to 4 (gate.filler_problems)
    or Python asking for another part than its set's."""
    from jobagent import gate, posting_read as pr
    data, filler = gate.load_fixture(POSTING_READ_CASES), gate.load_fixture(gate.FILLER)
    long = [c for c in data["years"] if "filler" in c]
    found = gate.filler_problems({"years": [{**c, "position": True} for c in long]},
                                 {"parts": filler["parts"], "cases": [{**c["filler"], "id": c["id"]} for c in long]}, ["years"])
    if found:
        raise ValueError("; ".join(found))
    parts = {p["id"]: p["text"] for p in filler["parts"]}
    blocks = {b["id"]: b for b in gate.categories()}
    out = []

    def add(name: str, c: dict, text: str, answers: dict, *, title: str, kind: str = "alone", unsure: dict | None = None):
        reading = gate.reads(answers, gate.state({"title": title}, c.get("company") or data["mts_company"]))
        asked = pr.asked(answers, unsure, reading=reading)
        part, expected = POSTING_READ_SETS[name][0], c.get("expected")
        if asked != ([] if name in ("fact", "mts") and expected is None else [part]):
            raise ValueError(f"{name} case {c['id']!r}: Python asks for {', '.join(asked) or 'nothing'}")
        side = pr.question(answers, unsure, reading)
        out.append({"posting": {"title": title, "jd_text": text}, "answers": answers, "unsure": unsure,
                    "reading": reading, "asked": asked, "case": {
                        "set": name, "id": c["id"], "kind": kind, "title": title,
                        "expected": [expected] if isinstance(expected, str) else expected, "figure": c.get("figure"),
                        "skip": c["outcome"] == "skip", "skips_at": "classic" if name == "work" else side and side["answer"],
                        "asked": bool(asked), "answers": []}})

    for c in data["years"]:
        add("years", c, c["excerpt"], data["years_answers"], title=data["years_title"])
    for c in long:
        add("years", c, gate.assemble(c["filler"], parts, c["excerpt"]), data["years_answers"], title=data["years_title"],
            kind="embedded")
    for c in long:
        add("years", {**data["control"], "id": c["id"]}, gate.control(c["filler"], parts), data["years_answers"],
            title=data["years_title"], kind="control")
    for c in data["work"]:
        add("work", c, c["description"], data["work_answers"], title=data["work_title"])
    for c in data["fact"]:
        add("fact", c, c["description"], c["answers"], title=c["title"], unsure=blocks[c["block"]])
    for c in data["mts"]:
        add("mts", c, c["description"], data["mts_answers"], title=data["mts_title"])
    return out


def _posting_read_run(*, yes: bool, cap: float, repeat: int, batch: bool, path: str | Path, out: TextIO, api, sleep) -> int:
    from jobagent import gate, posting_read as pr
    if cap <= 0 or repeat < 1:
        print("--cap must be above 0 and --repeat 1 or more", file=out)
        return 1
    if found := gate.problems():
        print(f"{gate.PROMPT}.md breaks its grammar, so nothing is asked:", file=out)
        for line in found:
            print(f"  {line}", file=out)
        return 1
    try:
        requests = _posting_read_requests()
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"the cases can't be built ({type(e).__name__}: {e}), so nothing is sent (a wrong build is never Haiku's miss)",
              file=out)
        return 1
    pol = llm.policy()
    if not _posting_read_ready(pol, out):
        return 1
    model = pol["models"][pr.PROMPT]
    phash = llm.prompt_hash(llm.load(pr.PROMPT)[0])
    left, cut = repeat, None
    written, report = _posting_read_waiting() or (None, None)
    if report is not None:                           # a batch sent by a stopped run and paid for: its run is gone on with
        bare = lambda cases: [json.loads(json.dumps({k: v for k, v in c.items() if k not in ("answers", "failed")}))   # noqa: E731
                              for c in cases]
        repeat, batch, waiting = report["repeat"], True, report["uncollected"]["api_id"]
        left = repeat - len(report["batches"])
        if (report["prompt_hash"], report["model"], bare(report["cases"])) == (phash, model, bare(r["case"] for r in requests)):
            for r, c in zip(requests, report["cases"]):
                r["case"] = c
        elif left:
            left, cut = 0, f"after batch {waiting}: the cases, the prompt or the model changed since, so the repeats left are not sent"
        print(f"{written} has batch {waiting}, sent before and paid for: this run goes on with it, its answers collected and "
              f"never asked again, and {left} of its {repeat} repeats left to send (to start over without it, move the file away)",
              file=out)
    asked = [r for r in requests if r["asked"]]
    expected, worst = (left * d for d in _posting_read_estimate(asked, pol, batch))
    kinds = {k: sum(1 for r in asked if r["case"]["set"] == "years" and r["case"]["kind"] == k)
             for k in ("alone", "embedded", "control")}
    count = {s: sum(1 for r in asked if r["case"]["set"] == s) for s in POSTING_READ_SETS}
    silent = [r["case"]["id"] for r in requests if not r["asked"]]
    print(f"posting-read: {kinds['alone']} years cases alone, {kinds['embedded']} embedded in the filler, {kinds['control']} "
          f"fillers alone as a control; {count['work']} machine learning, {count['fact']} unsure titles, {count['mts']} "
          f"Member of Technical Staff; each read {repeat} time{'' if repeat == 1 else 's'} by {model}"
          f"{', each repeat one batch' if batch else ''}; {len(asked) * left} calls", file=out)
    print(f"  Python asks nothing for {', '.join(silent)}, as expected: not sent", file=out)
    print(f"  estimate: about ${expected:.4f}, at most ${worst:.4f}{', at the batch price' if batch else ''}", file=out)
    if expected > cap:
        print(f"the estimate, ${expected:.4f}, is above --cap ${cap:.2f}: nothing sent", file=out)
        return 1
    if yes and api is None and llm.REPLAY_DIR is None:
        try:
            llm.check_key()
        except ValueError as e:
            print(e, file=out)
            return 1
    if (conn := _current(path, out, patient=True)) is None:   # the workers write to it too: a paid reply's row waits (issue 1745)
        return 1
    if left and _no_room(conn, worst, out):          # the day's budget, read before the first call (issue 611)
        conn.close()
        return 1
    if not yes:
        print("nothing sent: run again with --yes to spend it", file=out)
        conn.close()
        return 0
    turns = left
    if report is None:
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        GATE_DIR.mkdir(parents=True, exist_ok=True)
        written = GATE_DIR / f"posting-read-{stamp}.json"
        report = {"at": stamp, "model": model, "prompt": pr.PROMPT, "prompt_hash": phash, "repeat": repeat,
                  "batch": batch, "db": str(Path(path).resolve()), "cases": [r["case"] for r in requests]}
    else:
        turns = left + 1                             # the first turn collects the batch that waits
        for key in ("spent", "stopped"):
            report.pop(key, None)
    first = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
    run = {"conn": conn, "pol": pol, "cap": cap, "first": first, "report": report, "written": written, "out": out}
    try:
        with llm.keeping(written.with_name(f"{written.stem}-replies")):   # each raw, so a broken one can be read too
            for turn in range(turns):
                why = (_posting_read_batch(run, asked, api, sleep) if batch else _posting_read_pass(run, asked))
                if why is None and turn == turns - 1:
                    why = cut
                if why is not None:
                    report["stopped"] = why
                    print(f"stopped {why}", file=out)
                    break
        calls, spent = _posting_read_spent(conn, first)
        ids = [b["api_id"] for b in report.get("batches", [])]   # its batches' rows as they are now: a collection that is
        whole = conn.execute(f"""SELECT COALESCE(SUM(c.cost), 0) FROM llm_call c JOIN batch b ON b.id = c.batch_id
                                 WHERE b.api_id IN ({', '.join('?' * len(ids))})""",   # taken again writes them anew (issue 2227)
                             ids).fetchone()[0] if batch else spent
    finally:
        conn.close()
    _write_regression(written, report, whole)
    _print_posting_read(report, out)
    if "requests" in report.get("uncollected", {}):  # without them it can't be collected, as `stopped` says
        print(f"batch {report['uncollected']['api_id']} is paid for: run `python -m jobagent.cli posting-read run --batch --yes` "
              f"again, which collects it and sends it no second time", file=out)
    print(f"{calls} call{'' if calls == 1 else 's'}, ${spent:.4f} spent; everything in {written}; each skip's quotes and "
          f"reasoning: python -m jobagent.cli posting-read report", file=out)
    return 1 if "stopped" in report or any(c.get("failed") for c in report["cases"]) else 0


def _posting_read_waiting() -> tuple[Path, dict] | None:
    """The newest posting-read file whose batch was sent and not collected, and what it holds; None when no run waits."""
    for file in sorted(GATE_DIR.glob("posting-read-*.json"), reverse=True):
        with contextlib.suppress(OSError, ValueError):
            if isinstance(kept := json.loads(file.read_text(encoding="utf-8")), dict) and "uncollected" in kept:
                return file, kept
    return None


def _posting_read_ready(pol: dict, out: TextIO) -> bool:
    """Whether the profile gives the description read its model, its max_tokens and its price; prints what it lacks."""
    from jobagent import posting_read as pr
    if missing := [f"{key}.{pr.PROMPT}" for key in ("models", "max_tokens") if pr.PROMPT not in (pol.get(key) or {})]:
        print(f"the profile lacks {', '.join(missing)}: give the description read its lines under policy:", file=out)
        return False
    try:
        llm.price(pol, pol["models"][pr.PROMPT])
    except KeyError as e:
        print(f"{e.args[0]}: give its price in the profile's prices: lines", file=out)
        return False
    return True


def _posting_read_estimate(asked: list[dict], pol: dict, batch: bool) -> tuple[float, float]:
    """(about, at most) in dollars for one read of each request, a --batch at the Batches API's price: characters over
    four and POSTING_READ_OUT tokens of reply; a token per byte and max_tokens."""
    from jobagent import posting_read as pr
    rate, most_out, body = llm.price(pol, pol["models"][pr.PROMPT]), pol["max_tokens"][pr.PROMPT], llm.load(pr.PROMPT)[1]
    factor = (llm.BATCH_PRICE_FACTOR if batch else 1.0) / 1_000_000
    filled = ["".join(llm.fill(body, _posting_read_fields(r))) for r in asked]
    return (sum(len(f) / 4 * rate["input"] + POSTING_READ_OUT * rate["output"] for f in filled) * factor,
            sum(len(f.encode()) * rate["input"] + most_out * rate["output"] for f in filled) * factor)


def _posting_read_fields(r: dict) -> dict:
    from jobagent import posting_read as pr
    return pr.fields(r["posting"], r["unsure"], reading=r["reading"])


def _posting_read_spent(conn: sqlite3.Connection, first: int) -> tuple[int, float]:
    """(the run's calls, their dollars): the read's rows with no job since `first`; a triage slot's has a job (#611)."""
    from jobagent import posting_read as pr
    return tuple(conn.execute("SELECT COUNT(*), COALESCE(SUM(cost), 0) FROM llm_call WHERE id > ? AND prompt = ? AND job_id IS NULL",
                              (first, pr.PROMPT)).fetchone())


def _posting_read_one(run: dict, r: dict, *, daily: bool = True) -> None:
    """One case read once through llm.call, its reply checked and compared as a triage would, and kept on the case.
    `daily` False asks no room in the day's budget, for a reply that is paid for already. A
    reply that came back and can't be read, cut off, refused, no JSON or not the shape, is kept as `broken`; anything
    else, a call that got no reply, raises."""
    from jobagent import gate, posting_read as pr
    from pydantic import ValidationError
    try:
        got = llm.call(pr.PROMPT, conn=run["conn"], job_id=None, reply=pr.PostingRead, daily_ceiling=daily, **_posting_read_fields(r))
    except (llm.InvalidReply, ValidationError, jobs.NeedsInput) as e:
        if isinstance(e, jobs.NeedsInput) and "llm_call_id" not in (e.detail or {}):
            raise                                    # parked before it was sent: no reply to judge
        r["case"]["answers"].append({"broken": f"{type(e).__name__}: {e}"})
        return
    checked = pr.verified(got.fields, gate.described(r["posting"]["jd_text"])[0])
    skip = pr.compare(checked, r["answers"], r["unsure"], reading=r["reading"])
    r["case"]["answers"].append({
        "broken": None, "reply": got.fields, "checked": checked, "llm_call_id": got.llm_call_id, "skip": skip,
        "figure": pr.figure(checked["years"]["entries"]) if checked["years"]["sound"] else None,
        "said": pr.said(skip) if skip else None})


def _posting_read_pass(run: dict, asked: list[dict]) -> str | None:
    """Each case read once, one call after another; why it stopped, or None. A failed call or a Ctrl-C stops the run
    there, as does a run that has spent its cap; what it has is kept."""
    for r in asked:
        at = f"at {r['case']['set']} {r['case']['id']} ({r['case']['kind']})"
        if (spent := _posting_read_spent(run["conn"], run["first"])[1]) >= run["cap"]:
            return f"{at}: ${spent:.4f} spent, the --cap"
        try:
            _posting_read_one(run, r)
        except (Exception, KeyboardInterrupt) as e:
            return f"{at}: {type(e).__name__}: {e}"
        _write_regression(run["written"], run["report"], None)   # each reply on disk at once: a dropped session loses none
    return None


def _posting_read_batch(run: dict, asked: list[dict], api, sleep) -> str | None:
    """Each case read once, all in one batch at the Batches API's price (llm.bench_batched); why it stopped, or None. As
    soon as it is sent the run's file has it under `uncollected`: its id, each request as sent and what each reply is
    judged by. A run that finds one there collects it and sends none, `asked` not read: it is paid for already
    (issues 1701, 1745). Two cases with one text (two fillers are the same without their excerpt) are one request, and
    share its answer."""
    from jobagent import posting_read as pr
    conn, report = run["conn"], run["report"]
    if "uncollected" in report:
        return _posting_read_collect(run, api, sleep)
    if (spent := _posting_read_spent(conn, run["first"])[1]) >= run["cap"]:
        return f"before the next batch: ${spent:.4f} spent, the --cap"
    place, reads = {id(c): n for n, c in enumerate(report["cases"])}, []
    with llm.bench_batched((pr.PROMPT,)) as held:
        try:
            for r in asked:
                try:
                    _posting_read_one(run, r)
                except llm.BenchPending as e:
                    reads.append({"custom_id": e.key, "case": place[id(r["case"])],
                                  **{k: r[k] for k in ("posting", "answers", "unsure", "reading")}})
            requests = [{"custom_id": k, "params": p["params"]} for k, p in held["pending"].items()]
            made = (api or llm.client()).messages.batches.create(requests=requests)
        except (Exception, KeyboardInterrupt) as e:
            return f"before its batch was sent: {type(e).__name__}: {e}"
        print(f"  batch {made.id} sent: {len(requests)} requests", file=run["out"], flush=True)
        sent = {"api_id": made.id, "size": len(requests), "sent_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        report.setdefault("batches", []).append(sent)
        report["uncollected"] = {**sent, "reads": reads,
                                 "requests": [{**q, "row": held["pending"][q["custom_id"]]["row"]} for q in requests]}
        _write_regression(run["written"], report, None)
    return _posting_read_collect(run, api, sleep)


def _posting_read_collect(run: dict, api, sleep) -> str | None:
    """The batch under the file's `uncollected` waited for and its answers kept, read against the requests as they were
    sent, whatever a description or the profile says since (issue 1745); why it stopped, or None. A look that fails is
    taken again, POSTING_READ_MISSES in a row, but a 4xx other than 408 and 429 stops it at once (issue 2227). The `batch` row is written once it has ended, with no night: the live
    worker looks at every batch still open in its database and would cancel this one as its own. That row and every
    reply's are one transaction, and those of a collection that stopped after it are written anew, so no reply counts
    twice. The cases get their answers, and the file loses `uncollected`, only when all are read: a stop before that
    leaves the batch to the next run. A request the batch didn't answer is kept as `failed` on its case."""
    from jobagent import posting_read as pr
    conn, report = run["conn"], run["report"]
    sent, results, missed = report["uncollected"], None, 0
    at = sent["api_id"]
    if "requests" not in sent:                       # sent by the code before issue 1745, which kept only its id
        return (f"at batch {at}, which can't be collected: {run['written']} doesn't hold the requests it was sent with; to go on "
                f"without it, delete `uncollected` from that file")
    try:
        batches = (api or llm.client()).messages.batches
        while results is None:
            try:
                if batches.retrieve(at).processing_status == "ended":
                    results = list(batches.results(at))
                else:
                    missed = 0
            except Exception as e:
                missed, status = missed + 1, getattr(e, "status_code", None) or 0
                if missed >= POSTING_READ_MISSES or (400 <= status < 500 and status not in (408, 429)):
                    raise                            # a refused key or a batch that is gone: no other look mends it
            if results is None:
                sleep(POSTING_READ_LOOK)
    except (Exception, KeyboardInterrupt) as e:
        return f"waiting for batch {at}, which may still be billed: {type(e).__name__}: {e}"
    read = []                                        # (its case, its answers, why it has none)
    with llm.bench_batched((pr.PROMPT,)) as held:
        for q in sent["requests"]:
            texts = [b["text"] for b in q["params"]["messages"][0]["content"]]
            held["pending"][q["custom_id"]] = {**q, "filled": f"{llm.CACHE_MARK}\n".join(texts)}
        try:
            with db.transaction(conn):
                if (row := conn.execute("SELECT id FROM batch WHERE api_id = ?", (at,)).fetchone()) is not None:
                    row = row[0]
                    conn.execute("DELETE FROM llm_call WHERE batch_id = ?", (row,))
                else:
                    row = db.insert(conn, "batch", {
                        **{k: sent[k] for k in ("api_id", "size", "sent_at")}, "night_of": "", "state": "ended",
                        "ended_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
                for entry in results:
                    if entry.custom_id in held["pending"]:
                        llm.bench_result(conn, run["pol"], entry.custom_id, row, entry.result)
            for r in sent["reads"]:
                answer = held["answers"].setdefault(r["custom_id"], {"failed": "unanswered"})
                one, why = {**r, "case": {"answers": []}}, None
                try:
                    try:
                        _posting_read_one(run, one, daily=False)
                    except llm.BenchPending as e:    # the profile's settings changed since: the same read under another key
                        held["answers"][e.key] = answer
                        _posting_read_one(run, one, daily=False)
                except llm.BenchBatchFailed as e:
                    why = e.reason
                read.append((report["cases"][r["case"]], one["case"]["answers"], why))
        except (Exception, KeyboardInterrupt) as e:
            return f"keeping the answers of batch {at}, which the next run collects again: {type(e).__name__}: {e}"
    for case, answers, why in read:
        case["answers"] += answers
        if why is not None:
            case.setdefault("failed", []).append(why)
    del report["uncollected"]
    _write_regression(run["written"], report, None)
    failed = sum(1 for _, _, why in read if why is not None)
    return f"after batch {at}: {failed} of its requests got no answer" if failed else None


def _posting_read_judged(report: dict) -> dict:
    """A run's file judged from its replies: per set, {result, wrong: {id: [what]}, missed, differs, missing: [ids]}, and
    `shares`. Haiku's named answer is what is judged. `wrong` is the skipping answer where the posting should go to
    triage (for the years, a skip Python made), `missed` a case that should be skipped and isn't, `differs` any other
    answer than the expected one, which fails nothing: a figure that is off under a right outcome, `other` for `both`. A
    set fails on a wrong one and, but for the years, whose misses are only counted (TEST.md, bars 4 to 6), on a missed
    one."""
    sets = {s: {"wrong": {}, "missed": {}, "differs": {}, "missing": []} for s in POSTING_READ_SETS}
    for c in (x for x in report["cases"] if x["asked"]):
        got = sets[c["set"]]
        name = c["id"] if c["kind"] == "alone" else f"{c['id']} ({c['kind']})"
        for a in c["answers"]:
            said = "a broken reply" if a["broken"] else _posting_read_said(c, a)
            if c["set"] == "years":
                wrong, right = bool(a.get("skip")) and not c["skip"], a["broken"] or a["figure"] == c["figure"]
            else:
                answer = None if a["broken"] else _posting_read_answer(c, a)
                wrong, right = answer is not None and answer == c["skips_at"] and not c["skip"], a["broken"] or answer in c["expected"]
            kind = "wrong" if wrong else "missed" if c["skip"] and not a.get("skip") else None if right else "differs"
            if kind and said not in got[kind].setdefault(name, []):
                got[kind][name].append(said)
        if len(c["answers"]) < report["repeat"]:
            got["missing"].append(name)
    for s, got in sets.items():
        got["result"] = ("fails" if got["wrong"] or (got["missed"] and s != "years") else
                         "incomplete" if got["missing"] else "passes")
    return {"sets": sets, "shares": _posting_read_shares([a for c in report["cases"] for a in c["answers"]])}


def _posting_read_shares(replies: list[dict]) -> dict:
    """[how many, of how many] replies are broken, quotes are not found in the text, and named answers have no quote."""
    whole = [a for a in replies if not a["broken"]]
    quotes = [q["found"] for a in whole for p in ("years", "work", "fact")
              for q in a["checked"][p]["entries" if p == "years" else "quotes"]]
    named = [bool(a["checked"][p]["quotes"]) for a in whole for p, key in (("work", "mainly"), ("fact", "side"))
             if a["checked"][p][key] not in (None, "unclear")]     # `unclear` is what the prompt asks for with no quote
    return {"broken": [len(replies) - len(whole), len(replies)], "not_found": [quotes.count(False), len(quotes)],
            "bare": [named.count(False), len(named)]}


def _posting_read_answer(case: dict, answer: dict) -> str | None:
    """Haiku's named answer on the part the case asks for: work.mainly or fact.side."""
    return answer["checked"]["work"]["mainly"] if case["set"] == "work" else answer["checked"]["fact"]["side"]


def _posting_read_said(case: dict, answer: dict) -> str:
    """One reply in words: the figure or the named answer, and what Python made of it."""
    checked = answer["checked"][POSTING_READ_SETS[case["set"]][0]]
    if case["set"] == "years":
        what = "none" if answer["figure"] is None else str(answer["figure"])
        why = "" if checked["sound"] else ", an entry not verified"
    else:
        what = _posting_read_answer(case, answer) or "no answer"
        why = "" if checked["sound"] else ", a quote not found" if checked["quotes"] else ", no quote"
    return f"{what}{why}, {'skip' if answer['skip'] else 'triage'}"


def _print_posting_read(report: dict, out: TextIO) -> None:
    """Each case's answers beside the expected one, by set, a wrong skip in capitals and any other difference in words;
    each set's bar; and the three shares, with the 5% past which the prompt goes back."""
    judged = _posting_read_judged(report)
    for s, (_, words, bar, wrong) in POSTING_READ_SETS.items():
        got, mine = judged["sets"][s], [c for c in report["cases"] if c["set"] == s]
        width = max((len(c["id"]) for c in mine), default=0)
        print(f"\n{words}:", file=out)
        for c in mine:
            name = c["id"] if c["kind"] == "alone" else f"{c['id']} ({c['kind']})"
            if not c["asked"]:
                print(f"  {c['id']:<{width}}  not asked, triage", file=out)
                continue
            figure = "none" if c["figure"] is None else c["figure"]
            due = f"{figure if s == 'years' else ' or '.join(c['expected'])}, {'skip' if c['skip'] else 'triage'}"
            said = " | ".join(dict.fromkeys("a broken reply" if a["broken"] else _posting_read_said(c, a) for a in c["answers"]))
            mark = (f"  {wrong.upper()}" if name in got["wrong"] else "  missed" if name in got["missed"] else
                    "  differs" if name in got["differs"] else "")
            kind = "" if c["kind"] == "alone" else f" ({c['kind']})"
            print(f"  {c['id']:<{width}}{kind}  expected {due}; read {said or '-'}{mark}", file=out)
        listed = lambda k: ", ".join(got[k]) or "none"   # noqa: E731
        print(f"{bar}: {got['result']}; {wrong}: {listed('wrong')}; should be skipped and isn't: {listed('missed')}"
              f"{' (counted, no bar)' if s == 'years' else ''}; another difference, which fails nothing: {listed('differs')}"
              + (f"; {len(got['missing'])} not measured on every repeat" if got["missing"] else ""), file=out)
    print("", file=out)
    _print_shares(judged["shares"], out)


def _print_shares(shares: dict, out: TextIO) -> None:
    """The three shares of a Haiku run, each past 5% saying that the prompt goes back."""
    for key, words in (("broken", "broken replies"), ("not_found", "quotes not found in the text"),
                       ("bare", "answers with no quote behind them, `unclear` left out")):
        n, of = shares[key]
        share = n / of if of else 0.0
        high = f": above {POSTING_READ_MOST:.0%}, the prompt goes back before anything ships" if share > POSTING_READ_MOST else ""
        print(f"{words}: {n} of {of} ({share:.1%}){high}", file=out)


def _posting_read_report(file: str | Path | None, out: TextIO) -> int:
    """The newest posting-read file, or --file, judged again and its skips printed whole (issue 1700): each skip's reason
    in posting_read.said's words, every quote behind it and Haiku's reasoning, one that is wrong marked. No call, no
    database."""
    from jobagent import posting_read as pr
    found = Path(file) if file else next(iter(sorted(GATE_DIR.glob("posting-read-*.json"), reverse=True)), None)
    if found is None or not found.is_file():
        print("no posting-read file: run `python -m jobagent.cli posting-read run --yes` first", file=out)
        return 1
    try:
        report = json.loads(found.read_text(encoding="utf-8"))
        if report["prompt"] != pr.PROMPT or not isinstance(report["repeat"], int):
            raise ValueError("it is another prompt's")
        judged = _posting_read_judged(report)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"{found} is no posting-read file ({type(e).__name__}: {e}); name one with --file", file=out)
        return 1
    print(f"posting-read report: {found}, {report['model']}, each case read {report['repeat']} time"
          f"{'' if report['repeat'] == 1 else 's'}", file=out)
    if report["prompt_hash"] != (today := llm.prompt_hash(llm.load(pr.PROMPT)[0])):
        print(f"read with {pr.PROMPT}.md at hash {report['prompt_hash']}, and today's is {today}: these answers measure the "
              f"older wording", file=out)
    if "stopped" in report:
        print(f"the run stopped {report['stopped']}", file=out)
    _print_posting_read(report, out)
    skips = [(c, n, a) for c in report["cases"] for n, a in enumerate(c["answers"], 1) if a.get("skip")]
    print(f"\n{len(skips)} skip{'' if len(skips) == 1 else 's'} to read:", file=out)
    for c, n, a in skips:
        name = c["id"] if c["kind"] == "alone" else f"{c['id']} ({c['kind']})"
        wrong = f"  {POSTING_READ_SETS[c['set']][3].upper()}" if name in judged["sets"][c["set"]]["wrong"] else ""
        print(f"\n{name}{f', repeat {n}' if report['repeat'] > 1 else ''}: {c['title']}{wrong}\n  {a['said']}", file=out)
        for q in a["skip"]["quotes"]:
            print(f'    "{q}"', file=out)
        print(f"  Haiku's reasoning: {a['skip']['reasoning'] or 'none asked for the years'}", file=out)
    return 0


# ------------------------------------------------------------- the replay by name (§2.4, issue 1701)

REPLAY_CAPS = {"titles": 2.60, "years": 0.20, "unsure": 0.04}   # dollars: the caps of Fable's TEST.md, runs 4 to 6
REPLAY_DAYS = 60
REPLAY_YEARS = 500                                   # years: the newest Senior postings read
REPLAY_UNSURE = 150                                  # unsure: the newest unsure ones read
REPLAY_PAUSES = (5, 20, 60)                          # seconds before each further try of a Jev call that got no answer
REPLAY_FAILED = 3                                    # calls in a row with no answer, each after its tries, that stop a run
REPLAY_COUNT = 300                                   # a run of Jev calls prints how far it is after this many
REPLAY_READ = {"years": 60, "unsure": 40}            # how many skips the user reads before `decide` (TEST.md, bars 4 and 6)


def jev_replay_cmd(action: str, *, yes: bool = False, cap: float | None = None, days: int | None = None,
                   limit: int | None = None, new: bool = False, replay: str | Path | None = None,
                   path: str | Path | None = None, out: TextIO | None = None, api=None,
                   sleep: Callable[[float], None] = time.sleep) -> int:
    """cli jev-replay titles|years|unsure|report (issue 1701, §2.4, The replay by name). `titles` lists the postings of
    calibrate.replay_postings from a `.backup` copy of --db and sends one first Jev call for each company and title;
    `years` reads the 500 newest Senior ones' descriptions by both arms, Jev's description call and Haiku's read; `unsure`
    reads up to 150 unsure ones by Haiku, both in a batch. Each prints its estimate and sends nothing without --yes, above
    --cap or past the day's room; its calls are logged in --db's llm_call, with no job. Everything is in one folder,
    out/gate/replay-<stamp>/, each answer on disk as it comes, and a command goes on with the newest folder (or --replay)
    where it stopped, never asking again what is answered; `titles --new` starts another. `report`, no call and no
    database, writes the lists by name. No posting is changed, and no switch is followed. `api` and `sleep` are the tests'."""
    from jobagent import gate
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    if action not in (*REPLAY_CAPS, "report"):
        raise ValueError(f"jev-replay {action!r}: titles, years, unsure or report")
    cap = REPLAY_CAPS.get(action) if cap is None else cap
    if any(n is not None and n <= 0 for n in (cap, days, limit)):
        print("--cap, --days and --limit must be above 0", file=out)
        return 1
    if action != "titles" and (new or days or limit):
        print("--new, --days and --limit go with titles", file=out)
        return 1
    folder = Path(replay) if replay else None if new else next(iter(sorted(
        (p.parent for p in GATE_DIR.glob("replay-*/replay.json")), reverse=True)), None)
    try:
        kept = _replay_load(folder) if folder else None
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"{folder} is no replay's folder ({type(e).__name__}: {e}); name one with --replay", file=out)
        return 1
    if action == "report":
        if kept is None:
            print("no replay yet: run `python -m jobagent.cli jev-replay titles --yes` first", file=out)
            return 1
        return _replay_report(kept, out)
    if found := gate.problems():
        print(f"{gate.PROMPT}.md breaks its grammar, so nothing is asked:", file=out)
        for line in found:
            print(f"  {line}", file=out)
        return 1
    if kept is not None and (kept["head"]["hashes"] != _replay_hashes() or kept["head"]["model"] != llm.JEV_MODEL):
        print(f"{folder} was asked with other wordings of {gate.PROMPT}.md, or another Jev: start again with `jev-replay "
              f"titles --new`", file=out)
        return 1
    run = {"action": action, "yes": yes, "cap": cap, "path": path, "out": out, "api": api, "sleep": sleep}
    if action == "titles":
        return _replay_titles(run, kept, days, limit)
    return _replay_descriptions(run, kept)


def _replay_hashes() -> dict:
    from jobagent import gate
    return {b["id"]: b["hash"] for b in gate.categories()}


def _replay_key(p: dict) -> tuple[str, str]:
    """What one title request answers for: the company and the title as Jev reads them."""
    return p["company"], p["title"]


def _replay_load(folder: Path) -> dict:
    """A replay's folder read: `head` (replay.json, its postings frozen when it started), `titles` {(company, title): its
    line}, `jev` {posting id: the description call's line}, `haiku` {posting id: its one kept reply} and `files`, the two
    Haiku runs' own. A line a dropped session cut short is not read."""
    def lines(name: str) -> list[dict]:
        got = []
        for text in (folder / name).read_text(encoding="utf-8").splitlines() if (folder / name).is_file() else ():
            with contextlib.suppress(json.JSONDecodeError):
                got.append(json.loads(text))
        return got

    head = json.loads((folder / "replay.json").read_text(encoding="utf-8"))
    files = {name: json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
             for name in ("years", "unsure") if (folder / f"{name}.json").is_file()}
    return {"folder": folder, "head": {k: v for k, v in head.items() if k != "postings"}, "postings": head["postings"],
            "titles": {(r["company"], r["title"]): r for r in lines("titles.jsonl")},
            "jev": {r["posting_id"]: r for r in lines("years-jev.jsonl")}, "files": files,
            "haiku": {c["posting_id"]: c["answers"][0] for f in files.values() for c in f["cases"] if c["answers"]}}


def _replay_append(file: Path, line: dict) -> None:
    """One answer on disk at once, on its own line, after a line a dropped session cut short too."""
    with open(file, "ab+") as f:
        if f.tell():
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                f.write(b"\n")
        f.write(json.dumps(line, ensure_ascii=False).encode() + b"\n")


@contextlib.contextmanager
def _replay_copy(path: str | Path):
    """A connection to a `sqlite3 .backup` copy of the database, gone at the end: the postings are read from it alone."""
    with tempfile.TemporaryDirectory(prefix="jobagent-replay-") as folder:
        with contextlib.closing(db.read_only(path)) as source, \
                contextlib.closing(sqlite3.connect(Path(folder) / "copy.db")) as copy:
            source.backup(copy)
            copy.row_factory = sqlite3.Row
            yield copy


def _replay_answers(p: dict, asked: dict, blocks: list[dict]) -> dict:
    """The title answers as they hold for one posting: all of them, but a location block's when the request named another
    location than the posting's, so nothing is read from a place it isn't in."""
    from jobagent import gate
    if gate.state(p, p["company"])["location"] == asked["location"]:
        return asked["answers"]
    placed = {b["id"] for b in blocks if gate.field(b) == "location"}
    return {k: v for k, v in asked["answers"].items() if k not in placed}


def _replay_rows(kept: dict) -> list[dict]:
    """Every posting whose title is answered, with what the new read makes of it (calibrate.replay_now) and `must_hold`."""
    from jobagent import gate
    blocks, must = gate.categories(), calibrate.must_hold(gate.load_fixture(gate.REGRESSION)[gate.TITLES])
    rows = []
    for p in kept["postings"]:
        if (asked := kept["titles"].get(_replay_key(p))) is None:
            continue
        answers, jev = _replay_answers(p, asked, blocks), kept["jev"].get(p["id"])
        rows.append({**p, "answers": answers, "must_hold": calibrate.holds(p, must),
                     "now": calibrate.replay_now(p, answers, blocks, jev=jev and jev["answers"], haiku=kept["haiku"].get(p["id"]))})
    return rows


def _replay_go(run: dict, expected: float, worst: float) -> sqlite3.Connection | None:
    """The estimate printed, then the open database when the run may spend it: under --cap, room for it in the day's
    budget, --yes, and both keys it needs. None, after saying why, when nothing is to be sent. The room is asked for the
    expected cost and not the most, a token a byte: each call checks the budget again, and a run it stops goes on later."""
    from jobagent import refresh
    out = run["out"]
    print(f"  estimate: about ${expected:.4f}, at most ${worst:.4f}", file=out)
    if expected > run["cap"]:
        print(f"the estimate, ${expected:.4f}, is above --cap ${run['cap']:.2f}: nothing sent"
              + (" (--limit N asks the N newest, and the next run goes on from there)" if run["action"] == "titles" else ""),
              file=out)
        run["code"] = 1
        return None
    run["code"] = 1
    if run["yes"] and llm.REPLAY_DIR is None:
        try:
            if run["jev"]:
                llm.check_gateway_key()
            if run["haiku"] and run["api"] is None:
                llm.check_key()
        except ValueError as e:
            print(e, file=out)
            return None
    if (conn := _current(run["path"], out, patient=True)) is None:   # the workers write to it too (issue 1745)
        return None
    if expected > 0 and (why := refresh.budget_refusal(conn, expected, bound="about")) is not None:
        print(f"{why}. Nothing sent.", file=out)
    elif not run["yes"]:
        print("nothing sent: run again with --yes to spend it", file=out)
        run["code"] = 0
    else:
        return conn
    conn.close()
    return None


def _replay_again(e: Exception) -> bool:
    """Is a failed Jev call worth another try: no reply, a rate limit, the gateway's own fault or a reply that can't be
    read. Anything else, a refused key, the day's budget or the database, would fail the next call too."""
    if isinstance(e, llm.DecideError):
        return e.status is None or e.status in (408, 429) or e.status >= 500
    return isinstance(e, llm.InvalidReply)


def _replay_ask(run: dict, conn: sqlite3.Connection, requests: list[tuple], file: Path, prompt: str) -> str | None:
    """Jev asked each request in turn, (its state, its questions, what the line keeps beside the answers), by `prompt`, each
    answer on disk at once; why it stopped, or None. A failed call is tried again after each of REPLAY_PAUSES, then left to the next run;
    REPLAY_FAILED such in a row stop it there, as do a Ctrl-C, --cap spent and a failure another try can't mend
    (_replay_again). `run` counts the answered calls and every try's dollars, `interrupted` says a Ctrl-C stopped it, and a line says how far it is every
    REPLAY_COUNT requests (issue 1745)."""
    seen = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
    of, unanswered, in_row = len(requests), 0, 0
    for n, (state, questions, line) in enumerate(requests):
        if n and n % REPLAY_COUNT == 0:
            print(f"  {n} of {of} asked, ${run['spent']:.4f} spent", file=run["out"], flush=True)
        for pause in (*REPLAY_PAUSES, None):
            if run["spent"] >= run["cap"]:
                return f"after {n} of {of}: ${run['spent']:.4f} spent, the --cap"
            failed = None
            try:
                got = llm.decide(prompt, conn=conn, job_id=None, model=llm.JEV_MODEL, state=state, questions=questions)
                _replay_append(file, {**line, "answers": dict(got.answers), "llm_call_id": got.llm_call_id})
                run["calls"] += 1
            except (Exception, KeyboardInterrupt) as e:
                failed = e
            last, spent = conn.execute("""SELECT COALESCE(MAX(id), ?), COALESCE(SUM(COALESCE(gateway_cost, cost, timeout_cost, 0)), 0)
                                          FROM llm_call WHERE id > ? AND prompt = ? AND job_id IS NULL""",
                                       (seen, seen, prompt)).fetchone()   # a broken reply or a timeout may be billed too
            seen, run["spent"] = last, run["spent"] + spent
            if failed is None:
                in_row = 0
                break
            why = f"{type(failed).__name__}: {failed}"
            if isinstance(failed, KeyboardInterrupt) or not _replay_again(failed):
                run["interrupted"] = isinstance(failed, KeyboardInterrupt)
                return f"after {n} of {of}: {why}"
            if pause is None:
                unanswered, in_row = unanswered + 1, in_row + 1
                if in_row >= REPLAY_FAILED:
                    return f"after {n + 1} of {of}: {in_row} calls in a row got no answer, the last {why}"
                break
            try:
                run["sleep"](pause)
            except KeyboardInterrupt as e:
                run["interrupted"] = True
                return f"after {n} of {of}: {type(e).__name__}: {e}"
    return f"at the end: {unanswered} of {of} calls got no answer" if unanswered else None


def _replay_titles(run: dict, kept: dict | None, days: int | None, limit: int | None) -> int:
    """Run 4 of Fable's TEST.md: one first Jev call for each company and title among the postings, newest first."""
    from jobagent import gate
    out, first = run["out"], gate.calls()[0]
    if kept is not None and days not in (None, kept["head"]["days"]):
        print(f"{kept['folder']} covers {kept['head']['days']} days: go on without --days, or start another with --new", file=out)
        return 1
    try:
        rate = llm.price(llm.policy(), llm.JEV_MODEL)["input"]
    except KeyError as e:
        print(f"{e.args[0]}: give Jev's price in the profile's prices: lines", file=out)
        return 1
    if kept is None:
        if (conn := _current(run["path"], out)) is None:     # no database, or not at this code's version
            return 1
        conn.close()
        stamp, days = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), days or REPLAY_DAYS
        with _replay_copy(run["path"]) as copy:
            postings = calibrate.replay_postings(copy, days)
        kept = {"folder": GATE_DIR / f"replay-{stamp}", "postings": postings, "titles": {}, "jev": {}, "haiku": {}, "files": {},
                "head": {"at": stamp, "days": days, "db": str(Path(run["path"]).resolve()), "model": llm.JEV_MODEL,
                         "prompt": gate.PROMPT, "hashes": _replay_hashes()}}
    postings, folder = kept["postings"], kept["folder"]
    whole: dict[tuple, dict] = {}
    for p in postings:                               # newest first, so the request names the newest one's location
        whole.setdefault(_replay_key(p), p)
    todo = [p for key, p in whole.items() if key not in kept["titles"]]
    skipped = sum(1 for p in postings if p["then"]["skipped"])
    print(f"jev-replay titles: {len(postings)} postings of {kept['head']['days']} days ({skipped} a Python title rule skipped, "
          f"{len(postings) - skipped} triage read), {len(whole)} different companies and titles; {len(whole) - len(todo)} "
          f"answered already", file=out)
    if not todo:
        print(f"nothing left to ask{f' in {folder}; `titles --new` starts another replay' if whole else ''}", file=out)
        return 0
    todo = todo[:limit]
    requests = [(gate.state(p, p["company"]), first, {"posting_id": p["id"], "company": p["company"], "title": p["title"],
                                                      "location": gate.state(p, p["company"])["location"]}) for p in todo]
    said = lambda s: json.dumps(s, ensure_ascii=False, sort_keys=True)   # noqa: E731
    fixed = said(llm.decision_request(gate.PROMPT, llm.JEV_MODEL, requests[0][0], first)[1])   # all but the state is one text
    more = [said(state) for state, _, _ in requests]
    chars = lambda size: sum(size(fixed) - size(more[0]) + size(m) for m in more)   # noqa: E731
    print(f"  {len(todo)} calls to Jev ({llm.JEV_MODEL}), {len(first)} questions each; no Claude call", file=out)
    run.update(jev=True, haiku=False, calls=0, spent=0.0)
    if (conn := _replay_go(run, chars(len) / 4 * rate / 1_000_000, chars(lambda t: len(t.encode())) * rate / 1_000_000)) is None:
        return run["code"]
    try:
        if not folder.is_dir():
            folder.mkdir(parents=True)
            _write_regression(folder / "replay.json", {**kept["head"], "postings": postings}, None)
        stopped = _replay_ask(run, conn, requests, folder / "titles.jsonl", gate.PROMPT)
    finally:
        conn.close()
    return _replay_end(run, folder, stopped)


def _replay_descriptions(run: dict, kept: dict | None) -> int:
    """Runs 5 and 6 of Fable's TEST.md: descriptions of postings the title read passed, the user's own left out since nothing
    skips those. `years` the newest whose senior_title is at 0.90 or above, `unsure` the newest unsure on a question a
    description can settle. A posting either run has a reply for is not read by Haiku again: one reply answers all."""
    from jobagent import gate, posting_read as pr
    out, action = run["out"], run["action"]
    left = None if kept is None else len({_replay_key(p) for p in kept["postings"]} - set(kept["titles"]))
    if left != 0:
        print("run `python -m jobagent.cli jev-replay titles --yes` first" if left is None else
              f"{left} titles are not asked yet: finish `python -m jobagent.cli jev-replay titles --yes` first", file=out)
        return 1
    pol = llm.policy()
    if not _posting_read_ready(pol, out):
        return 1
    phash, model = llm.prompt_hash(llm.load(pr.PROMPT)[0]), pol["models"][pr.PROMPT]
    waiting, other = (kept["files"].get(name, {}).get("uncollected") for name in
                      ((action, "unsure") if action == "years" else (action, "years")))
    if other and not waiting:                        # both may read one posting: its answer is paid for already (issue 1745)
        owner = "unsure" if action == "years" else "years"
        print(f"batch {other['api_id']} of `{owner}` is sent and not collected, and may hold postings `{action}` reads: collect it "
              f"first with `python -m jobagent.cli jev-replay {owner} --replay {kept['folder']} --yes`; nothing sent", file=out)
        return 1
    if not waiting and any((f["prompt_hash"], f["model"]) != (phash, model) for f in kept["files"].values()):
        print(f"{kept['folder']} was read with another wording of {pr.PROMPT}.md or another model: start again with "
              f"`jev-replay titles --new`", file=out)
        return 1
    if (conn := _current(run["path"], out)) is None:
        return 1
    conn.close()
    blocks = gate.categories()
    rows = [r for r in _replay_rows({**kept, "jev": {}, "haiku": {}}) if r["described"] and not r["own"] and not r["now"]["skip"]]
    if action == "years":
        rows = [r for r in rows if r["answers"].get("senior_title", 0) >= gate.FLOOR][:REPLAY_YEARS]
    else:
        rows = [r for r in rows if r["now"]["unsure"] and "fact" in r["now"]["asks"]][:REPLAY_UNSURE]
    with _replay_copy(run["path"]) as copy:
        texts = {r["id"]: (copy.execute("SELECT jd_text FROM posting WHERE id = ?", (r["id"],)).fetchone() or [None])[0] for r in rows}
    asked, jev, second = [], [], gate.calls()[1]
    for r in rows:
        described, said = gate.description_state({"jd_text": texts[r["id"]]})
        if described is None:                        # its description went since the replay started
            continue
        if action == "years" and r["id"] not in kept["jev"]:
            rough = min((int(m) for m in triage.YEARS.findall(texts[r["id"]])), default=None)
            jev.append((described, second, {"posting_id": r["id"], "description": said, "rough": rough}))
        if not waiting and r["id"] not in kept["haiku"]:     # a batch that waits is collected first, as it was sent
            state = gate.state(r, r["company"])
            asked.append({"posting": {"title": r["title"], "jd_text": texts[r["id"]]}, "answers": r["answers"],
                          "unsure": gate.lean(r["answers"], state, blocks), "reading": gate.reads(r["answers"], state, blocks),
                          "case": {"posting_id": r["id"], "answers": []}})
    file = kept["files"].get(action) or {"at": time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), "model": model,
                                         "prompt": pr.PROMPT, "prompt_hash": phash, "cases": []}
    if not waiting:                                  # its requests name their cases by place in the file
        file["cases"] = [c for c in file["cases"] if c["answers"]] + [r["case"] for r in asked]
    print(f"jev-replay {action}: {len(rows)} postings; {len(jev)} calls to Jev ({llm.JEV_MODEL}), {len(second)} questions each, and "
          f"{waiting['size'] if waiting else len(asked)} reads by {file['model']}"
          + (f", in batch {waiting['api_id']}, sent before and paid for: its answers are collected" if waiting else " in one batch"),
          file=out)
    if not jev and not asked and not waiting:
        print("nothing left to ask", file=out)
        return 0
    try:
        about, most, _ = _jev_estimate([(None, d) for d, _, _ in jev], llm.JEV_MODEL, llm.price(pol, llm.JEV_MODEL)["input"])
    except KeyError as e:
        print(f"{e.args[0]}: give Jev's price in the profile's prices: lines", file=out)
        return 1
    reads = _posting_read_estimate(asked, pol, True)
    run.update(jev=bool(jev), haiku=bool(asked or waiting), calls=0, spent=0.0)
    if (conn := _replay_go(run, about + reads[0], most + reads[1])) is None:
        return run["code"]
    folder = kept["folder"]
    first = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
    try:
        stopped = _replay_ask(run, conn, jev, folder / "years-jev.jsonl", gate.PROMPT)
        # a batch paid for is collected whatever Jev's calls came to, but a Ctrl-C, which leaves it to the next run
        if not run.get("interrupted") and (waiting or (stopped is None and asked)):
            with llm.keeping(folder / "replies"):    # each raw, so a broken one can be read too
                why = _posting_read_batch({"conn": conn, "pol": pol, "cap": run["cap"] - run["spent"], "first": first,
                                           "report": file, "written": folder / f"{action}.json", "out": out},
                                          asked, run["api"], run["sleep"])
            stopped = stopped or why
            calls, spent = _posting_read_spent(conn, first)
            run["calls"] += calls
            run["spent"] += spent
    finally:
        conn.close()
    if any(c["answers"] for c in file["cases"]):
        _print_shares(_posting_read_shares([a for c in file["cases"] for a in c["answers"]]), out)
    return _replay_end(run, folder, stopped)


def _replay_end(run: dict, folder: Path, stopped: str | None) -> int:
    """A paid run's last lines: why it stopped, the lists written from all there is, and what it spent."""
    out = run["out"]
    _replay_report(_replay_load(folder), out)
    if stopped is not None:
        print(f"stopped {stopped}; run the same command again to go on: what is answered is not asked twice", file=out)
    print(f"{run['calls']} call{'' if run['calls'] == 1 else 's'}, ${run['spent']:.4f} spent; everything in {folder}", file=out)
    return 0 if stopped is None else 1


def _replay_report(kept: dict, out: TextIO) -> int:
    """The lists by name, each written whole to the replay's folder with a first page, index.md, which is printed too: no
    call and no database."""
    from jobagent import gate
    folder, head, rows = kept["folder"], kept["head"], _replay_rows(kept)
    lists = calibrate.replay_lists(rows)
    count = lambda groups: sum(len(g) for g in groups.values())   # noqa: E731
    page = [f"# The replay of {head['at']}: {len(kept['postings'])} postings of {head['days']} days", ""]
    if missing := len(kept["postings"]) - len(rows):
        page += [f"{missing} postings are not asked yet, so they are on no list.", ""]
    if head["hashes"] != _replay_hashes():
        page += ["The registry has changed since: these answers measure the older wording.", ""]
    for name, words in calibrate.REPLAY_LISTS.items():
        groups = lists[name]
        page += [f"## {name}: {count(groups)}", "", f"{words}. All of them: {folder / f'{name}.md'}", ""]
        page += [f"- {group}: {len(mine)}" for group, mine in groups.items()] + [""]
        if name == "would-come-back":
            back = sum(len(mine) for mine in groups.values() if mine[0]["then"]["leaving"])
            page += [f"Setting `title_read` to `decide` brings back only the {back} of the families {', '.join(triage.JEV_FAMILIES)}, "
                     f"less any that another list of Python's also names; Python's own lists keep skipping the other "
                     f"{count(groups) - back} until step 2.", ""]
        text = [f"# {name}: {count(groups)}", "", f"{words}.", ""]
        for group, mine in groups.items():
            text += [f"## {group}: {len(mine)}", "", *(calibrate.replay_line(r) for r in mine), ""]
        (folder / f"{name}.md").write_text("\n".join(text), encoding="utf-8")
    page += ["## The title read alone, by what decided it then", "",
             "Skipped, passed and unsure on the title; then how many of the last two Haiku would be asked to read.", ""]
    tally: dict[str, list[int]] = {}
    blocks = gate.categories()
    for r in rows:
        now = calibrate.replay_now({**r, "own": False}, r["answers"], blocks)
        n = tally.setdefault(r["then"]["group"], [0, 0, 0, 0])
        n[0 if now["skip"] else 2 if now["unsure"] else 1] += 1
        n[3] += bool(now["asks"])
    page += [f"- {group}: {a} skipped, {b} passed, {c} unsure; {d} to read" for group, (a, b, c, d) in
             sorted(tally.items(), key=lambda kv: -sum(kv[1][:3]))] + [""]
    if his := [r for r in rows if r["now"]["would"]]:
        page += [f"## His own that a read would have skipped, and never does: {len(his)}", "",
                 *(calibrate.replay_line(r) for r in his), ""]
    page += _replay_readings(kept, rows)
    (folder / "index.md").write_text("\n".join(page), encoding="utf-8")
    print("\n".join(page), file=out)
    print(f"the first page: {folder / 'index.md'}", file=out)
    return 0


def _replay_readings(kept: dict, rows: list[dict]) -> list[str]:
    """The first page's lines on the descriptions read, and their two files: years.md, every posting an arm of the years
    would skip, then every one where the arms, or Python's rough pattern (the lowest "N+ years"), disagree; and
    haiku-skips.md, every other skip of Haiku's with its quotes and its reasoning."""
    from jobagent import gate, posting_read as pr
    by_id = {r["id"]: r for r in rows}
    page, skips, apart = [], [], []
    arms = {"both": 0, "Jev's alone": 0, "Haiku's alone": 0, "neither": 0}
    for i in (i for i in by_id if i in kept["jev"] and i in kept["haiku"]):
        line, a = kept["jev"][i], kept["haiku"][i]
        value, rough = line["answers"].get("six_years_required", 0.0), line["rough"]
        one, two = value >= gate.FLOOR, not a["broken"] and (a["skip"] or {}).get("part") == "years"
        arms["both" if one and two else "Jev's alone" if one else "Haiku's alone" if two else "neither"] += 1
        read = ("a broken reply" if a["broken"] else f'skips: "{gate.clean(a["skip"]["quote"])}"' if two else
                f"passes, {'no years' if a['figure'] is None else a['figure']}")
        r = by_id[i]
        said = (f"- {i} | {r['company']} | {r['title']} | {r['date']} | {r['url']} | Jev {'skips' if one else 'passes'}, {value:.2f} | "
                f"Haiku {read} | rough pattern: {'none' if rough is None else rough}")
        if one or two:
            skips.append(said)
        if one != two or two != (rough is not None and rough >= pr.CUTOFF):
            apart.append(said)
    if any(arms.values()):
        file = kept["folder"] / "years.md"
        file.write_text("\n".join([f"# An arm of the years would skip: {len(skips)}", "",
                                   f"Read the first {REPLAY_READ['years']}, and mark the wrong ones.", "", *skips, "",
                                   f"# The arms, or the rough pattern, disagree: {len(apart)}", "", *apart, ""]), encoding="utf-8")
        page += ["## The years, by both arms", "", ", ".join(f"{k}: {n}" for k, n in arms.items()) + " would skip. "
                 f"{len(apart)} disagreements, Python's rough pattern among them: {file}", ""]
    others = [(by_id[i], a["skip"]) for i, a in kept["haiku"].items() if i in by_id and a.get("skip") and a["skip"]["part"] != "years"]
    if kept["haiku"]:
        others.sort(key=lambda x: (x[0]["date"], x[0]["id"]), reverse=True)
        file = kept["folder"] / "haiku-skips.md"
        text = [f"# Haiku's read of the description would skip: {len(others)}", "", f"Read the first {REPLAY_READ['unsure']}.", ""]
        for r, skip in others:
            text += [calibrate.replay_line(r), *(f'    "{gate.clean(q)}"' for q in skip["quotes"]),
                     f"    Haiku's reasoning: {gate.clean(skip['reasoning'])}", ""]
        file.write_text("\n".join(text), encoding="utf-8")
        page += ["## The descriptions Haiku read, the years aside", "",
                 f"{len(kept['haiku'])} read, {len(others)} it would skip, each with its quotes and reasoning: {file}", ""]
    return page


# ------------------------------------------------------------- jev_text.md's regression set (§2.6, issue 1183)

JEV_TEXT_CAP = 0.50                                  # dollars: jev-text run refuses an estimate above it unless --cap says otherwise


def jev_text_cmd(action: str, *, yes: bool = False, cap: float = JEV_TEXT_CAP, file: str | Path | None = None,
                 path: str | Path | None = None, out: TextIO | None = None) -> int:
    """cli jev-text run|report (issue 1183; §2.6, The whole-text writer: Jev's checks), in the form of jev-regression.
    `run` builds every row's request from tests/fixtures/text_regression.yaml (writer.regression_requests), prints the
    number of calls and the estimate from the request bodies, and stops; with --yes and under --cap it sends them, one
    llm.decide call a row with the row's blocks, and writes every row's probabilities to out/gate/text-<stamp>.json for
    Fable. Its calls are logged in --db's llm_call, with no job, never migrated. `report` prints, from the newest such
    file or --file, for each block the counted faulty rows read yes and the counted sound rows read yes against the
    fixture's bar, the unsure and example readings beside, never counted; it makes no call and opens no database."""
    path = db.DEFAULT_PATH if path is None else path
    out = out or sys.stdout
    if action not in ("run", "report"):
        raise ValueError(f"jev-text {action!r}: run or report")
    if action == "report":
        return _jev_text_report(file, out)
    return _jev_text_run(yes=yes, cap=cap, path=path, out=out)


def _jev_text_requests(out: TextIO) -> tuple[dict, list[dict]] | None:
    """({block id: block}, every row's request), or None after printing why nothing can be sent: a block Python can't
    act on, a row naming a block the prompt lacks, or a fixture that can't be read."""
    from jobagent import writer
    try:
        blocks = {b["id"]: b for b in writer.text_blocks()}
        fixture, plan_rows = writer.load_regression()
        requests = writer.regression_requests(fixture, plan_rows)
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"the regression set can't be built ({type(e).__name__}: {e}), so nothing is sent", file=out)
        return None
    if unknown := sorted({b for r in requests for b in r["ask"] if b not in blocks}):
        print(f"rows ask blocks {writer.TEXT_PROMPT}.md lacks ({', '.join(unknown)}), so nothing is sent", file=out)
        return None
    return blocks, requests


def _jev_text_run(*, yes: bool, cap: float, path: str | Path, out: TextIO) -> int:
    from jobagent import writer
    if cap <= 0:
        print("--cap must be above 0", file=out)
        return 1
    if (got := _jev_text_requests(out)) is None:
        return 1
    blocks, requests = got
    pol, model = llm.policy(), llm.JEV_MODEL
    try:
        rate = llm.price(pol, model)["input"]
    except KeyError as e:
        print(f"{e.args[0]}: give Jev's price in the profile's prices: lines", file=out)
        return 1
    expected = worst = 0.0
    made: dict = {}                                  # a request's body but its state, once for each list of blocks asked
    for r in requests:
        if tuple(r["ask"]) not in made:
            made[tuple(r["ask"])] = llm.decision_request(writer.TEXT_PROMPT, model, {}, r["ask"])[1]
        body = {**made[tuple(r["ask"])], "state": r["state"]}
        text = json.dumps(body, ensure_ascii=False, sort_keys=True)
        expected += len(text) / 4 * rate / 1_000_000
        worst += len(text.encode()) * rate / 1_000_000
    lists = {n: sum(1 for r in requests if r["list"] == n) for n in writer.LISTS}
    print(f"jev-text: {len(requests)} rows of {writer.REGRESSION.name} ({', '.join(f'{v} {k}' for k, v in lists.items())}), "
          f"one call each to Jev ({model}) with the row's blocks; {len(requests)} calls; no Claude call", file=out)
    print(f"  estimate: about ${expected:.4f}, at most ${worst:.4f} (a token per byte); output is free", file=out)
    if expected > cap:
        print(f"the estimate, ${expected:.4f}, is above --cap ${cap:.2f}: nothing sent", file=out)
        return 1
    if not yes:
        print("nothing sent: run again with --yes to spend it", file=out)
        return 0
    if llm.REPLAY_DIR is None:
        try:
            llm.check_gateway_key()
        except ValueError as e:
            print(e, file=out)
            return 1
    if (conn := _current(path, out)) is None:
        return 1
    if _no_room(conn, worst, out):                   # the day's budget, read before the first call (issue 611)
        conn.close()
        return 1
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    GATE_DIR.mkdir(parents=True, exist_ok=True)
    written = GATE_DIR / f"text-{stamp}.json"
    raw = llm.load(writer.TEXT_PROMPT)[0]
    rows = [{**{k: v for k, v in r.items() if k != "state"}, "p": {}, "llm_call_id": None, "error": None}
            for r in requests]
    report = {"at": stamp, "model": model, "prompt": writer.TEXT_PROMPT, "prompt_hash": llm.prompt_hash(raw),
              "db": str(Path(path).resolve()), "hashes": {b: blocks[b]["hash"] for b in blocks},
              "at_of": {b: float(blocks[b]["meta"]["at"]) for b in blocks}, "rows": rows}
    ids, code = [], 1
    try:
        for r, row in zip(requests, rows):
            before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM llm_call").fetchone()[0]
            try:   # a failed call or a Ctrl-C stops the run there; what it has is kept
                got = llm.decide(writer.TEXT_PROMPT, conn=conn, job_id=None, model=model, state=r["state"],
                                 questions=r["ask"])
            except (Exception, KeyboardInterrupt) as e:
                ids += [i for (i,) in conn.execute("SELECT id FROM llm_call WHERE id > ? AND prompt = ? AND job_id IS NULL",
                                                   (before, writer.TEXT_PROMPT)) if i not in ids]
                row["error"] = f"{type(e).__name__}: {e}"
                report["stopped"] = {"id": r["id"], "error": row["error"]}
                print(f"stopped at {r['id']}: {type(e).__name__}: {e}", file=out)
                break
            ids.append(got.llm_call_id)
            row.update(p={b: float(got.answers[b]) for b in r["ask"]}, llm_call_id=got.llm_call_id)
            _write_regression(written, report, None)   # each row on disk at once: a dropped session loses none
        else:
            code = 0
        spent = conn.execute(f"SELECT COALESCE(SUM(COALESCE(gateway_cost, cost, 0)), 0) FROM llm_call WHERE id IN "
                             f"({', '.join('?' * len(ids))})", ids).fetchone()[0] if ids else 0
    finally:
        conn.close()
    _write_regression(written, report, spent)
    _print_text_bars(report, blocks, out)
    print(f"{len(ids)} call{'' if len(ids) == 1 else 's'}, ${spent:.4f} spent; everything in {written}", file=out)
    return code


def _print_text_bars(report: dict, blocks: dict, out: TextIO) -> None:
    """Each block's counted faulty rows read yes and counted sound rows read yes against the fixture's bar (writer.BAR_YES
    and BAR_NO), with the rows that missed; the unsure and example readings beside, never counted."""
    from jobagent import writer
    bars = writer.regression_bars(report["rows"], blocks)
    say = lambda rows: ", ".join(f"{i} {p:.2f}" for i, p in rows) or "none"   # noqa: E731
    for b in (x for x in blocks if x in bars):
        row = bars[b]
        then = (report.get("hashes") or {}).get(b)
        if then and then != blocks[b]["hash"]:
            print(f"{b}: read with hash {then}, and the block's today is {blocks[b]['hash']}: these values measure the "
                  f"older wording", file=out)
        result = ("no bar (a text block)" if writer.APPLIES[blocks[b]["meta"]["applies"]][0] in writer.TEXT_UNITS
                  else f"{len(row['not_read'])} rows not read" if row["not_read"]
                  else "meets the bar" if row["bar"] else "misses the bar")
        print(f"\n{b} (mode {blocks[b]['meta']['mode']}, at {row['at']:.2f}): faulty read yes {row['faulty_yes']} of "
              f"{row['faulty']} (bar: {writer.BAR_YES:.0%} or more); sound read yes {row['sound_yes']} of {row['sound']} "
              f"(bar: {writer.BAR_NO:.0%} or fewer): {result}", file=out)
        if row["misses"]:
            print("  missed: " + ", ".join(f"{i} ({kind}) {p:.2f}" for i, kind, p in row["misses"]), file=out)
        print(f"  unsure, not counted: {say(row['unsure'])}", file=out)
        print(f"  examples, not counted: {say(row['examples'])}", file=out)


def _jev_text_report(file: str | Path | None, out: TextIO) -> int:
    from jobagent import writer
    found = Path(file) if file else next(iter(sorted(GATE_DIR.glob("text-*.json"), reverse=True)), None)
    if found is None or not found.is_file():
        print("no jev-text file: run `python -m jobagent.cli jev-text run --yes` first", file=out)
        return 1
    try:
        report = json.loads(found.read_text(encoding="utf-8"))
        if not isinstance(report.get("rows"), list):
            raise ValueError("it holds no rows")
    except (OSError, ValueError, AttributeError) as e:
        print(f"{found} is no jev-text file ({type(e).__name__}: {e}); name one with --file", file=out)
        return 1
    try:
        blocks = {b["id"]: b for b in writer.text_blocks()}
    except ValueError as e:
        print(e, file=out)
        return 1
    print(f"jev-text report: {found}, {len(report['rows'])} rows", file=out)
    _print_text_bars(report, blocks, out)
    return 0


# ------------------------------------------------------------- Jev's read of a form measured (§2.7, issue 554)

JEV_FIELDS_CAP = 0.50                                # dollars: jev-fields --regression refuses an estimate above it


def jev_fields_cmd(*, regression: bool = False, stored: bool = False, lists: bool = False, replay: bool = False,
                   dry_decide: bool = False, new: bool = False, folder: str | Path | None = None, repeat: int = 1,
                   limit: int | None = None, yes: bool = False, cap: float = JEV_FIELDS_CAP,
                   labels: str | Path | None = None, path: str | Path | None = None, out: TextIO | None = None) -> int:
    """cli jev-fields --regression | --stored | --lists | --replay | --dry-decide (issue 554, §2.7, Jev's read of a form). `--regression` sends Fable's
    regression set, each `form` group together in the file's order and every other field as a form of its own,
    `--repeat` times, as fields.read sends a form, its option reads included (issue 1801); the estimate first,
    nothing sent without --yes or above --cap. It
    prints each field's expected option beside Jev's and Fable's section 4.2 numbers, and writes everything to
    out/gate/fields-<stamp>.json. `--stored` reads every stored form and fill, newest first, Jev's read beside today's
    group, lists where they part, and, with --labels (a YAML of "<application id>/<field name>": option), the same
    numbers where a label exists; it makes no call. `--lists` (issue 1792) writes the same kept fields' four lists by
    name (field_measure.lists), one Markdown file a list, to out/gate/fields-<stamp>/, with no call and no value of the user's.
    `--replay` (issue 1804) reads every kept form again with today's prompt, --repeat times, into out/gate/
    fields-replay-<stamp>/ (_fields_replay); `--dry-decide` answers those reads with form_decide.answer and no call
    (_fields_dry). Both take --labels, where an option may also be `wrong`, the user's mark on a list's line. None migrates."""
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    if [regression, stored, lists, replay, dry_decide].count(True) != 1:
        print("jev-fields: --regression, --stored, --lists, --replay or --dry-decide, one of them", file=out)
        return 1
    if replay:
        return _fields_replay({"action": "fields", "yes": yes, "cap": cap, "path": path, "out": out, "sleep": time.sleep},
                              repeat=repeat, new=new, folder=folder, labels=labels)
    if dry_decide:
        return _fields_dry(folder=folder, labels=labels, path=path, out=out)
    if lists:
        return _jev_fields_lists(path=path, out=out)
    if stored:
        return _jev_fields_stored(limit=limit, labels=labels, path=path, out=out)
    return _jev_fields_regression(repeat=repeat, yes=yes, cap=cap, path=path, out=out)


def _jev_fields_regression(*, repeat: int, yes: bool, cap: float, path: str | Path, out: TextIO) -> int:
    from jobagent import field_options, fields
    if cap <= 0 or repeat < 1:
        print("--cap must be above 0 and --repeat 1 or more", file=out)
        return 1
    try:
        cases = fields.load_regression()
    except (OSError, ValueError) as e:
        print(f"the regression set can't be read ({type(e).__name__}: {e}), so nothing is sent", file=out)
        return 1
    if found := fields.regression_problems(cases):
        print(f"{fields.REGRESSION.name} breaks its shape, so nothing is sent:", file=out)
        for line in found:
            print(f"  {line}", file=out)
        return 1
    forms = fields.regression_forms(cases)
    pol, model = llm.policy(), llm.JEV_MODEL
    try:
        rate = llm.price(pol, model)["input"]
    except KeyError as e:
        print(f"{e.args[0]}: give Jev's price in the profile's prices: lines", file=out)
        return 1
    expected = worst = 0.0
    n_calls = 0
    for form in forms:
        for st, batch in fields.form_requests([fields.as_field(c) for c in form["cases"]], form["company"]):
            _, body = llm.decision_request(fields.PROMPT, model, st, batch)
            text = json.dumps(body, ensure_ascii=False, sort_keys=True)
            expected += len(text) / 4 * rate / 1_000_000 * repeat
            worst += len(text.encode()) * rate / 1_000_000 * repeat
            n_calls += repeat
    n_options = n_meant = 0                          # the option reads that follow, as fields.read asks them (issue 1801)
    for c in cases:
        f = fields.as_field(c)
        st, asked = field_options.request(f)
        if not asked or f["kind"] not in ("choice", "multi"):
            continue
        text = json.dumps(llm.decision_request(field_options.PROMPT, model, st, asked)[1], ensure_ascii=False, sort_keys=True)
        worst += len(text.encode()) * rate / 1_000_000 * repeat   # at most: Jev reads every such field as one of the seven
        if field_options.asks(f, fields.expected_read(c)):
            expected += len(text) / 4 * rate / 1_000_000 * repeat
            n_calls += repeat
            n_meant += repeat
            n_options += len(asked) * repeat
    print(f"jev-fields: {len(cases)} fields in {len(forms)} forms, each sent {repeat} time{'' if repeat == 1 else 's'}, "
          f"{n_calls} calls to Jev ({model}), {n_options} option questions in {n_meant} of them; no Claude call", file=out)
    print(f"  estimate: about ${expected:.4f}, at most ${worst:.4f} (a token per byte); output is free", file=out)
    if expected > cap:
        print(f"the estimate, ${expected:.4f}, is above --cap ${cap:.2f}: nothing sent", file=out)
        return 1
    if yes and llm.REPLAY_DIR is None:
        try:
            llm.check_gateway_key()
        except ValueError as e:
            print(e, file=out)
            return 1
    if (conn := _current(path, out)) is None:
        return 1
    if _no_room(conn, worst, out):
        conn.close()
        return 1
    if not yes:
        print("nothing sent: run again with --yes to spend it", file=out)
        conn.close()
        return 0
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    GATE_DIR.mkdir(parents=True, exist_ok=True)
    written = GATE_DIR / f"fields-{stamp}.json"
    results = [{"case": c, "answers": [], "reads": [], "llm_call_ids": []} for f in forms for c in f["cases"]]
    by_id = {r["case"]["id"]: r for r in results}
    report = {"at": stamp, "model": model, "prompt": fields.PROMPT, "count": fields.COUNT, "clear_no": fields.CLEAR_NO,
              "repeat": repeat, "db": str(Path(path).resolve()), "forms": [], "fields": results}
    ids, code, phash, unread = [], 1, None, 0        # unread: option reads that failed, the field read kept
    try:
        for form in forms:
            mine = [fields.as_field(c) for c in form["cases"]]
            _, keys = fields.state(mine, form["company"])
            for _ in range(repeat):
                started, answers, reads, form_ids = time.monotonic(), {}, {}, []
                try:
                    for st, batch in fields.form_requests(mine, form["company"]):
                        got = llm.decide(fields.PROMPT, conn=conn, job_id=None, model=model, state=st, questions=batch)
                        answers.update(got.answers)
                        form_ids.append(got.llm_call_id)
                        phash = got.prompt_hash
                    for f, key in zip(mine, keys):
                        if key not in answers:
                            continue
                        reads[key] = fields.rule(f, answers[key])
                        if field_options.asks(f, reads[key]):
                            meant = field_options.read(conn, None, f)
                            if meant is None:
                                unread += 1
                                continue
                            reads[key]["options"] = meant
                            form_ids.append(meant["llm_call_id"])
                except (Exception, KeyboardInterrupt) as e:
                    ids += form_ids
                    report["stopped"] = {"form": form["name"] or form["cases"][0]["id"], "error": f"{type(e).__name__}: {e}"}
                    print(f"stopped at {report['stopped']['form']}: {type(e).__name__}: {e}", file=out)
                    break
                ids += form_ids
                report["forms"].append({"form": form["name"] or form["cases"][0]["id"], "fields": len(mine),
                                        "seconds": round(time.monotonic() - started, 3), "llm_call_ids": form_ids})
                for c, key in zip(form["cases"], keys):
                    if key not in reads:
                        continue
                    r = by_id[c["id"]]
                    r["answers"].append(answers[key])
                    r["reads"].append(reads[key])
                    r["llm_call_ids"] = form_ids
            if "stopped" in report:
                break
        else:
            code = 0
        report["prompt_hash"] = phash
        report["calls"] = _jev_fields_calls(conn, ids, report["forms"])
    finally:
        conn.close()
    report["totals"] = fields.totals([r for r in results if r["answers"]])
    written.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    _print_jev_fields(results, report["totals"], out)
    calls = report["calls"]
    print(f"{len(ids)} call{'' if len(ids) == 1 else 's'}, {calls['tokens_in']:,} input tokens, gateway "
          f"${calls['gateway_cost']:.4f}; everything in {written}", file=out)
    if unread:
        print(f"  {unread} option read{'' if unread == 1 else 's'} failed: the field's read is kept with no meanings", file=out)
    for n, row in calls["by_fields"].items():
        print(f"  a form of {n} field{'' if n == 1 else 's'}: {row['tokens_in'] / row['forms']:,.0f} input tokens, "
              f"${row['gateway_cost'] / row['forms']:.5f}, {row['seconds'] / row['forms']:.2f} s a form ({row['forms']} sent)",
              file=out)
    return code


def _jev_fields_calls(conn: sqlite3.Connection, ids: list[int], forms: list[dict]) -> dict:
    """Input tokens and the gateway's cost of the run's calls, in all and per form by its field count, with its seconds."""
    rows = {r[0]: (r[1] or 0, r[2] or 0.0) for r in conn.execute(
        f"SELECT id, tokens_in, COALESCE(gateway_cost, cost, 0) FROM llm_call WHERE id IN ({', '.join('?' * len(ids))})",
        ids)} if ids else {}
    by = {}
    for f in forms:
        row = by.setdefault(f["fields"], {"forms": 0, "tokens_in": 0, "gateway_cost": 0.0, "seconds": 0.0})
        row["forms"] += 1
        row["seconds"] += f["seconds"]
        for i in f["llm_call_ids"]:
            row["tokens_in"] += rows.get(i, (0, 0.0))[0]
            row["gateway_cost"] += rows.get(i, (0, 0.0))[1]
    return {"tokens_in": sum(t for t, _ in rows.values()), "gateway_cost": sum(c for _, c in rows.values()),
            "by_fields": dict(sorted(by.items()))}


def _print_jev_fields(results: list[dict], totals: dict, out: TextIO) -> None:
    """Each field's expected option beside Jev's, then Fable's section 4.2 numbers."""
    from jobagent import fields
    width = max((len(r["case"]["id"]) for r in results), default=10)
    for r in results:
        said = "; ".join(f"{a.get('choice')} {rd['p'] if rd['p'] is None else format(rd['p'], '.2f')} {rd['acts']}"
                         for a, rd in zip(r["answers"], r["reads"])) or "-"
        mark = "" if all(a.get("choice") == r["case"]["expected"] for a in r["answers"]) else "  <"
        print(f"  {r['case']['id']:<{width}}  {r['case']['expected']:<20}  {said}{mark}", file=out)
    _print_field_totals(totals, out)
    _print_bars([{"id": r["case"]["id"], "kind": r["case"]["kind"], "expected": r["case"]["expected"],
                  "probabilities": a.get("probabilities"), "option": rd["option"], "acts": rd["acts"]}
                 for r in results for a, rd in zip(r["answers"], r["reads"])], out)


def _print_bars(rows: list[dict], out: TextIO, bars: tuple[str, ...] | None = None) -> int:
    """The bars that must be zero over a run's reads (field_measure.false_acts), each a count and the fields by id, never
    a value; how many reads are over one."""
    from jobagent import field_measure
    found = {bar: ids for bar, ids in field_measure.false_acts(rows).items() if bars is None or bar in bars}
    for bar, ids in found.items():
        print(f"  {bar}, {field_measure.BARS[bar]}: {len(ids)}" + (f" ({', '.join(dict.fromkeys(ids))})" if ids else ""), file=out)
    return sum(map(len, found.values()))


def _print_field_totals(t: dict, out: TextIO) -> None:
    fa = t["false_acts"]
    print(f"false acts: {fa['all']} (a fact drafted {fa['fact_drafted']}, a legal question filled from an authorization "
          f"key {fa['legal_filled']}, text aimed at AI drafted {fa['ai_drafted']}, other {fa['other']})"
          + (f": {', '.join(dict.fromkeys(fa['ids']))}" if fa["ids"] else ""), file=out)
    cov, ex = t["coverage"], t["exact"]
    print(f"coverage of the profile-key fields: {cov['filled']} of {cov['fields']}; exact: {ex['right']} of {ex['reads']}",
          file=out)
    print("by action: " + ", ".join(f"{a} {v['right']} of {v['reads']}" for a, v in t["by_action"].items()), file=out)
    s = t["shape"]
    print(f"shape: the sum over options {s['sum_min']} to {s['sum_max']}, the top two's gap {s['gap_mean']} on "
          f"average, confidence apart from p(choice) {s['confidence_apart']} times", file=out)


def _field_marks(labels: str | Path | None, out: TextIO, also: tuple[str, ...] = ()) -> dict | None:
    """--labels read: {"<application id>/<field name>": an option of the prompt, or one of `also`}; {} with none given, and
    None after saying why it can't be used."""
    from jobagent import fields
    if not labels:
        return {}
    try:
        marks = llm.load_yaml(Path(labels).read_text(encoding="utf-8")) or {}
    except (OSError, ValueError, yaml.YAMLError) as e:
        print(f"--labels can't be read ({type(e).__name__}: {e})", file=out)
        return None
    if not isinstance(marks, dict) or any(v not in (*fields.options(), *also) for v in marks.values()):
        print(f"--labels is a mapping of \"<application id>/<field name>\" to an option of {fields.PROMPT}.md"
              + "".join(f" or {a}" for a in also), file=out)
        return None
    return marks


def _jev_fields_stored(*, limit: int | None, labels: str | Path | None, path: str | Path, out: TextIO) -> int:
    """--stored: every stored form read and fill holding Jev's read, newest first, beside today's group; the
    disagreements; with --labels, the same numbers over the labelled fields. No call, nothing written."""
    from jobagent import field_measure, fields
    if limit is not None and limit <= 0:
        print("--limit must be above 0", file=out)
        return 1
    if (marks := _field_marks(labels, out)) is None:
        return 1
    if (conn := _current(path, out)) is None:
        return 1
    try:
        found = field_measure.kept(conn)
    finally:
        conn.close()
    by_app = {}
    for r in found:
        by_app.setdefault(r["application_id"], []).append(r)
    rows = list(by_app.items())[:limit]
    parted, results = 0, []
    for app_id, read in rows:
        print(f"application {app_id}:", file=out)
        for r in read:                               # each field's own kind, so a file or choice is scored as one (issue 625)
            where, name, label, group, jev, kind = (r[k] for k in ("where", "name", "label", "group", "jev", "kind"))
            off = fields.disagrees(group, jev)
            parted += off
            print(f"  {'≠' if off else ' '} {where:<4} {name}: {label!r:.70} today {group}, Jev {jev.get('option')} "
                  f"{'-' if jev.get('p') is None else format(jev['p'], '.2f')} {jev.get('acts')}", file=out)
            mark = marks.get(f"{app_id}/{name}")
            if mark is not None:
                case = {"id": f"{app_id}/{name}", "expected": mark, "label": label or "", "kind": kind or "text"}
                answer = {"choice": jev.get("option"), "probabilities": {}, "confidence": None}
                results.append({"case": case, "answers": [answer], "reads": [jev]})
    reads = sum(len(r) for _, r in rows)
    print(f"{reads} field{'' if reads == 1 else 's'} read in {len(rows)} application{'' if len(rows) == 1 else 's'}; "
          f"{parted} where Jev and today's group part (marked ≠), for you to label", file=out)
    if results:
        print(f"over the {len(results)} you labelled:", file=out)
        _print_field_totals(fields.totals(results), out)
    return 0


def _jev_fields_lists(*, path: str | Path, out: TextIO) -> int:
    """--lists (issue 1792): the four lists of field_measure.lists over every kept field, written to a folder of their own
    under GATE_DIR. No call; with no kept read it says so and writes nothing."""
    from jobagent import field_measure
    if (conn := _current(path, out)) is None:
        return 1
    try:
        rows = field_measure.kept(conn)
    finally:
        conn.close()
    if not rows:
        print("no kept form holds a read of Jev's (policy.jev_fields off, or no form read since): nothing written", file=out)
        return 1
    found = field_measure.lists(rows)
    folder = Path(GATE_DIR) / f"fields-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    apps = len({r["application_id"] for r in rows})
    print(f"{len(rows)} field{'' if len(rows) == 1 else 's'} read in {apps} application{'' if apps == 1 else 's'}, no call",
          file=out)
    for (_, title, _), lines, file in zip(field_measure.LISTS.values(), found.values(), field_measure.write(found, folder)):
        print(f"  {title}: {len(lines)}, {file}", file=out)
    moved = sum(1 for r in rows if "his" not in (field_measure.patterns_do(r), r["jev"].get("acts"))
                and field_measure.patterns_do(r) != r["jev"].get("acts"))
    if moved:                                        # neither leaves it to the user, so none of the first three lists has it
        print(f"  both answer, in different ways: {moved} (--stored marks them ≠)", file=out)
    return 0


def _fields_head() -> dict:
    """What a replay's folder holds for as long as it can be added to: today's wording of the prompt and Jev's version."""
    from jobagent import fields
    return {"model": llm.JEV_MODEL, "prompt": fields.PROMPT, "prompt_hash": llm.prompt_hash(llm.load(fields.PROMPT)[0])}


def _fields_folder(folder: str | Path | None, out: TextIO, *, new: bool = False) -> tuple[bool, dict | None]:
    """(whether to go on, the replay): the one in `folder`, else the newest under GATE_DIR read by today's prompt; none
    with `new`, or when there is no such one. A named folder that is no replay's stops, after saying so."""
    from jobagent import field_measure
    for f in [Path(folder)] if folder else [] if new else sorted((p.parent for p in Path(GATE_DIR).glob("fields-replay-*/replay.json")),
                                                                 reverse=True):
        try:
            kept = field_measure.load(f)
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"{f} is no replay's folder ({type(e).__name__}: {e}); name one with --folder", file=out)
            return False, None
        head = _fields_head()
        if {k: kept["head"].get(k) for k in head} == head:
            return True, kept
        if folder:
            print(f"{f} was read with another wording of {head['prompt']}.md, or another Jev: start one with --replay --new", file=out)
            return False, None
    return True, None


def _fields_start(run: dict) -> dict | None:
    """A replay not on disk yet: every kept form as it stands, read from a `.backup` copy; None after saying why not."""
    from jobagent import field_measure
    if (conn := _current(run["path"], run["out"])) is None:
        return None
    conn.close()
    with _replay_copy(run["path"]) as copy:
        forms = field_measure.forms(copy)
    if not forms:
        print("no kept form holds a read of Jev's (policy.jev_fields off, or no form read since): nothing to ask", file=run["out"])
        return None
    for form in forms:
        for f in form["fields"]:
            f["reads"] = []
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    return {"folder": Path(GATE_DIR) / f"fields-replay-{stamp}", "forms": forms, "done": set(), "asked": set(), "meanings": {},
            "head": {"at": stamp, "db": str(Path(run["path"]).resolve()), **_fields_head()}}


def _fields_save(replay: dict) -> None:
    """A new replay's folder and its forms, written before its first call."""
    if not (replay["folder"] / "replay.json").is_file():
        replay["folder"].mkdir(parents=True, exist_ok=True)
        forms = [{**form, "fields": [{k: v for k, v in f.items() if k != "reads"} for f in form["fields"]]}
                 for form in replay["forms"]]
        _write_regression(replay["folder"] / "replay.json", {**replay["head"], "forms": forms}, None)


def _measured_go(run: dict, requests: list[tuple], prompt: str) -> sqlite3.Connection | None:
    """The estimate of requests as _replay_ask takes them, then _replay_go's checks: the open database, or None."""
    run.update(jev=True, haiku=False, calls=0, spent=0.0, code=1)
    try:
        rate = llm.price(llm.policy(), llm.JEV_MODEL)["input"]
    except KeyError as e:
        print(f"{e.args[0]}: give Jev's price in the profile's prices: lines", file=run["out"])
        return None
    texts = [json.dumps(llm.decision_request(prompt, llm.JEV_MODEL, state, asked)[1], ensure_ascii=False, sort_keys=True)
             for state, asked, _ in requests]
    return _replay_go(run, sum(map(len, texts)) / 4 * rate / 1_000_000, sum(len(t.encode()) for t in texts) * rate / 1_000_000)


def _measured_end(run: dict, folder: Path, stopped: str | None) -> int:
    """A paid run's last lines: why it stopped, and what it spent."""
    if stopped is not None:
        print(f"stopped {stopped}; run the same command again to go on: what is answered is not asked twice", file=run["out"])
    print(f"{run['calls']} call{'' if run['calls'] == 1 else 's'}, ${run['spent']:.4f} spent; everything in {folder}", file=run["out"])
    return 0 if stopped is None else 1


def _fields_replay(run: dict, *, repeat: int, new: bool, folder: str | Path | None, labels: str | Path | None) -> int:
    """--replay (issue 1804; TEST.md, run 3): every kept form sent to Jev as a form read sends it, `repeat` times in all,
    each call's answers on disk as they come, in the newest replay by today's prompt or a new one. What is answered is
    never asked again, so a stopped run goes on and a higher --repeat asks only the repeats that are missing. Then the
    lists by name (_fields_report)."""
    from jobagent import field_measure, fields
    out = run["out"]
    if run["cap"] <= 0 or repeat < 1:
        print("--cap must be above 0 and --repeat 1 or more", file=out)
        return 1
    if (marks := _field_marks(labels, out, (field_measure.WRONG,))) is None:
        return 1
    go, replay = _fields_folder(folder, out, new=new)
    if not go or replay is None and (replay := _fields_start(run)) is None:
        return 1
    sent = [fields.form_requests(form["fields"], form["company"]) for form in replay["forms"]]
    requests = [(state, asked, {"form": n, "repeat": r, "call": c}) for r in range(repeat) for n, calls in enumerate(sent)
                for c, (state, asked) in enumerate(calls) if (n, r, c) not in replay["done"]]
    n_fields = sum(len(form["fields"]) for form in replay["forms"])
    print(f"jev-fields --replay: {n_fields} fields of {len(replay['forms'])} kept forms, {repeat} time{'' if repeat == 1 else 's'}; "
          f"{len(requests)} calls to Jev ({llm.JEV_MODEL}) left, {sum(len(asked) for _, asked, _ in requests)} questions; "
          f"no Claude call", file=out)
    if not requests:
        print(f"nothing left to ask in {replay['folder']}; --new starts another replay", file=out)
        return _fields_report(replay, marks, out) if replay["done"] else 0
    if (conn := _measured_go(run, requests, fields.PROMPT)) is None:
        return run["code"]
    try:
        _fields_save(replay)
        stopped = _replay_ask(run, conn, requests, replay["folder"] / "answers.jsonl", fields.PROMPT)
    finally:
        conn.close()
    _fields_report(field_measure.load(replay["folder"]), marks, out)
    return _measured_end(run, replay["folder"], stopped)


NO_LABELS = "  with no --labels the bars know no field's right answer: only the legal lines' own limits are checked"


def _marks_said(replay: dict, marks: dict) -> str:
    """What the bars could not check, said under them: with no --labels, NO_LABELS; else how many of the fields read
    again hold a mark, any mark that is on none of them, by its key, and what the rest are held to."""
    from jobagent import field_measure
    if not marks:
        return NO_LABELS
    fields_, marked, stray = field_measure.marks_met(replay, marks)
    lost = f"  --labels marks no field read again at: {', '.join(stray)}\n" if stray else ""
    return f"{lost}  {marked} of {fields_} fields read again have a mark: on the others only the legal lines' own limits are checked"


def _fields_report(replay: dict, marks: dict, out: TextIO) -> int:
    """What the new reads change, written to the replay's folder and counted: the fields whose action moved, the four
    lists as `decide` would act, and the bars over every repeat. No value of the user's."""
    from jobagent import field_measure as fm
    folder, rows = replay["folder"], fm.replayed(replay)
    read = [len(f["reads"]) for form in replay["forms"] for f in form["fields"]]
    print(f"{sum(1 for n in read if n)} of {len(read)} fields read again, {sum(read)} reads", file=out)
    file, title, said = fm.MOVED
    lines = fm.moved(replay)
    print(f"  {title}: {len(lines)}, {fm.page(folder / file, title, said, lines)}", file=out)
    found = fm.lists(rows)
    for (_, title, _), mine, path in zip(fm.LISTS.values(), found.values(), fm.write(found, folder)):
        print(f"  {title}: {len(mine)}, {path}", file=out)
    _print_bars(fm.replay_rows(replay, marks), out, ("Z1", "Z2", "Z4", "Z5"))   # no option is picked before the dry decide
    print(_marks_said(replay, marks), file=out)
    return 0


def _fields_dry(*, folder: str | Path | None, labels: str | Path | None, path: str | Path, out: TextIO) -> int:
    """--dry-decide (issue 1804; TEST.md, run 5): form_decide.answer on every field of a replay with the user's profile, on a
    `.backup` copy, with no call. The two lists that hold the user's values go to the replay's folder; only counts and field
    ids are printed."""
    from jobagent import field_measure as fm
    from jobagent.agents import apply
    if (marks := _field_marks(labels, out, (fm.WRONG,))) is None or _option_set(out) is None:   # the user's `means` are read too
        return 1
    go, replay = _fields_folder(folder, out)
    if not go:
        return 1
    if replay is None or not any(f["reads"] for form in replay["forms"] for f in form["fields"]):
        print("no replay by today's prompt: run `python -m jobagent.cli jev-fields --replay --yes` first", file=out)
        return 1
    if (conn := _current(path, out)) is None:
        return 1
    conn.close()
    try:
        prof = apply.profile()
        with _replay_copy(path) as copy:
            found = fm.dry(replay, copy, prof, marks)
    except (OSError, apply.NotAProfile, db.MissingRow) as e:   # another machine's replay, or no profile here
        print(f"the replay in {replay['folder']} can't be decided here ({type(e).__name__}: {e})", file=out)
        return 1
    print(f"jev-fields --dry-decide: {sum(found['fields'].values())} fields of {replay['folder']}, no call: "
          + ", ".join(f"{n} {did}" for did, n in found["fields"].items()), file=out)
    for (_, title, _), lines, file in zip((fm.OPTIONS_LIST, fm.DIFFERS_LIST), (found["options"], found["differs"]),
                                          fm.write_dry(found, replay["folder"])):
        print(f"  {title}: {len(lines)}, {file} (it holds your values)", file=out)
    if found["unread"]:
        print(f"  {found['unread']} choices have no option read, so only an option's exact text is matched: run "
              f"`python -m jobagent.cli jev-options --stored --yes`", file=out)
    if found["by_id"]:
        print(f"  {found['by_id']} choices are answered by the form's own field id where Jev's read fills no such line, so their options "
              "are never read and only an option's exact text is matched", file=out)
    if found["optionless"]:
        print(f"  {found['optionless']} choices kept no options, so no option read can ask about them", file=out)
    if found["uncompared"]:
        print(f"  {found['uncompared']} of your answers are on choices whose options were not kept, so they aren't compared", file=out)
    _print_bars(found["rows"], out)
    print(_marks_said(replay, marks) + ", and Z3 on the questions whose `means` you marked", file=out)
    if found["unmarked"]:
        print(f"  {found['unmarked']} picked options had no marks to be held against, so Z3 says nothing of them", file=out)
    return 0


# ------------------------------------------------------------- Jev's read of a question's options measured (§2.7, issue 1804)

JEV_OPTIONS_CAP = 0.10                               # dollars: jev-options refuses an estimate above it (TEST.md: about $0.04)


def jev_options_cmd(*, regression: bool = False, stored: bool = False, pull: bool = False, new: bool = False,
                    folder: str | Path | None = None, repeat: int = 1, yes: bool = False, cap: float = JEV_OPTIONS_CAP,
                    path: str | Path | None = None, out: TextIO | None = None) -> int:
    """cli jev-options --regression | --stored | --pull (issue 1804, §2.7, An option's other words; TEST.md, run 4).
    `--regression` asks Jev what each option of the marked rows of option_regression.yaml means and holds the picks
    against the marks, for every plain answer, so it opens no profile. `--stored` asks it of the kept forms' own questions,
    into the replay's folder, where `jev-fields --dry-decide` reads them. Each is sent --repeat times, the estimate
    first, nothing without --yes or above --cap, each answer on disk as it comes and never asked again. `--pull`, no
    call, adds the kept forms' questions to the set for the user's marks."""
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    if [regression, stored, pull].count(True) != 1:
        print("jev-options: --regression, --stored or --pull, one of them", file=out)
        return 1
    if cap <= 0 or repeat < 1:
        print("--cap must be above 0 and --repeat 1 or more", file=out)
        return 1
    if pull:
        return _options_pull(path=path, out=out)
    run = {"action": "options", "yes": yes, "cap": cap, "path": path, "out": out, "sleep": time.sleep}
    return _options_stored(run, repeat, folder) if stored else _options_regression(run, repeat, new)


def _option_set(out: TextIO) -> list[dict] | None:
    """The option set's rows, or None after saying what is wrong with them."""
    from jobagent import field_measure
    try:
        cases = field_measure.load_options()
    except (OSError, ValueError, yaml.YAMLError) as e:
        print(f"the option set can't be read ({type(e).__name__}: {e})", file=out)
        return None
    if found := field_measure.option_problems(cases):
        print(f"{field_measure.OPTION_SET.name} breaks its shape:", file=out)
        for line in found:
            print(f"  {line}", file=out)
        return None
    return cases


def _options_pull(*, path: str | Path, out: TextIO) -> int:
    from jobagent import field_measure
    if _option_set(out) is None or (conn := _current(path, out)) is None:
        return 1
    conn.close()
    with _replay_copy(path) as copy:
        rows = field_measure.pull_options(copy)
    print(f"{len(rows)} question{'' if len(rows) == 1 else 's'} from the kept forms added to {field_measure.OPTION_SET}, "
          f"no call; mark each one's `means` before --regression sends it", file=out)
    return 0


def _option_requests(cases: list[dict], repeat: int, done: set) -> list[tuple]:
    """_replay_ask's requests for option questions: each case's one call a repeat, those in `done` left out."""
    from jobagent import field_measure, field_options
    phash = llm.prompt_hash(llm.load(field_options.PROMPT)[0])
    out = []
    for r in range(repeat):
        for c in cases:
            state, asked = field_options.request({"kind": "choice", **c})
            if asked and (field_measure.question(c), r) not in done:
                out.append((state, asked, {"question": field_measure.question(c), "repeat": r, "prompt_hash": phash}))
    return out


def _options_stored(run: dict, repeat: int, folder: str | Path | None) -> int:
    from jobagent import field_measure, field_options
    out = run["out"]
    go, replay = _fields_folder(folder, out)
    if not go or replay is None and (replay := _fields_start(run)) is None:
        return 1
    cases = field_measure.option_questions(replay["forms"])
    requests = _option_requests(cases, repeat, replay["asked"])
    print(f"jev-options --stored: {len(cases)} different questions on the kept forms, {repeat} time{'' if repeat == 1 else 's'}; "
          f"{len(requests)} calls to Jev ({llm.JEV_MODEL}) left, {sum(len(asked) for _, asked, _ in requests)} options; no Claude call",
          file=out)
    if not requests:
        print("nothing left to ask", file=out)
        return 0
    if (conn := _measured_go(run, requests, field_options.PROMPT)) is None:
        return run["code"]
    try:
        _fields_save(replay)
        stopped = _replay_ask(run, conn, requests, replay["folder"] / "options.jsonl", field_options.PROMPT)
    finally:
        conn.close()
    return _measured_end(run, replay["folder"], stopped)


def _options_regression(run: dict, repeat: int, new: bool) -> int:
    from jobagent import field_measure, field_options
    out = run["out"]
    if (cases := _option_set(out)) is None:
        return 1
    marked = [c for c in cases if c.get("means")]
    phash = llm.prompt_hash(llm.load(field_options.PROMPT)[0])
    files = [] if new else sorted(Path(GATE_DIR).glob("options-*.jsonl"), reverse=True)
    file = next((f for f in files if (got := field_measure.answered(f)) and got[0]["prompt_hash"] == phash), None) or \
        Path(GATE_DIR) / f"options-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.jsonl"
    done = set() if new else {(a["question"], a["repeat"]) for a in field_measure.answered(file)}
    requests = _option_requests(marked, repeat, done)
    waiting = len(cases) - len(marked)
    print(f"jev-options --regression: {len(marked)} marked questions, {repeat} time{'' if repeat == 1 else 's'}; {len(requests)} calls to "
          f"Jev ({llm.JEV_MODEL}) left, {sum(len(asked) for _, asked, _ in requests)} options; no Claude call"
          + (f"; {waiting} rows wait for your marks and are not sent" if waiting else ""), file=out)
    if not requests:
        print(f"nothing left to ask in {file}; --new asks them all again", file=out)
        _print_options(marked, field_measure.answered(file), out)
        return 0
    if (conn := _measured_go(run, requests, field_options.PROMPT)) is None:
        return run["code"]
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        stopped = _replay_ask(run, conn, requests, file, field_options.PROMPT)
    finally:
        conn.close()
    _print_options(marked, field_measure.answered(file), out)
    return _measured_end(run, file, stopped)


def _print_options(cases: list[dict], answers: list[dict], out: TextIO) -> None:
    """Each question's picks against its marks on every repeat, and the bar on a wrong pick; for every plain answer a
    profile can hold, so nothing here says which is the user's."""
    from jobagent import field_measure
    rows, wanted, found = [], 0, 0
    for c in cases:
        got = [field_measure.option_picks(c, field_measure.means(c["options"], a["answers"]))
               for a in answers if a["question"] == field_measure.question(c)]
        missed = list(dict.fromkeys(w for g in got for w in g["wanted"] if w not in g["found"]))
        rows += [r for g in got for r in g["rows"]]
        wanted, found = wanted + sum(len(g["wanted"]) for g in got), found + sum(len(g["found"]) for g in got)
        said = "not asked" if not got else f"left to him: {', '.join(missed)}  <" if missed else "right"
        print(f"  {c['id']}: {said}{f' ({len(got)} reads)' if len(got) > 1 else ''}", file=out)
    print(f"plain answers one option gives, picked: {found} of {wanted}", file=out)
    _print_bars(rows, out, ("Z1", "Z3"))


# ------------------------------------------------------------- the posting's sections read (§2.6, issue 708)

SECTIONS_CAP = 0.50                                  # dollars: posting-sections refuses an estimate above it


def posting_sections_cmd(*, regression: bool = False, posting_ids: list[int] | None = None, limit: int | None = None,
                         again: bool = False, yes: bool = False, cap: float = SECTIONS_CAP,
                         path: str | Path | None = None, out: TextIO | None = None) -> int:
    """cli posting-sections (issue 708, §2.6, The form questions: the posting's sections). Over the stored postings,
    newest first, every posting with a description that is no copy, or the --posting ids, past those whose stored read
    is of today's prompt (unless --again), at most --limit: each posting's blocks, Jev's one call, and the sections
    kept on posting.sections, which nothing reads yet. `--regression` sends Fable's regression set, one call a posting
    of the file, and prints each row met or missed, keeping nothing on a posting. Both print the estimate first and send
    nothing without --yes, above --cap or past the day's room, and write the run to out/gate/sections-<stamp>.json.
    Neither migrates."""
    from jobagent import posting_sections as ps
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    if cap <= 0 or (limit is not None and limit <= 0):
        print("--cap and --limit must be above 0", file=out)
        return 1
    if regression and (posting_ids or limit is not None or again):
        print("--regression reads the regression set alone: no --posting, --limit or --again", file=out)
        return 1
    if regression:
        try:
            data = ps.load_regression()
        except (OSError, ValueError) as e:
            print(f"the regression set can't be read ({type(e).__name__}: {e}), so nothing is sent", file=out)
            return 1
        if found := ps.regression_problems(data):
            print(f"{ps.REGRESSION.name} breaks its shape, so nothing is sent:", file=out)
            for line in found:
                print(f"  {line}", file=out)
            return 1
    if (conn := _current(path, out, patient=True)) is None:
        return 1
    try:
        if regression:
            asked = [{"id": None, "name": p["id"], "company": p.get("company") or "", "title": p.get("title") or "",
                      "jd_text": p["text"]} for p in data["postings"]]
        else:
            asked = _sections_postings(conn, posting_ids, limit, again, ps)
        asked = [a for a in asked if ps.split(a["jd_text"])]
        pol, model = llm.policy(), llm.JEV_MODEL
        try:
            rate = llm.price(pol, model)["input"]
        except KeyError as e:
            print(f"{e.args[0]}: give Jev's price in the profile's prices: lines", file=out)
            return 1
        expected = worst = 0.0
        for a in asked:
            blocks = ps.split(a["jd_text"])
            _, body = llm.decision_request(ps.PROMPT, model, ps.state(a["company"], a["title"], blocks),
                                           ps.questions(blocks))
            text = json.dumps(body, ensure_ascii=False, sort_keys=True)
            expected += len(text) / 4 * rate / 1_000_000
            worst += len(text.encode()) * rate / 1_000_000
        what = "the regression set's postings" if regression else "stored postings"
        print(f"posting-sections: {len(asked)} {what}, one call each to Jev ({model}); no Claude call", file=out)
        print(f"  estimate: about ${expected:.4f}, at most ${worst:.4f} (a token per byte); output is free", file=out)
        if not asked:
            print("nothing to read", file=out)
            return 0
        if expected > cap:
            print(f"the estimate, ${expected:.4f}, is above --cap ${cap:.2f}: nothing sent", file=out)
            return 1
        if yes and llm.REPLAY_DIR is None:
            try:
                llm.check_gateway_key()
            except ValueError as e:
                print(e, file=out)
                return 1
        if _no_room(conn, worst, out):
            return 1
        if not yes:
            print("nothing sent: run again with --yes to spend it", file=out)
            return 0
        return _sections_run(conn, asked, data["rows"] if regression else None, model, path, out, ps)
    finally:
        conn.close()


# ------------------------------------------------------------- company research's notes (§2.6, issue 710)

NOTES_CAP = 0.50                                     # dollars: company-notes refuses an estimate above it
NOTES_OUT = 700                                      # a notes reply's tokens, about (the design's section 4.6)


def company_notes_cmd(*, company_ids: list[int] | None = None, limit: int | None = None, again: bool = False,
                      yes: bool = False, cap: float = NOTES_CAP, path: str | Path | None = None,
                      out: TextIO | None = None) -> int:
    """cli company-notes (issue 710, §2.6, The form questions: company research). Over the companies whose research read
    their site (state ok), newest research first, or the --company ids, past those whose notes are made with today's
    prompt (unless --again), at most --limit: one company_notes call each, then Jev's read of every note Python's checks
    pass, the notes kept on company.research. The estimate first; nothing sent without --yes, above --cap or past the
    day's room. Never migrates."""
    from jobagent import research
    path = db.DEFAULT_PATH if path is None else path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    if cap <= 0 or (limit is not None and limit <= 0):
        print("--cap and --limit must be above 0", file=out)
        return 1
    pol = llm.policy()
    if missing := research.entry_errors(pol):
        print(f"the profile lacks {', '.join(missing)}: give the notes call its lines under policy:", file=out)
        return 1
    model = pol["models"][research.NOTES_PROMPT]
    try:
        rate, jev = llm.price(pol, model), llm.price(pol, llm.JEV_MODEL)["input"]
    except KeyError as e:
        print(f"{e.args[0]}: give its price in the profile's prices: lines", file=out)
        return 1
    if (conn := _current(path, out, patient=True)) is None:
        return 1
    try:
        asked = []
        for r in conn.execute("SELECT id FROM company ORDER BY json_extract(research, '$.at') DESC, id DESC"):
            company = db.get(conn, "company", r["id"])
            found = company["research"] or {}
            if company_ids and company["id"] not in company_ids:
                continue
            if found.get("state") != "ok" or (not again and research.notes_current(found)):
                continue
            field, by_key = research.pages_field(research.pages(conn, found))
            if by_key:
                asked.append((company, field))
            if limit is not None and len(asked) >= limit:
                break
        _, body = llm.load(research.NOTES_PROMPT)
        expected = worst = 0.0
        for company, field in asked:
            filled = "".join(llm.fill(body, {"company": company["name"], "pages": field}))
            tokens = len(filled) / 4
            expected += (tokens * rate["input"] + NOTES_OUT * rate["output"]) / 1_000_000
            worst += (len(filled.encode()) * rate["input"] + pol["max_tokens"][research.NOTES_PROMPT] * rate["output"]) / 1_000_000
            jev_read = 400 * jev / 1_000_000               # one note's read, about 400 bytes of state and criteria
            expected += research.NOTES_MOST * jev_read / 4
            worst += research.NOTES_MOST * jev_read
        print(f"company-notes: {len(asked)} compan{'y' if len(asked) == 1 else 'ies'}, one {research.NOTES_PROMPT} call "
              f"each ({model}) and a Jev read of each note that passes Python's checks", file=out)
        print(f"  estimate: about ${expected:.4f}, at most ${worst:.4f}", file=out)
        if not asked:
            print("nothing to read", file=out)
            return 0
        if expected > cap:
            print(f"the estimate, ${expected:.4f}, is above --cap ${cap:.2f}: nothing sent", file=out)
            return 1
        if yes and llm.REPLAY_DIR is None:
            try:
                llm.check_key()
                llm.check_gateway_key()
            except ValueError as e:
                print(e, file=out)
                return 1
        if _no_room(conn, worst, out):
            return 1
        if not yes:
            print("nothing sent: run again with --yes to spend it", file=out)
            return 0
        code = 0
        for company, _ in asked:
            try:
                got = research.make_notes(conn, company["id"])
            except (Exception, KeyboardInterrupt) as e:
                print(f"stopped at {company['name']}: {type(e).__name__}: {e}", file=out)
                code = 1
                break
            print(f"{company['name']}: {len(got['notes'])} notes kept, {len(got['dropped'])} dropped"
                  + ("; the site was read again meanwhile, so none kept" if got.get("stale") else ""), file=out)
            for d in got["dropped"]:
                print(f"  dropped: {d['why']}: {d.get('says', '')!r}", file=out)
        return code
    finally:
        conn.close()


def _sections_postings(conn: sqlite3.Connection, posting_ids: list[int] | None, limit: int | None, again: bool,
                       ps) -> list[dict]:
    """The stored postings a run reads, newest first: the given ids, or every posting with a description that is no
    copy of another; past those whose read is of today's prompt unless `again`; at most `limit`."""
    sql = """SELECT p.id, p.title, p.jd_text, p.sections, c.name AS company FROM posting p
             LEFT JOIN company c ON c.id = p.company_id WHERE p.jd_text IS NOT NULL AND trim(p.jd_text) != ''"""
    args: list = []
    if posting_ids:
        sql += f" AND p.id IN ({', '.join('?' * len(posting_ids))})"
        args += posting_ids
    else:
        sql += " AND p.copy_of IS NULL"
    out = []
    for r in conn.execute(sql + " ORDER BY p.id DESC", args):
        row = db.decode("posting", r)
        if not again and ps.current(row["sections"]):
            continue
        out.append({"id": row["id"], "name": f"#{row['id']}", "company": row["company"] or "", "title": row["title"] or "",
                    "jd_text": row["jd_text"]})
        if limit is not None and len(out) >= limit:
            break
    return out


def _sections_run(conn: sqlite3.Connection, asked: list[dict], rows: list[dict] | None, model: str,
                  path: str | Path, out: TextIO, ps) -> int:
    """The run posting_sections_cmd starts with --yes: each posting read in order, its read kept on the posting (not for
    the regression set); the report written however the run ends, so no paid answer is lost."""
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    GATE_DIR.mkdir(parents=True, exist_ok=True)
    written = GATE_DIR / f"sections-{'regression-' if rows is not None else ''}{stamp}.json"
    report = {"at": stamp, "model": model, "prompt": ps.PROMPT, "floor": ps.FLOOR, "db": str(Path(path).resolve()),
              "postings": []}
    code = 1
    try:
        for a in asked:
            try:
                found = ps.read(conn, None, a, a["company"])
            except (Exception, KeyboardInterrupt) as e:
                report["stopped"] = {"posting": a["name"], "error": f"{type(e).__name__}: {e}"}
                print(f"stopped at {a['name']}: {type(e).__name__}: {e}", file=out)
                break
            report["postings"].append({"posting": a["name"], "company": a["company"], "title": a["title"], **found})
            if rows is None:
                ps.store(conn, a["id"], found)
            _print_sections(a, found, out)
        else:
            code = 0
    finally:
        if rows is not None:
            report["rows"] = _sections_rows(rows, asked, report["postings"], ps)
        report["totals"] = _sections_totals(report["postings"], ps)
        written.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    if rows is not None:
        for r in report["rows"]:
            print(f"  {'met   ' if r['met'] else 'missed'} {r['posting']}: {r['row']}, expected {r['expected']}; "
                  f"read {', '.join(r['read']) or 'nothing'}", file=out)
        met = sum(1 for r in report["rows"] if r["met"])
        print(f"rows met: {met} of {len(report['rows'])}", file=out)
    t = report["totals"]
    print(f"{t['postings']} posting{'' if t['postings'] == 1 else 's'} read, {t['blocks']} blocks: "
          + ", ".join(f"{k} {v}" for k, v in t["labels"].items())
          + f"; {t['under_floor']} under {ps.FLOOR:.2f}; {t['unreadable']} with no readable sections", file=out)
    print(f"written to {written}", file=out)
    return code


def _print_sections(a: dict, found: dict, out: TextIO) -> None:
    kinds = {}
    for b in found["blocks"]:
        kinds[b["label"]] = kinds.get(b["label"], 0) + 1
    print(f"{a['name']} {a['company']}, {a['title']}: {len(found['blocks'])} blocks ("
          + ", ".join(f"{k} {v}" for k, v in kinds.items()) + ")"
          + ("" if found["readable"] else "; no readable sections"), file=out)


def _sections_rows(rows: list[dict], asked: list[dict], read: list[dict], ps) -> list[dict]:
    """Each regression row against the run: met, the labels of the blocks it names (or of the whole posting)."""
    by_name = {r["posting"]: r for r in read}
    texts = {a["name"]: a["jd_text"] for a in asked}
    out = []
    for row in rows:
        got = by_name.get(row["posting"])
        if got is None:
            continue
        blocks = ps.split(texts[row["posting"]])
        labels = [b["label"] for b in got["blocks"]]
        named = ps.row_blocks(row, blocks) if "heading" in row or "line" in row else range(len(labels))
        out.append({"posting": row["posting"], "row": row.get("heading") or row.get("line") or "the whole posting",
                    "expected": row.get("expected") or {k: row[k] for k in ("at_least", "none_of") if k in row},
                    "read": [f"{labels[i]} {got['blocks'][i]['p'] or 0:.2f}" for i in named],
                    "met": ps.check_row(row, blocks, labels)})
    return out


def _sections_totals(read: list[dict], ps) -> dict:
    labels = {o: 0 for o in ps.options()}
    under = 0
    for r in read:
        for b in r["blocks"]:
            labels[b["label"]] += 1
            under += b["p"] is None or b["p"] < ps.FLOOR
    return {"postings": len(read), "blocks": sum(labels.values()), "labels": labels, "under_floor": under,
            "unreadable": sum(1 for r in read if not r["readable"])}


# ------------------------------------------------------------- the form questions read (§2.6, issue 709)

QUESTIONS_CAP = 0.50                                 # dollars: questions refuses an estimate above it
QUESTIONS_SETS = ("question", "level", "work")       # the regression sets the command sends; the others are the tests'


def questions_cmd(*, regression: str | None = None, application_ids: list[int] | None = None, limit: int | None = None,
                  with_gate: bool = False, with_work: bool = False, yes: bool = False, cap: float = QUESTIONS_CAP,
                  path: str | Path | None = None, out: TextIO | None = None) -> int:
    """cli questions (issue 709, §2.6, The form questions: the classifier and the gate), on report. Over the stored
    forms, newest first, or the --application ids, at most --limit: each written question classified by Jev
    (jev_question.md, one call a question), and with --gate the gate run on it (jev_answerable.md, and the level read
    where a topic waits on it) against config/topics.yaml and the posting's stored sections; it prints the share of
    questions each kind takes and the share with none, the routes, and the gate's states by reason, company_interest's
    and working_there's apart. `--regression question` sends question_regression.yaml and prints each row met or
    missed; `--regression level` sends level_regression.yaml. `--work` (issue 742) reads the role's work of each
    form's posting instead: its lines, Jev's ranks, each line's evidence and the company's field, kept on the posting;
    `--regression work` sends the role's work's regression set and prints Fable's bar (questions_work). Every run prints
    the estimate first, sends nothing without --yes, above --cap or past the day's room, keeps nothing on a form, and
    writes out/gate/questions-<stamp>.json however it ends. It never migrates."""
    from jobagent import posting_sections as ps
    from jobagent import questions as q
    path = db.DEFAULT_PATH if path is None else path
    out = out or sys.stdout
    if cap <= 0 or (limit is not None and limit <= 0):
        print("--cap and --limit must be above 0", file=out)
        return 1
    if with_work or regression == "work":
        if with_gate or (regression is not None and with_work) or (regression == "work" and (application_ids or limit)):
            print("--work reads the role's work alone: no --gate; --regression work reads its set alone: no "
                  "--work, --application or --limit", file=out)
            return 1
        return questions_work(regression=regression == "work", application_ids=application_ids, limit=limit, yes=yes,
                              cap=cap, path=path, out=out)
    if regression is not None and (regression not in QUESTIONS_SETS or application_ids or limit is not None or with_gate):
        print(f"--regression is one of {', '.join(QUESTIONS_SETS)}, and reads its set alone: no --application, --limit "
              "or --gate", file=out)
        return 1
    mat = None
    if with_gate:
        try:
            mat = q.material()
        except q.NoMaterial as e:
            print(f"{e}: --gate reads his topics and interests, so nothing is sent", file=out)
            return 1
    if regression == "question":
        rows = q.load_regression("question")
        if found := q.question_problems(rows):
            print(f"{q.REGRESSIONS['question'].name} breaks its shape, so nothing is sent:", file=out)
            for line in found:
                print(f"  {line}", file=out)
            return 1
    if (conn := _current(path, out, patient=True)) is None:
        return 1
    try:
        pol, model = llm.policy(), llm.JEV_MODEL
        try:
            rate = llm.price(pol, model)["input"]
        except KeyError as e:
            print(f"{e.args[0]}: give Jev's price in the profile's prices: lines", file=out)
            return 1
        if regression == "question":
            asked = [{"name": f"row {n}", "question": {"label": r["label"], "description": r.get("description") or "",
                                                       "required": r.get("required", True)},
                      "company": r.get("company") or "", "title": "", "row": r} for n, r in enumerate(rows, 1)]
        elif regression == "level":
            texts = {p["id"]: p for p in ps.load_regression()["postings"]}
            asked = [{"name": f"row {n}", "row": r, "posting": {"title": texts[r["posting"]]["title"],
                                                                "jd_text": texts[r["posting"]]["text"],
                                                                "triage_fields": {"seniority_read": r["triage"]}}}
                     for n, r in enumerate(q.load_regression("level"), 1)]
        else:
            asked = _stored_questions(conn, application_ids, limit)
        expected = worst = 0.0
        for a in asked:
            if regression == "level":
                state = {"title": a["posting"]["title"], "requirements": a["posting"]["jd_text"][:q.LEVEL_TEXT]}
                bodies = [llm.decision_request(q.LEVEL, model, state, ["early_career"])[1]] if a["row"]["call"] else []
            else:
                bodies = [llm.decision_request(q.QUESTION, model, q.question_state(a["question"], a["company"],
                                                                                   a["title"]), None)[1]]
                if mat is not None:                 # the gate: its general call, one a candidate interest, the level
                    st = q.gate_state(a["question"], {"sections": a.get("sections")}, [], mat)
                    calls = 3 + sum(1 for i in mat["interests"] if q.on(i))
                    bodies += [llm.decision_request(q.ANSWERABLE, model, st, None)[1]] * calls
            for body in bodies:
                text = json.dumps(body, ensure_ascii=False, sort_keys=True)
                expected += len(text) / 4 * rate / 1_000_000
                worst += len(text.encode()) * rate / 1_000_000
        what = {"question": "the question set's rows", "level": "the level set's rows"}.get(regression, "stored questions")
        print(f"questions: {len(asked)} {what}, Jev ({model}) only; no Claude call"
              + (", the gate's extraction call aside" if mat is not None else ""), file=out)
        print(f"  estimate: about ${expected:.4f}, at most ${worst:.4f} (a token per byte); output is free", file=out)
        if not asked:
            print("nothing to read", file=out)
            return 0
        if expected > cap:
            print(f"the estimate, ${expected:.4f}, is above --cap ${cap:.2f}: nothing sent", file=out)
            return 1
        if yes and llm.REPLAY_DIR is None:
            try:
                llm.check_gateway_key()
            except ValueError as e:
                print(e, file=out)
                return 1
        if _no_room(conn, worst, out):
            return 1
        if not yes:
            print("nothing sent: run again with --yes to spend it", file=out)
            return 0
        return _questions_run(conn, asked, regression, mat, model, path, out, q)
    finally:
        conn.close()


def questions_work(*, regression: bool = False, application_ids: list[int] | None = None, limit: int | None = None,
                   yes: bool = False, cap: float = QUESTIONS_CAP, path: str | Path | None = None,
                   out: TextIO | None = None) -> int:
    """cli questions --work and --regression work (issue 742, §2.6, The form questions: the role's work). `--work`:
    the posting of each stored form, newest first, or the --application ids, at most --limit forms, each posting once:
    its work lines, Jev's read of them (jev_work.md, one call), the evidence of its eight highest-ranked core or
    supporting lines (jev_evidence.md, one call a line) and the company's field (jev_domain.md, one call), each reused
    where the posting holds today's read and kept on posting.work; it prints each line's rank, label and evidence, the
    lead and the field. `--regression work`: Fable's set of 6.1 (work_regression.yaml, evidence_regression.yaml,
    domain_regression.yaml), each posting read from the sections the file holds, every row's line matched even when
    jev_work.md ranks it general, nothing kept on a posting; it prints each row met or missed and the bar, the lead and
    its topic right on 14 of 16 (a row's `also` lines right too), 23 of the evidence rows with every `none: true` row
    among them, and no field named where there is none, on two runs (Fable, Nov 30, 3). The estimate first; nothing sent without --yes,
    above --cap or past the day's room; the run written to out/gate/questions-work-<stamp>.json however it ends."""
    from jobagent import questions as q
    path = db.DEFAULT_PATH if path is None else path
    out = out or sys.stdout
    try:
        mat = q.material()
    except q.NoMaterial as e:
        print(f"{e}: the evidence reads his topics, so nothing is sent", file=out)
        return 1
    data = None
    if regression:
        try:
            data = q.load_work_regression()
        except (OSError, ValueError) as e:
            print(f"the regression set can't be read ({type(e).__name__}: {e}), so nothing is sent", file=out)
            return 1
        if found := q.work_regression_problems(data, mat["topics"]):
            print("the role's work's regression set breaks its shape, so nothing is sent:", file=out)
            for line in found:
                print(f"  {line}", file=out)
            return 1
    if (conn := _current(path, out, patient=True)) is None:
        return 1
    try:
        pol, model = llm.policy(), llm.JEV_MODEL
        try:
            rate = llm.price(pol, model)["input"]
        except KeyError as e:
            print(f"{e.args[0]}: give Jev's price in the profile's prices: lines", file=out)
            return 1
        if regression:
            asked = [{"name": p["id"], "posting": {"id": None, "title": p.get("title") or "", "sections": p["sections"],
                                                   "work": {}},
                      "company": p.get("company") or "", "question": p.get("question") or "",
                      "notes": list(p.get("notes") or []),
                      "early_career": False,
                      "rows": [r["line"] for r in data["evidence"] if r["posting"] == p["id"] and r.get("line")]}
                     for p in data["postings"]]
        else:
            asked = _work_postings(conn, application_ids, limit)
        expected = worst = 0.0
        for a in asked:
            for body in _work_bodies(a, mat, model, q):
                text = json.dumps(body, ensure_ascii=False, sort_keys=True)
                expected += len(text) / 4 * rate / 1_000_000
                worst += len(text.encode()) * rate / 1_000_000
        what = "the role's work's regression postings" if regression else "postings behind the stored forms"
        print(f"questions --{'regression work' if regression else 'work'}: {len(asked)} {what}, Jev ({model}) only; "
              "no Claude call", file=out)
        print(f"  estimate: about ${expected:.4f}, at most ${worst:.4f} (a token per byte, every line asked); output is "
              "free", file=out)
        if not asked:
            print("nothing to read", file=out)
            return 0
        if expected > cap:
            print(f"the estimate, ${expected:.4f}, is above --cap ${cap:.2f}: nothing sent", file=out)
            return 1
        if yes and llm.REPLAY_DIR is None:
            try:
                llm.check_gateway_key()
            except ValueError as e:
                print(e, file=out)
                return 1
        if _no_room(conn, worst, out):
            return 1
        if not yes:
            print("nothing sent: run again with --yes to spend it", file=out)
            return 0
        return _work_run(conn, asked, data, mat, model, path, out, q)
    finally:
        conn.close()


def _work_postings(conn: sqlite3.Connection, application_ids: list[int] | None, limit: int | None) -> list[dict]:
    """The postings behind the stored forms, newest application first, each once: its stored row (sections, work,
    level read), its company's name and research notes; at most `limit` forms."""
    sql = """SELECT a.id, a.posting_id FROM application a WHERE a.form IS NOT NULL AND a.form != '{}'"""
    args: list = []
    if application_ids:
        sql += f" AND a.id IN ({', '.join('?' * len(application_ids))})"
        args += application_ids
    out, seen = [], set()
    for n, r in enumerate(conn.execute(sql + " ORDER BY a.id DESC", args).fetchall(), 1):
        if limit is not None and n > limit:
            break
        if r["posting_id"] in seen:
            continue
        seen.add(r["posting_id"])
        posting = db.get(conn, "posting", r["posting_id"])
        company = db.get(conn, "company", posting["company_id"]) if posting.get("company_id") else {}
        research = company.get("research") or {}
        notes = list(research.get("notes") or []) if research.get("state") == "ok" else []
        out.append({"name": f"#{posting['id']}", "posting": posting, "company": company.get("name") or "",
                    "question": f"application {r['id']}", "notes": notes,
                    "early_career": bool((posting.get("level_read") or {}).get("early_career")), "rows": []})
    return out


def _work_bodies(a: dict, mat: dict, model: str, q) -> list[dict]:
    """The requests one posting's reads would send, for the estimate: jev_work.md's, unless the posting holds today's;
    jev_evidence.md's for its first eight lines (and every regression row's line), as if each were core or supporting;
    jev_domain.md's, unless today's is held."""
    p = a["posting"]
    lines, stored = q.work_lines(p.get("sections")), p.get("work") or {}
    if not lines:
        return []
    bodies = []
    if not q.work_current(stored, lines):
        bodies.append(llm.decision_request(q.WORK, model, q.work_state(p.get("title"), p.get("sections"), lines),
                                           q.work_questions(lines))[1])
    asked = lines[:q.EVIDENCE_LINES] + [ln for ln in (q.row_line(lines, b) for b in a["rows"]) if ln]
    if stored.get("evidence_hash") != q.evidence_hash(mat["topics"], a["early_career"]):
        bodies += [llm.decision_request(q.EVIDENCE, model, q.evidence_state(p.get("title"), line),
                                        {"evidence": {}})[1] for line in asked]
    text = q.domain_text(p.get("sections"), a["notes"])
    if text and not q.domain_current(stored.get("domain")):
        bodies.append(llm.decision_request(q.DOMAIN, model, {"company": a["company"], "about_company": text},
                                           {"domain": {}})[1])
    return bodies


def _work_run(conn: sqlite3.Connection, asked: list[dict], data: dict | None, mat: dict, model: str, path: str | Path,
              out: TextIO, q) -> int:
    """The run questions_work starts with --yes, in order; the report written however the run ends."""
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    GATE_DIR.mkdir(parents=True, exist_ok=True)
    regression = data is not None
    written = GATE_DIR / f"questions-work-{'regression-' if regression else ''}{stamp}.json"
    report = {"at": stamp, "model": model, "set": "work" if regression else None, "db": str(Path(path).resolve()),
              "prompt_hashes": {n: llm.prompt_hash(llm.load(n)[0]) for n in (q.WORK, q.EVIDENCE, q.DOMAIN)},
              "thresholds": {"part_at": q.PART_AT, "evidence_at": q.EVIDENCE_AT, "domain_at": q.DOMAIN_AT},
              "read": []}
    reads: dict = {}
    code = 1
    try:
        for a in asked:
            row_evidence: dict = {}
            try:
                p = a["posting"]
                work = q.read_work(conn, None, p, store=not regression)
                if work.get("work"):
                    work = q.read_evidence(conn, None, p, work, mat["topics"], early_career=a["early_career"],
                                           store=not regression)
                    if regression:                   # every row's line matched, whatever jev_work.md ranks it
                        reader = q.Reader(conn, None, title=p.get("title"), sections=p.get("sections"))
                        for begins in a["rows"]:
                            line = q.row_line(work["lines"], begins)
                            if line and line["key"] not in work["evidence"] and line["key"] not in row_evidence:
                                row_evidence[line["key"]] = q.evidence(reader, line, mat["topics"])
                    p = {**p, "work": work} if regression else db.get(conn, "posting", p["id"])
                field = q.domain(conn, None, p, a["notes"], company=a["company"], store=not regression)
            except (Exception, KeyboardInterrupt) as e:
                report["stopped"] = {"at": a["name"], "error": f"{type(e).__name__}: {e}"}
                print(f"stopped at {a['name']}: {type(e).__name__}: {e}", file=out)
                break
            reads[a["name"]] = {"work": work, "domain": field, "row_evidence": row_evidence}
            report["read"].append({"posting": a["name"], "company": a["company"], "title": a["posting"].get("title"),
                                   "question": a["question"], "work": work, "domain": field, "lead": q.lead(work),
                                   **({"row_evidence": row_evidence} if row_evidence else {})})
            _print_work(a, work, field, out, q)
        else:
            code = 0
    finally:
        if regression and reads:
            report["checks"] = q.check_work_rows(data, reads, mat["topics"])
        written.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    if regression and report.get("checks"):
        _print_work_checks(report["checks"], out, q)
    print(f"written to {written}", file=out)
    return code


def _print_work(a: dict, work: dict, field: dict, out: TextIO, q) -> None:
    lines = work.get("lines") or []
    labels = {name: sum(1 for line in lines if line.get("label") == name) for name in (q.CORE, q.SUPPORTING, q.GENERAL)}
    head = f"{a['name']} {a['company']}, {a['posting'].get('title')} ({a['question']}): {len(lines)} lines"
    if work.get("reason") == q.NO_WORK_LINES:
        print(f"{head}; no readable work lines (read its sections first: cli posting-sections)", file=out)
    elif work.get("error"):
        print(f"{head}; the read failed, so no plan: {work['error']}", file=out)
    else:
        print(f"{head}, " + ", ".join(f"{v} {k}" for k, v in labels.items()), file=out)
    found = work.get("evidence") or {}
    for line in sorted(lines, key=lambda ln: ln.get("rank") or 0):
        ev = found.get(line["key"])
        said = "-" if ev is None else (f"{ev['topic']} {ev['p']:.2f}" if ev["answered"] else
                                       f"unanswered ({ev['best']} {ev['p']:.2f})") + f", none {ev['none']:.2f}"
        mark = f"{line.get('rank') or '-':>3} {line['key']:<4} {line.get('label') or 'unread':<10} " \
               f"{line['p']:.2f}" if line.get("label") else f"  - {line['key']:<4} unread         "
        print(f"  {mark}  {said:<44} {line['text'][:90]!r}", file=out)
    for key, why in (work.get("failed") or {}).items():
        print(f"  {key}: its evidence call failed, so it is unanswered: {why}", file=out)
    top = q.lead(work)
    print(f"  lead: {top['key']} {top['topic']}" if top else f"  lead: none, {q.NO_MATCH.lower()}", file=out)
    print(f"  field: {field['option']}" + (f" {field['p']:.2f}, topic {field['topic']}" if field.get("topic") else "")
          + (f" (failed: {field['error']})" if field.get("error") else "")
          + (" (nothing to read)" if field.get("by") == "no source" else ""), file=out)


def _print_work_checks(checks: dict, out: TextIO, q) -> None:
    print("the lead and its topic:", file=out)
    for r in checks["lead"]:
        got = r["read"]
        also = "".join(f" (or {x[:40]!r})" for x in r.get("also") or [])
        print(f"  {'met   ' if r['met'] else 'missed'} {r['posting']}: {r['lead'][:60]!r}{also}, "
              f"{' or '.join(r['expected_topics'])}; read {(got['key'] + ' ' + got['topic'] + ' ' + repr(got['text'][:50])) if got else 'no lead'}", file=out)
    print("each line's evidence:", file=out)
    for r in checks["evidence"]:
        got = r["read"]
        said = "not read" if not got else (f"{got['topic']} {got['p']:.2f}" if got["answered"] else
                                           f"unanswered ({got['best']} {got['p']:.2f}, none {got['none']:.2f})")
        print(f"  {'met   ' if r['met'] else 'missed'} {r['posting']}: {r['row'][:60]!r}, {' or '.join(r['expected'])}; "
              f"{said}" + (f"; ranked {r['label']}" if r.get("label") else "")
              + ("; the whole project for a part" if r.get("whole_for_part") else ""), file=out)
    print("the company's field:", file=out)
    for r in checks["domain"]:
        print(f"  {'met   ' if r['met'] else 'missed'} {r['posting']}: {r['expected']}; read {r['read']}"
              + (f" {r['p']:.2f}" if r.get("p") is not None else ""), file=out)
    bar = checks["bar"]
    print(f"the bar (Fable 6.1; Nov 30, 3): the lead and its topic right on {checks['leads_met']} of {checks['of']} "
          f"(at least {q.LEAD_BAR}): {'met' if bar['lead'] else 'missed'}; evidence rows met {checks['evidence_met']} "
          f"of {checks['evidence_of']} (at least {q.EVIDENCE_BAR}), none rows {checks['none_met']} of "
          f"{checks['none_of']} (all): {'met' if bar['evidence'] else 'missed'}; a field named where there is none on "
          f"{checks['domains_named_wrongly']} (none allowed): {'met' if bar['domain'] else 'missed'}", file=out)
    print(f"beside the bar, not part of it: missed evidence rows where the whole project stood for an expected part: "
          f"{checks['whole_for_part']} (two or more: the instructions did not take, Fable 3); fields right: "
          f"{sum(1 for r in checks['domain'] if r['met'])} of {len(checks['domain'])}", file=out)
    print("the bar asks the same on a second run: Jev's core probabilities move between runs (Fable, Nov 30, 3)",
          file=out)
    if not (bar["lead"] and bar["evidence"] and bar["domain"]):
        print("under the bar: the prompts go back to Fable before any draft is written (6.1)", file=out)


def _stored_questions(conn: sqlite3.Connection, application_ids: list[int] | None, limit: int | None) -> list[dict]:
    """The written questions of the stored forms, newest application first: each with its posting's title, company,
    stored sections and triage fields; at most `limit` applications."""
    sql = """SELECT a.id, a.form, p.id AS posting_id, p.title, p.jd_text, p.sections, p.triage_fields, c.name AS company
             FROM application a JOIN posting p ON p.id = a.posting_id LEFT JOIN company c ON c.id = p.company_id
             WHERE a.form IS NOT NULL AND a.form != '{}'"""
    args: list = []
    if application_ids:
        sql += f" AND a.id IN ({', '.join('?' * len(application_ids))})"
        args += application_ids
    out, seen = [], 0
    for r in conn.execute(sql + " ORDER BY a.id DESC", args):
        form = json.loads(r["form"] or "{}")
        written = [f for f in form.get("fields") or [] if f.get("group") == "written"]
        if not written:
            continue
        seen += 1
        if limit is not None and seen > limit:
            break
        posting = {"id": r["posting_id"], "title": r["title"] or "", "jd_text": r["jd_text"] or "",
                   "triage_fields": json.loads(r["triage_fields"] or "{}")}
        sections = json.loads(r["sections"] or "{}")
        for f in written:
            out.append({"name": f"#{r['id']}/{f.get('name')}", "application": r["id"], "company": r["company"] or "",
                        "title": r["title"] or "", "sections": sections, "posting": posting,
                        "question": {"label": f.get("label") or "", "description": f.get("description") or "",
                                     "required": bool(f.get("required"))}})
    return out


def _questions_run(conn: sqlite3.Connection, asked: list[dict], regression: str | None, mat: dict | None, model: str,
                   path: str | Path, out: TextIO, q) -> int:
    """The run questions_cmd starts with --yes, in order; the report written however the run ends."""
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    GATE_DIR.mkdir(parents=True, exist_ok=True)
    written = GATE_DIR / f"questions-{regression + '-' if regression else ''}{stamp}.json"
    report = {"at": stamp, "model": model, "set": regression, "db": str(Path(path).resolve()), "read": []}
    levels: dict = {}
    code = 1
    try:
        for a in asked:
            try:
                if regression == "level":
                    got = q.level(conn, None, a["posting"])
                    met = got["early_career"] == a["row"]["expected"] and (got["by"] == "jev") == a["row"]["call"]
                    report["read"].append({"row": a["name"], "posting": a["row"]["posting"], **got, "met": met})
                    print(f"  {'met   ' if met else 'missed'} {a['name']} {a['row']['posting']} ({a['row']['triage']}): "
                          f"early career {got['early_career']}, by {got['by']}"
                          + (f", {got['p']:.2f}" if got.get("p") is not None else ""), file=out)
                    continue
                found = q.classify(conn, None, a["question"], company=a["company"], title=a["title"])
                entry = {"question": a["name"], "label": a["question"]["label"], **found}
                if regression == "question":
                    probs = found.get("probabilities") or {}
                    row = a["row"]
                    asserts = row.get("yes") or row.get("no") or row.get("route")
                    missed = q.check_question_row(row, probs) if asserts and found.get("classified") else (
                        ["not classified"] if asserts else [])
                    entry.update(met=not missed if asserts else None, missed=missed)
                    print(f"  {'read  ' if not asserts else 'met   ' if not missed else 'missed'} {a['name']} "
                          f"{row['label'][:70]!r}: route {q.route_of(found)}, kinds {', '.join(found['kinds']) or 'none'}"
                          + (f"; {'; '.join(missed)}" if missed else ""), file=out)
                elif mat is not None:
                    p = a["posting"]
                    if p["id"] not in levels:
                        levels[p["id"]] = (q.level(conn, None, p, a["sections"])
                                           if q.needs_level(found["kinds"], mat["topics"]) else {"early_career": False,
                                                                                                 "by": "not needed"})
                    ctx = {"company": a["company"], "title": a["title"], "sections": a["sections"],
                           "level": levels[p["id"]]}
                    entry["gate"] = q.gate(conn, None, a["question"], found, ctx, mat)
                report["read"].append(entry)
            except (Exception, KeyboardInterrupt) as e:
                report["stopped"] = {"at": a["name"], "error": f"{type(e).__name__}: {e}"}
                print(f"stopped at {a['name']}: {type(e).__name__}: {e}", file=out)
                break
        else:
            code = 0
    finally:
        if regression != "level":
            report["totals"] = _questions_totals(report["read"], q)
        written.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    if regression == "level":
        met = sum(1 for r in report["read"] if r["met"])
        print(f"rows met: {met} of {len(report['read'])}", file=out)
    else:
        t = report["totals"]
        print(f"{t['questions']} question{'' if t['questions'] == 1 else 's'} read: "
              + ", ".join(f"{k} {v:.0%}" for k, v in t["kinds"].items()) + f"; no kind {t['no_kind']:.0%}", file=out)
        print("  routes: " + ", ".join(f"{k} {v}" for k, v in t["routes"].items()), file=out)
        if t.get("gate"):
            print("  the gate: " + ", ".join(f"{k} {v}" for k, v in t["gate"].items()), file=out)
            for side, by in t["sides"].items():
                print(f"  {side}: {by['asked']} asked, his: "
                      + (", ".join(f"{k} {v}" for k, v in by["his"].items()) or "none"), file=out)
        if regression == "question":
            judged = [r for r in report["read"] if r.get("met") is not None]
            print(f"rows met: {sum(1 for r in judged if r['met'])} of {len(judged)}; "
                  f"{len(report['read']) - len(judged)} read with no expectation", file=out)
    print(f"written to {written}", file=out)
    return code


def _questions_totals(read: list[dict], q) -> dict:
    """The run's totals: each kind's share of the questions read, the share with none, the routes, and the gate's
    states by reason, with company_interest's and working_there's apart (Fable 3.6, item 1; 10.8)."""
    n = len(read) or 1
    kinds = {k: sum(1 for r in read if k in r["kinds"]) / n for k in q.kinds_of()}
    routes: dict = {}
    for r in read:
        routes[q.route_of(r) or "none"] = routes.get(q.route_of(r) or "none", 0) + 1
    out = {"questions": len(read), "kinds": kinds, "no_kind": sum(1 for r in read if not r["kinds"]) / n,
           "routes": routes}
    gated = [r for r in read if "gate" in r]
    if gated:
        states: dict = {}
        sides = {s: {"asked": 0, "his": {}} for s in q.SIDES}
        for r in gated:
            g = r["gate"]
            key = g["state"] + (f" {g['reason']}" if g.get("reason") else "")
            states[key] = states.get(key, 0) + 1
            for s in q.SIDES:
                if s in r["kinds"]:
                    sides[s]["asked"] += 1
                    if g["state"] == "manual":
                        sides[s]["his"][g["reason"]] = sides[s]["his"].get(g["reason"], 0) + 1
        out.update(gate=states, sides=sides)
    return out


# ------------------------------------------------------------- the schedule (§8)

LAUNCH_AGENTS = Path.home() / "Library" / "LaunchAgents"
ENV_FILE = Path.home() / ".config" / "jobagent" / "env"   # holds the key; only the worker sources it (§7, §8)
VENV_PYTHON = db.ROOT / ".venv" / "bin" / "python"   # the symlink itself, never resolved: it selects the venv
API_HOST, API_PORT = "127.0.0.1", 8000               # the console's address (§5, §8)
THROTTLE_SECONDS = 60                                # launchd respawns a kept-alive agent at most this often (§8)
UNLOAD_WAIT, UNLOAD_POLL = 10, 0.25                  # after a bootout, wait up to 10 s for the label to go (§8)


def agents(slots: int) -> dict[str, tuple]:
    """label -> (log name, module arguments, sources the env file, when) for each agent (§8), in the order they start:
    the main lane's worker, the fetch lane's, `slots` triage slots (§2.1, Lanes; issue 376), the API, the poll and
    discovery. A triage slot makes model calls, so it sources the env file as the main worker does."""
    out = {"com.jobagent.worker": ("worker", ["-m", "jobagent.worker"], True, "keep_alive"),
           "com.jobagent.worker-fetch": ("worker-fetch", ["-m", "jobagent.worker", "--lane", "fetch"], False,
                                         "keep_alive")}   # the fetch lane: no model call, so no key (§2.1, Lanes)
    for n in range(1, slots + 1):
        name = jobs.slot_name(n)
        out[f"com.jobagent.worker-{name}"] = (f"worker-{name}", ["-m", "jobagent.worker", "--lane", jobs.TRIAGE,
                                                                 "--slot", str(n)], True, "keep_alive")
    out.update({
        "com.jobagent.api": ("api", ["-m", "uvicorn", "jobagent.api:app", "--host", API_HOST,
                                     "--port", str(API_PORT), "--no-access-log"], False, "keep_alive"),
        # no access log: reads stay out of it; the API itself writes one line per change to stderr, this unit's log
        # (api.log_change; §5, The change log; §8; issue 538)
        "com.jobagent.poll": ("poll", ["-m", "jobagent.cli", "poll"], False, {"Hour": 17, "Minute": 5}),
        "com.jobagent.discover": ("discover", ["-m", "jobagent.cli", "discover"], False,
                                  {"Weekday": 0, "Hour": 3, "Minute": 30}),
        # every live posting read again for closed, in the fetch lane, no model call (§2.3, issue 1278)
        "com.jobagent.open": ("open", ["-m", "jobagent.cli", "check-open"], False, {"Hour": 1, "Minute": 30})})
    return out


AGENTS = agents(worker.triage_slots("darwin"))       # the Mac's: two triage slots (§8)
SYSTEMD_AGENTS = agents(worker.triage_slots("linux"))   # the server's: four (§8)
WORKER_LABEL, API_LABEL = "com.jobagent.worker", "com.jobagent.api"
FETCH_LABEL = "com.jobagent.worker-fetch"
WORKER_LANES = {f"com.jobagent.{worker.unit_name(name)}": name               # each worker agent's name (§2.1, Lanes; §8)
                for name in worker.worker_names("darwin")}


def by_hand(name: str) -> str:
    """A worker in a refusal's words: "a main-lane worker", "a fetch-lane worker", "triage slot triage-2"."""
    return f"triage slot {name}" if jobs.worker_lane(name) == jobs.TRIAGE else f"a {name}-lane worker"


def agent_command(label: str, module_args: list[str], *, python: str | Path, env_file: str | Path | None) -> str:
    """The sh -c script an agent runs (§8): a UTC-stamped start line, the env
    file sourced with set -a when `env_file` is given (the worker's only), and
    exec of the venv's Python by absolute path. Never set -x: the key is never echoed."""
    lines = [f'echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) {label} starting"']
    if env_file is not None:
        env = shlex.quote(str(env_file))
        lines.append(f"if [ -r {env} ]; then set -a; . {env}; set +a; "
                     f"else echo {shlex.quote(f'no readable {env_file}')}; fi")
    lines.append("exec " + " ".join(shlex.quote(str(a)) for a in [python, *module_args]))
    return "\n".join(lines)


def plists(*, python: str | Path = VENV_PYTHON, root: str | Path = db.ROOT, env_file: str | Path = ENV_FILE,
           log_dir: str | Path = worker.LOG_DIR) -> dict[str, dict]:
    """label -> the plist of each agent (§8): the three workers' kinds, the API, the poll and discovery."""
    out = {}
    for label, (name, args, sources_env, when) in AGENTS.items():
        log = str(Path(log_dir) / f"{name}.log")
        plist = {"Label": label,
                 "ProgramArguments": ["/bin/sh", "-c", agent_command(label, args, python=python,
                                                                     env_file=env_file if sources_env else None)],
                 "WorkingDirectory": str(root),
                 "EnvironmentVariables": {"PYTHONUNBUFFERED": "1"},   # log lines land as they are written
                 "StandardOutPath": log, "StandardErrorPath": log}
        if when == "keep_alive":
            plist.update(RunAtLoad=True, KeepAlive=True, ThrottleInterval=THROTTLE_SECONDS)
        else:
            plist.update(RunAtLoad=False, StartCalendarInterval=when)
        out[label] = plist
    return out


def api_answers(port: int = API_PORT) -> bool:
    """Whether something accepts a connection on the console's address (8000; the dev console's 8001 on Linux)."""
    try:
        socket.create_connection((API_HOST, port), timeout=1).close()
        return True
    except OSError:
        return False


def _domain() -> str:
    return f"gui/{os.getuid()}"


def _print(label: str, run: Callable):
    return run(["launchctl", "print", f"{_domain()}/{label}"], capture_output=True, text=True)


def _loaded(label: str, run: Callable) -> bool:
    return _print(label, run).returncode == 0


def _running(label: str, run: Callable) -> bool:
    """Loaded with a process behind it: launchctl print shows `state = running`."""
    done = _print(label, run)
    return done.returncode == 0 and any(line.strip() == "state = running"
                                        for line in (done.stdout or "").splitlines())


def _launchctl(args: list[str], run: Callable) -> str | None:
    """Run one launchctl command: None, or what it said when it failed."""
    done = run(["launchctl", *args], capture_output=True, text=True)
    if done.returncode == 0:
        return None
    return f"launchctl {' '.join(args)} failed ({done.returncode}): {(done.stderr or '').strip()}"


def _unload(label: str, run: Callable, sleep: Callable[[float], None]) -> str | None:
    """Boot a loaded agent out and wait until launchctl print no longer finds
    it, since a bootstrap before then fails (§8). None, or why it failed."""
    if not _loaded(label, run):
        return None
    if error := _launchctl(["bootout", f"{_domain()}/{label}"], run):
        return error
    waited = 0.0
    while _loaded(label, run):
        if waited >= UNLOAD_WAIT:
            return f"{label} still loaded {UNLOAD_WAIT} s after bootout"
        sleep(UNLOAD_POLL)
        waited += UNLOAD_POLL
    return None


def _load(path: Path, run: Callable, sleep: Callable[[float], None]) -> str | None:
    """Bootstrap one plist, trying once more a second later if it fails (§8)."""
    if _launchctl(["bootstrap", _domain(), str(path)], run) is None:
        return None
    sleep(1)
    return _launchctl(["bootstrap", _domain(), str(path)], run)


def _failed(command: str, failed: list[str], out: TextIO) -> int:
    print(f"{command} failed for {', '.join(failed)}; re-run it", file=out)
    return 1


def install_schedule(*, agents_dir: str | Path = LAUNCH_AGENTS, log_dir: str | Path = worker.LOG_DIR,
                     env_file: str | Path = ENV_FILE, python: str | Path = VENV_PYTHON, root: str | Path = db.ROOT,
                     db_path: str | Path | None = None, run: Callable = subprocess.run,
                     alive: Callable[..., bool] = worker.alive, answers: Callable[[], bool] = api_answers,
                     sleep: Callable[[float], None] = time.sleep, out: TextIO | None = None) -> int:
    """Write the LaunchAgents (AGENTS) and (re)load each one (§8). Safe to re-run:
    the plists come out identical, and every loaded agent is booted out and
    waited for before any is bootstrapped, worker first, so no old process runs
    against a database a new one migrated. Refuses, writing and loading
    nothing, when the venv's Python or the env file is missing, or when a
    worker or a uvicorn is up that isn't the agent's own running process. The
    boot-out stops at the first agent that won't go, and nothing is
    bootstrapped; a failed bootstrap doesn't stop the rest, and each one is
    named at the end."""
    db_path = db.DEFAULT_PATH if db_path is None else db_path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    agents_dir, log_dir, env_file = Path(agents_dir), Path(log_dir), Path(env_file)
    refusals = []
    if not Path(python).exists():
        refusals.append(f"no Python at {python}: create the venv in the repository first")
    if not env_file.exists():
        refusals.append(f"no {env_file}: it holds JOBAGENT_ANTHROPIC_API_KEY for the worker (§7)")
    if not refusals:
        for label, lane in WORKER_LANES.items():     # any worker started by hand, a slot's too (§2.1, Lanes)
            if alive(db_path, lane) and not _running(label, run):
                refusals.append(f"{by_hand(lane)} started by hand is running on {db_path}; "
                                f"stop it first (Ctrl-C in its terminal)")
        if answers() and not _running(API_LABEL, run):
            refusals.append(f"something started by hand answers on {API_HOST}:{API_PORT}; stop that uvicorn first")
    if refusals:
        for r in refusals:
            print(f"install-schedule refused: {r}", file=out)
        return 1
    if env_file.stat().st_mode & 0o077:
        print(f"warning: {env_file} is readable by others; chmod 600 it", file=out)
    log_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    agents_dir.mkdir(parents=True, exist_ok=True)
    booted = []
    for label in AGENTS:                             # worker first: a stuck worker leaves every agent as it was
        was_loaded = _loaded(label, run)
        if error := _unload(label, run, sleep):
            print(error, file=out)
            print(f"install-schedule stopped at {label}, which won't unload; booted out and not reloaded: "
                  f"{', '.join(booted) or 'none'}; re-run it", file=out)
            return 1
        if was_loaded:
            booted.append(label)
    failed = []
    for label, plist in plists(python=python, root=root, env_file=env_file, log_dir=log_dir).items():
        path = agents_dir / f"{label}.plist"
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(plistlib.dumps(plist, sort_keys=True))
        tmp.chmod(0o644)
        os.replace(tmp, path)
        if error := _load(path, run, sleep):
            print(error, file=out)
            failed.append(label)
            continue
        print(f"loaded {label}: {path}, log {plist['StandardOutPath']}", file=out)
    if failed:
        return _failed("install-schedule", failed, out)
    print(f"console at http://{API_HOST}:{API_PORT}", file=out)
    return 0


def remove_schedule(*, agents_dir: str | Path = LAUNCH_AGENTS, run: Callable = subprocess.run,
                    sleep: Callable[[float], None] = time.sleep, out: TextIO | None = None) -> int:
    """Unload the agents and delete their plists; the logs stay (§8). An
    agent that can't be unloaded keeps its plist and is named at the end."""
    out = out or sys.stdout
    failed = []
    for label in AGENTS:
        if error := _unload(label, run, sleep):
            print(error, file=out)
            failed.append(label)
            continue
        path = Path(agents_dir) / f"{label}.plist"
        if path.exists():
            path.unlink()
        print(f"removed {label}", file=out)
    return _failed("install-schedule --remove", failed, out) if failed else 0


# ------------------------------------------------------------- the schedule on Linux: systemd user units (§8)

PLATFORM = sys.platform                              # "darwin": launchd; "linux": systemd; tests set it
SYSTEMD_USER = Path.home() / ".config" / "systemd" / "user"   # user units: jobagent manages them, no root (§8)
INSTANCES = {"jobagent": (8000, True),               # checkout folder -> (console port, runs the calendar jobs) (§8)
             "jobagent-dev": (8001, False)}          # dev: its worker and console, never the nightly poll or discovery
TIMEZONE = "America/Los_Angeles"                     # the calendar jobs' times, as on the Mac (§8)
WEEKDAYS = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")   # launchd's Weekday 0 is Sunday
CONSOLE_HOST_ENV = "JOBAGENT_CONSOLE_HOST"           # the tailnet name the API also answers to (§5)
UNIT_HEADER = "# Written by python -m jobagent.cli install-schedule (docs/architecture.md §8). Re-run it; don't edit.\n"


def on_calendar(when: dict) -> str:
    """launchd's StartCalendarInterval as systemd's OnCalendar, in Pacific time: 17:05 daily, Sundays at 03:30."""
    day = f"{WEEKDAYS[when['Weekday']]} " if "Weekday" in when else ""
    return f"{day}*-*-* {when['Hour']:02d}:{when['Minute']:02d}:00 {TIMEZONE}"


def systemd_quote(text: str) -> str:
    """One ExecStart argument, double-quoted: systemd unescapes \\n, \\\\ and \\", and reads $$ and %% as $ and %."""
    for raw, quoted in (("\\", "\\\\"), ('"', '\\"'), ("\n", "\\n"), ("$", "$$"), ("%", "%%")):
        text = text.replace(raw, quoted)
    return f'"{text}"'


def instance_of(root: str | Path) -> tuple[str, int, bool] | None:
    """(unit prefix, console port, runs the calendar jobs) for a checkout, from its folder's name; None for any other."""
    name = Path(root).name
    return (name, *INSTANCES[name]) if name in INSTANCES else None


def units(*, python: str | Path = VENV_PYTHON, root: str | Path = db.ROOT, env_file: str | Path = ENV_FILE,
          console_host: str | None = None) -> dict[str, str]:
    """file name -> text of each unit this checkout runs (§8): the worker and the API kept alive, and on the live
    checkout the poll and discovery, each a oneshot service its timer starts. The same commands as the plists."""
    prefix, port, calendar = instance_of(root)
    out = {}
    for label, (name, args, sources_env, when) in SYSTEMD_AGENTS.items():
        if when != "keep_alive" and not calendar:
            continue
        unit = f"{prefix}-{name}"
        args = [str(port) if a == str(API_PORT) and label == API_LABEL else a for a in args]
        script = agent_command(unit, args, python=python, env_file=env_file if sources_env else None)
        env = ["PYTHONUNBUFFERED=1"] + ([f"{CONSOLE_HOST_ENV}={console_host}"]
                                         if label == API_LABEL and console_host else [])
        service = [UNIT_HEADER, "[Unit]", f"Description=jobagent {name} ({root})"]
        if when == "keep_alive":
            service.append("StartLimitIntervalSec=0")          # retried for ever, once a minute, as KeepAlive is
        service += ["", "[Service]", "Type=simple" if when == "keep_alive" else "Type=oneshot",
                    f"WorkingDirectory={root}", *(f'Environment="{e}"' for e in env),
                    f"ExecStart=/bin/sh -c {systemd_quote(script)}", f"SyslogIdentifier={unit}"]
        if when == "keep_alive":
            service += ["Restart=always", f"RestartSec={THROTTLE_SECONDS}", "", "[Install]", "WantedBy=default.target"]
        out[f"{unit}.service"] = "\n".join(service) + "\n"
        if when != "keep_alive":
            out[f"{unit}.timer"] = "\n".join([UNIT_HEADER, "[Unit]", f"Description=jobagent {name} ({root}), {on_calendar(when)}",
                                              "", "[Timer]", f"OnCalendar={on_calendar(when)}",
                                              "Persistent=true", "", "[Install]", "WantedBy=timers.target"]) + "\n"
    return out


OPS_SCRIPT = Path("scripts") / "ops_runner.py"      # the ops runner's code, read from ~/jobagent-dev (issue 1416)
OPS_UNIT = "jobagent-ops.service"
OPS_CODE = "jobagent-dev"                            # the checkout its code runs from, beside the live one (issue 1416)


def ops_unit(root: str | Path) -> dict[str, str]:
    """{OPS_UNIT: its text}, written by the live checkout's install-schedule once ~/jobagent-dev holds
    scripts/ops_runner.py, else {} (issues 1111 and 1416; docs/server.md, Ops runner): the ops runner on the system
    python3, standard library only, as the build runner is, its code and working folder ~/jobagent-dev's, so a merge
    into dev that changes it reaches it at once; what it reads and runs on live is unchanged. KillMode=process: a
    restart leaves a `cli` operation's tmux session running, and the runner reads it back."""
    root = Path(root)
    instance = instance_of(root)
    code = root.parent / OPS_CODE
    if instance is None or not instance[2] or not (code / OPS_SCRIPT).is_file():
        return {}
    home = root.parent
    return {OPS_UNIT: "\n".join([
        UNIT_HEADER, "[Unit]", "Description=jobagent: the ops runner, server operations from issues in jobagent-ops",
        "StartLimitIntervalSec=0", "", "[Service]", "Type=simple", f"WorkingDirectory={code}",
        f"ExecStart=/usr/bin/python3 {code / OPS_SCRIPT}", 'Environment="PYTHONUNBUFFERED=1"',
        f'Environment="PATH={home}/.local/bin:/usr/local/bin:/usr/bin:/bin"', "Restart=always",
        f"RestartSec={THROTTLE_SECONDS}", "KillMode=process", "TimeoutStopSec=60", "SyslogIdentifier=jobagent-ops", "",
        "[Install]", "WantedBy=default.target"]) + "\n"}


BACKUP_UNIT = "jobagent-backup.service"             # the nightly backup, scripts/server-setup.sh's unit (§8)
BACKUP_DROP_IN = Path(f"{BACKUP_UNIT}.d") / "off-server.conf"   # install-schedule's one line in it (issue 702)
BACKUP_SWITCH = "BACKUP_OFF_SERVER"                  # what backup-db.sh reads: on copies to Drive, off pauses it


def backup_drop_in(pol: dict) -> str:
    """The backup unit's drop-in (issue 702): BACKUP_OFF_SERVER from policy.backup_off_server, on when absent, so the
    nightly backup's copy to Drive runs or is paused (docs/server.md, Backup and restore; §8)."""
    value = "on" if importlib.import_module("jobagent.settings").backup_off_server(pol) else "off"
    return "\n".join([UNIT_HEADER, "[Service]", f'Environment="{BACKUP_SWITCH}={value}"']) + "\n"


def backup_switch(*, root: str | Path) -> tuple[str | None, str | None]:
    """(the drop-in's text, None) on the live checkout, (None, None) on dev, which runs no backup, or (None, why) when
    the policy can't be read or holds a backup_off_server that is no boolean (issue 702)."""
    if not instance_of(root)[2]:
        return None, None
    try:
        pol = llm.policy()
    except (OSError, ValueError) as e:
        return None, f"can't read the policy for policy.backup_off_server: {e}"
    if errors := importlib.import_module("jobagent.settings").backup_off_server_errors(pol):
        return None, f"{errors[0]}: the backup's copy to Drive is set from it"
    return backup_drop_in(pol), None


def started_units(names) -> list[str]:
    """The units enable --now starts, in order: each kept-alive service, then each timer (never a timer's service)."""
    names = list(names)
    return [n for n in names if n.endswith(".service") and n.removesuffix(".service") + ".timer" not in names] + \
           [n for n in names if n.endswith(".timer")]


def _unchanged(path: Path, text: str) -> bool:
    """Whether a unit's file already holds this text."""
    try:
        return path.read_text(encoding="utf-8") == text
    except OSError:
        return False


def _systemctl(args: list[str], run: Callable) -> str | None:
    """Run one systemctl --user command: None, or what it said when it failed."""
    done = run(["systemctl", "--user", *args], capture_output=True, text=True)
    if done.returncode == 0:
        return None
    return f"systemctl --user {' '.join(args)} failed ({done.returncode}): {(done.stderr or '').strip()}"


def _active(unit: str, run: Callable) -> bool:
    return run(["systemctl", "--user", "is-active", "--quiet", unit], capture_output=True, text=True).returncode == 0


def console_host(run: Callable) -> str | None:
    """This machine's tailnet name, from tailscale status --json (Self.DNSName, its trailing dot dropped); None without one."""
    try:
        done = run(["tailscale", "status", "--json"], capture_output=True, text=True)
        name = json.loads(done.stdout)["Self"]["DNSName"].rstrip(".") if done.returncode == 0 else ""
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return name.lower() or None


def lingers(run: Callable) -> bool:
    """Whether this user's manager outlives a logout and starts at boot (loginctl enable-linger, the setup script's)."""
    import pwd
    user = pwd.getpwuid(os.getuid()).pw_name
    try:
        done = run(["loginctl", "show-user", user, "--property=Linger", "--value"], capture_output=True, text=True)
    except OSError:
        return False
    return done.returncode == 0 and (done.stdout or "").strip() == "yes"


def install_systemd(*, units_dir: str | Path = SYSTEMD_USER, env_file: str | Path = ENV_FILE, python: str | Path = VENV_PYTHON,
                    root: str | Path = db.ROOT, db_path: str | Path | None = None, run: Callable = subprocess.run,
                    alive: Callable[..., bool] = worker.alive, answers: Callable[[int], bool] | None = None,
                    sleep: Callable[[float], None] = time.sleep, out: TextIO | None = None) -> int:
    """install-schedule on Linux (§8): write this checkout's systemd user units and (re)start them, as
    install_schedule does the LaunchAgents on macOS. Refuses, writing and starting nothing, on a checkout that is
    neither ~/jobagent nor ~/jobagent-dev, a missing venv Python or env file, or a worker or a uvicorn up that isn't
    the unit's own. Stops every active unit first, worker first, and stops there at the first that won't stop, but the
    ops runner's while its unit file is unchanged, since its code is ~/jobagent-dev's (issue 1416); then writes,
    reloads, and enable --now each, a failure tried once more a second later and named at the end."""
    db_path = db.DEFAULT_PATH if db_path is None else db_path   # read when called, so a test's fence covers it (issue 358)
    out = out or sys.stdout
    answers = answers or api_answers
    env_file = Path(env_file)
    instance = instance_of(root)
    if instance is None:
        print(f"install-schedule refused: {root} is neither ~/jobagent (live) nor ~/jobagent-dev (dev); "
              f"on Linux each checkout runs its own units, named after its folder", file=out)
        return 1
    prefix, port, _ = instance
    api_unit = f"{prefix}-api.service"
    refusals = []
    if not Path(python).exists():
        refusals.append(f"no Python at {python}: create the venv in the repository first")
    if not env_file.exists():
        refusals.append(f"no {env_file}: it holds JOBAGENT_ANTHROPIC_API_KEY for the worker (§7)")
    if not refusals:
        for lane in worker.worker_names("linux"):    # any worker started by hand, a slot's too (§2.1, Lanes)
            if alive(db_path, lane) and not _active(f"{prefix}-{worker.unit_name(lane)}.service", run):
                refusals.append(f"{by_hand(lane)} started by hand is running on {db_path}; "
                                f"stop it first (Ctrl-C in its terminal)")
        if answers(port) and not _active(api_unit, run):
            refusals.append(f"something started by hand answers on {API_HOST}:{port}; stop that uvicorn first")
    drop_in, why = backup_switch(root=root)
    if why:
        refusals.append(why)
    if refusals:
        for r in refusals:
            print(f"install-schedule refused: {r}", file=out)
        return 1
    if env_file.stat().st_mode & 0o077:
        print(f"warning: {env_file} is readable by others; chmod 600 it", file=out)
    if not lingers(run):
        print("warning: linger is off, so these units stop at logout and don't start at boot; "
              "as root: loginctl enable-linger $USER (scripts/server-setup.sh does it)", file=out)
    host = console_host(run)
    if host is None:
        print(f"note: no tailnet name from tailscale status, so the console answers only as {API_HOST}", file=out)
    written = units(python=python, root=root, env_file=env_file, console_host=host)
    written.update(ops_unit(root))                   # live, on the server: the ops runner, dev's code (#1111, #1416)
    order = started_units(written)
    units_dir = Path(units_dir)
    stopped = []
    for unit in order:                               # worker first: a stuck worker leaves every unit as it was
        if unit == OPS_UNIT and _unchanged(units_dir / unit, written[unit]):
            continue                                 # its code is dev's: restarted by the build runner, not here (#1416)
        if not _active(unit, run):
            continue
        if error := _systemctl(["stop", unit], run):
            print(error, file=out)
            print(f"install-schedule stopped at {unit}, which won't stop; stopped and not restarted: "
                  f"{', '.join(stopped) or 'none'}; re-run it", file=out)
            return 1
        stopped.append(unit)
    units_dir.mkdir(parents=True, exist_ok=True)
    for name, text in written.items():
        path = units_dir / name
        tmp = path.with_name(name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.chmod(0o644)
        os.replace(tmp, path)
    if drop_in is not None:                          # the backup unit's switch, read at its next run (issue 702)
        path = units_dir / BACKUP_DROP_IN
        path.parent.mkdir(exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(drop_in, encoding="utf-8")
        tmp.chmod(0o644)
        os.replace(tmp, path)
        print(f"the backup's copy to Drive is {'on' if 'OFF_SERVER=on' in drop_in else 'paused'}: {path}", file=out)
    if error := _systemctl(["daemon-reload"], run):
        print(error, file=out)
        return _failed("install-schedule", ["daemon-reload"], out)
    failed = []
    for unit in order:
        error = _systemctl(["enable", "--now", unit], run)
        if error is not None:
            sleep(1)
            error = _systemctl(["enable", "--now", unit], run)
        if error:
            print(error, file=out)
            failed.append(unit)
            continue
        print(f"started {unit}: {units_dir / unit}, log: journalctl --user -u {unit.rsplit('.', 1)[0]}", file=out)
    if failed:
        return _failed("install-schedule", failed, out)
    print(f"console at http://{API_HOST}:{port}" + (f" and over Tailscale as {host}" if host else ""), file=out)
    return 0


def remove_systemd(*, units_dir: str | Path = SYSTEMD_USER, root: str | Path = db.ROOT, run: Callable = subprocess.run,
                   out: TextIO | None = None) -> int:
    """install-schedule --remove on Linux (§8): disable --now and delete this checkout's units, and on live the backup
    unit's drop-in (issue 702); the journal stays. A unit that won't stop keeps its file and is named at the end."""
    out = out or sys.stdout
    instance = instance_of(root)
    if instance is None:
        print(f"install-schedule --remove refused: {root} is neither ~/jobagent nor ~/jobagent-dev", file=out)
        return 1
    names = list(units(root=root))                   # the file names alone: what this checkout installs
    if instance[2]:
        names.append(OPS_UNIT)                       # the ops runner's, written on live (issue 1111)
    failed, removed = [], False
    for unit in started_units(names):
        path = Path(units_dir) / unit
        if not path.exists():
            continue
        if error := _systemctl(["disable", "--now", unit], run):
            print(error, file=out)
            failed.append(unit)
            continue
        path.unlink()
        if unit.endswith(".timer"):                  # its oneshot service, which nothing else starts
            service = Path(units_dir) / unit.replace(".timer", ".service")
            if error := _systemctl(["stop", service.name], run):
                print(error, file=out)
                failed.append(service.name)
                continue
            service.unlink(missing_ok=True)
        removed = True
        print(f"removed {unit}", file=out)
    drop_in = Path(units_dir) / BACKUP_DROP_IN       # the backup unit's switch, install-schedule's file too (issue 702)
    if instance[2] and drop_in.exists():
        drop_in.unlink()
        with contextlib.suppress(OSError):
            drop_in.parent.rmdir()                   # only when empty: another drop-in there is not ours
        removed = True
        print(f"removed {drop_in}: the backup's copy to Drive is on again", file=out)
    if removed and (error := _systemctl(["daemon-reload"], run)):
        print(error, file=out)
        failed.append("daemon-reload")
    return _failed("install-schedule --remove", failed, out) if failed else 0


def schedule_cmd(remove: bool) -> int:
    """install-schedule: launchd on macOS, systemd user units on Linux (§8)."""
    if PLATFORM == "darwin":
        return remove_schedule() if remove else install_schedule()
    if PLATFORM.startswith("linux"):
        return remove_systemd() if remove else install_systemd()
    print(f"install-schedule knows macOS and Linux, not {PLATFORM}", file=sys.stderr)
    return 1


VOICE_LABELS = calibrate.ROOT / "config" / "voice-labels.yaml"      # The user's answers to the blind test (§4)
VOICE_LABEL_KEYS = {"id", "kind", "text", "send", "marked"}


def load_voice_labels(path: str | Path = VOICE_LABELS) -> list[dict]:
    """The voice labels: each {id, kind, text, send, marked}, kind one of voice.KINDS, send true or false, marked a
    list of the phrases the user marked, quoted exactly, or null while they are not copied in (issue 707). Anything else in an entry, or an id used twice, raises ValueError:
    the file holds the user's reading and nothing else (§4)."""
    data = llm.load_yaml(Path(path).read_text(encoding="utf-8")) or {}
    labels = data.get("labels")
    if not isinstance(labels, list):
        raise ValueError(f"{path}: no labels list")
    seen = set()
    for i, label in enumerate(labels, 1):
        if not isinstance(label, dict) or set(label) != VOICE_LABEL_KEYS:
            raise ValueError(f"{path}: label {i} must hold id, kind, text, send and marked, nothing else")
        if label["id"] in seen or type(label["id"]) not in (int, str):
            raise ValueError(f"{path}: label {i} has an id that is not a number or a string, or is used twice")
        seen.add(label["id"])
        if label["kind"] not in voice.KINDS:
            raise ValueError(f"{path}: label {i} has kind {label['kind']!r}, not one of {', '.join(voice.KINDS)}")
        if type(label["text"]) is not str or not label["text"].strip():
            raise ValueError(f"{path}: label {i} needs a text, a non-empty string")
        if type(label["send"]) is not bool:
            raise ValueError(f"{path}: label {i} needs send, true or false")
        if label["marked"] is not None and (not isinstance(label["marked"], list)
                                            or not all(type(m) is str and m for m in label["marked"])):
            raise ValueError(f"{path}: label {i} needs marked, a list of the phrases marked, each a non-empty string,"
                             " or null while his marks are not copied in")
    return labels


def stories_cmd(*, path: str | Path = stories.STORIES, claims: str | Path = stories.CLAIMS, out: TextIO | None = None) -> int:
    """Print the story bank's report against the ledger, every story, reason and closing in the file's order: each
    never-say phrase of its projects its text says and each number no fact of its projects holds, with the sentence.
    No call, no database, nothing written; it fails nothing, so a listed line still exits 0 (§2.7, The story bank)."""
    out = out or sys.stdout
    try:
        ledger = llm.load_yaml(Path(claims).read_text(encoding="utf-8")) or {}
        bank = stories.load(path, ledger)
    except (OSError, ValueError) as e:
        print(f"stories: {e}", file=out)
        return 1
    entries = [e for group in bank for e in group]
    print(f"{len(bank[0])} stories, {len(bank[1])} reasons, {len(bank[2])} closings in {path}."
          " Approved text: this report fails nothing.", file=out)
    for row in stories.report(entries, ledger):
        if not row["never_say"] and not row["numbers"]:
            print(f"{row['id']}: nothing to report", file=out)
            continue
        print(f"{row['id']}:", file=out)
        for hit in row["never_say"]:
            print(f"  never-say '{hit['phrase']}': {hit['sentence']}", file=out)
        for hit in row["numbers"]:
            print(f"  number {hit['number']}, in no fact of its projects: {hit['sentence']}", file=out)
    return 0


def topics_cmd(*, path: str | Path = topics.TOPICS, out: TextIO | None = None, **paths) -> int:
    """Print the topics file's report (§2.6, The form questions: the user's topics file): every refusal and exit 1, or each
    interest and topic and the counts and exit 0. `paths` are topics.load's own (claims, writing, checks, candidate).
    No call, no database, nothing written."""
    out = out or sys.stdout
    try:
        material = topics.load(path, **paths)
    except topics.Refused as e:
        print(f"topics: {path} is refused, {len(e.problems)} refusal{'s' * (len(e.problems) != 1)}:", file=out)
        for problem in e.problems:
            print(f"  {problem}", file=out)
        return 1
    except OSError as e:
        print(f"topics: {e}", file=out)
        return 1
    print(f"{path} loads, with no refusal.", file=out)
    for line in topics.report(material):
        print(line, file=out)
    return 0


def recorded_readings(path: str | Path) -> list[tuple[str, dict]]:
    """Each (text, reading) the second reader recorded with a draft (issue 351): a draft's kept text and body with its
    `reader`, each edit version's body with its reading, and an earlier draft's the same; read from the database at
    `path` through a read-only connection, never migrated (§4)."""
    db.require_current_file(path)
    ro = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    try:
        rows = ro.execute("SELECT form_drafts FROM application WHERE form_drafts IS NOT NULL").fetchall()
    finally:
        ro.close()
    out: list[tuple[str, dict]] = []

    def take(d: dict) -> None:
        if d.get("reader"):
            out.extend([(d.get("text"), d["reader"]), (d.get("body"), d["reader"])])
        for v in (d.get("edit") or {}).get("versions") or []:
            out.append((v.get("body"), v.get("reading")))
        if isinstance(d.get("earlier"), dict):
            take(d["earlier"])
    for (raw,) in rows:
        stored = json.loads(raw) if raw else {}
        for d in (stored.get("fields") or {}).values() if isinstance(stored, dict) else ():
            take(d)
    return out


def recorded_rule_readings(path: str | Path) -> list[dict]:
    """Each reading of the user's voice rules (voice.read_rules) recorded with a draft under `rules` (§4, The user's voice rules;
    issue 707), a draft's earlier versions' too; read from the database at `path` through a read-only connection,
    never migrated."""
    db.require_current_file(path)
    ro = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    try:
        rows = ro.execute("SELECT form_drafts FROM application WHERE form_drafts IS NOT NULL").fetchall()
    finally:
        ro.close()
    out: list[dict] = []

    def take(d: dict) -> None:
        if isinstance(d.get("rules"), dict) and d["rules"].get("sentences"):
            out.append(d["rules"])
        if isinstance(d.get("earlier"), dict):
            take(d["earlier"])
    for (raw,) in rows:
        stored = json.loads(raw) if raw else {}
        for d in (stored.get("fields") or {}).values() if isinstance(stored, dict) else ():
            if isinstance(d, dict):
                take(d)
    return out


def print_rule_disagreements(readings: list[dict], out: TextIO) -> None:
    """calibrate-voice's disagreement list (§4, The user's voice rules): every sentence where a pattern of voice.report and
    Jev's reading of the block it stands beside disagree, the cheapest cases for the user to label."""
    rows = [(r, d) for r in readings for d in voice.disagreements(r)]
    print(f"His voice rules, Jev against Python's patterns: {len(readings)} recorded readings,"
          f" {len(rows)} disagreements.", file=out)
    for r, d in rows:
        side = (f"pattern {', '.join(d['patterns'])} saw it, Jev {d['jev']:.2f}" if d["patterns"]
                else f"Jev {d['jev']:.2f}, no pattern saw it")
        print(f"  {d['block']} (at {r['threshold']:.2f}): {side}: {d['text']}", file=out)


def calibrate_voice_cmd(*, labels: str | Path = VOICE_LABELS, out: TextIO | None = None,
                        db_path: str | Path | None = None) -> int:
    """Score every labelled text by the voice check and print, per whole threshold, how many of the user's send: true texts
    it flags and how many of the user's send: false texts it passes, the threshold that agrees with the user most, and each rule's
    hits, with no call and nothing written (§4). With no labels it says so and exits 0. With `db_path`, the second
    reader's answers recorded with the labelled drafts against the user's marks, per Jev threshold (issue 351)."""
    out = out or sys.stdout
    try:
        labelled = load_voice_labels(labels)
    except (OSError, ValueError) as e:
        print(f"calibrate-voice: {e}", file=out)
        return 1
    if not labelled:
        print(f"No voice labels yet in {labels}: nothing to calibrate. The blind test fills it.", file=out)
        return 0
    got = voice.calibrate(labelled)
    hold = got["texts"] - got["send"]
    print(f"{got['texts']} labelled texts: {got['send']} he would send, {hold} he would not."
          " A text is flagged when its score is above the threshold.", file=out)
    print("threshold  flags send:true  passes send:false  agrees", file=out)
    for r in got["thresholds"]:
        print(f"{r['threshold']:>9}  {r['flags_send']:>9} of {got['send']:<3}  {r['passes_hold']:>10} of {hold:<3}"
              f"  {r['agree']:>3} of {got['texts']}", file=out)
    best = got["best"]
    row = next(r for r in got["thresholds"] if r["threshold"] == best[0])
    which = f"{best[0]}" if len(best) == 1 else f"any of {best[0]} to {best[-1]}, which flag and pass the same texts"
    print(f"Agrees with him most: threshold {which}; it agrees on {row['agree']} of {got['texts']}, flagging"
          f" {row['flags_send']} he would send and passing {row['passes_hold']} he would not.", file=out)
    print("rule  hits in send:true (texts)  hits in send:false (texts)  marked phrases in a sentence it flagged", file=out)
    for r in got["rules"]:
        marked = "a whole-section rule" if r["marked"] is None else f"{r['marked']} of {got['marked_total']}"
        print(f"{r['rule']}: {r['send_hits']} ({r['send_texts']} of {got['send']})  {r['hold_hits']} ({r['hold_texts']} of"
              f" {hold})  {marked}", file=out)
    print(f"{got['unflagged']} of {got['marked_total']} marked phrases fall in no sentence any rule flagged.", file=out)
    if db_path is None:
        return 0
    if not Path(db_path).is_file():
        print(f"No database at {db_path}: the second reader's answers aren't reported.", file=out)
        return 0
    try:
        readings = recorded_readings(db_path)
    except (RuntimeError, sqlite3.Error) as e:
        print(f"calibrate-voice: {db_path}: {e}", file=out)
        return 1
    try:
        print_rule_disagreements(recorded_rule_readings(db_path), out)
    except (RuntimeError, sqlite3.Error) as e:
        print(f"calibrate-voice: {db_path}: {e}", file=out)
        return 1
    jev = voice.reader_calibrate(labelled, readings, llm.voice_reader_threshold())
    print(f"The second reader, Jev: {jev['read']} of {jev['texts']} labelled texts have its recorded answers"
          f" ({jev['missing']} have none); {jev['marked']} of their free sentences hold a phrase he marked,"
          f" {jev['unmarked']} don't. A sentence is sent at or above the threshold.", file=out)
    print("threshold  sends marked  sends unmarked", file=out)
    for r in jev["thresholds"]:
        print(f"{r['threshold']:>9.2f}  {r['sends_marked']:>6} of {jev['marked']:<4}  {r['sends_unmarked']:>6} of"
              f" {jev['unmarked']}", file=out)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jobagent.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    ev = commands.add_parser("eval", help="run a prompt on cases for real and print the replies (§3)")
    ev.add_argument("prompt")
    ev.add_argument("cases", help="JSONL: one object of the prompt's fields per line")
    ev.add_argument("--model", help="instead of policy.models[prompt]")
    ev.add_argument("--record", metavar="DIR", help="also write each reply as a recording under DIR/<prompt>/")
    rn_ = commands.add_parser("run", help="the offline demo: the example boards polled and triaged on recorded replies, "
                              "no network, no key (issue 1319)")
    rn_.add_argument("--recorded", action="store_true", required=True,
                     help="boards from examples/boards, model replies from examples/replies; the only mode")
    rn_.add_argument("--db", default=None, help="the demo's database (default var/jobigent.db), made if missing")
    rk = commands.add_parser("rekey-recordings", help="rename the offline demo's recordings for today's prompts, "
                             "example ledger and boards; nothing else changes (issue 1319)")
    rk.add_argument("--check", action="store_true", help="rename nothing; exit 1 if anything would be renamed or is missing")
    commands.add_parser("poll", help="enqueue a poll_all, unless one is queued or running (§2.1)")
    commands.add_parser("discover", help="enqueue discover_company for every unresolved company (§2.2)")
    commands.add_parser("check-open", help="enqueue a check_open: every live posting read again for closed (§2.3)")
    dl = commands.add_parser("deadlines", help="the deadline read: --report the stored reads, --dry the cut alone, "
                             "--read Jev's reads of the postings not yet read (§2.3, The deadline)")
    dl_action = dl.add_mutually_exclusive_group(required=True)
    dl_action.add_argument("--report", dest="action", action="store_const", const="report",
                           help="print every stored read with its lines, for your marks; no call, no archive")
    dl_action.add_argument("--dry", dest="action", action="store_const", const="dry",
                           help="Python's cut over the postings not yet read, counted; no call")
    dl_action.add_argument("--read", dest="action", action="store_const", const="read",
                           help="ask Jev about each posting not yet read that has a date; estimate first")
    dl.add_argument("--yes", action="store_true", help="with --read: spend the estimate")
    dl.add_argument("--cap", type=float, default=DEADLINES_CAP, help="dollars: refused when the estimate is above it (default 0.50)")
    dl.add_argument("--limit", type=int, help="read only the first N postings not yet read")
    dl.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database, never migrated")
    install = commands.add_parser("install-schedule", help="write and load the LaunchAgents, or on Linux this checkout's systemd user units (§8)")
    install.add_argument("--remove", action="store_true", help="unload them and delete their plists or unit files")
    cal = commands.add_parser("calibrate", help="recompute triage scores and print disagreements with the labels (§2.4)")
    cal.add_argument("--write", action="store_true", help="store the recomputed scores")
    cal.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database, never migrated")
    cal.add_argument("--from", dest="from_file", metavar="FILE", help="a compare file instead of a database")
    commands.add_parser("stories", help="the story bank's never-say phrases and numbers no ledger fact holds, no model call (§2.7)")
    commands.add_parser("topics", help="config/topics.yaml loaded against the ledger and his writing: its refusals or its report, no model call (§2.6)")
    cv = commands.add_parser("calibrate-voice", help="score config/voice-labels.yaml by the voice check against the user's answers, no model call (§4)")
    cv.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database whose drafts recorded the second reader's answers, read only, never migrated")
    cmp_ = commands.add_parser("compare", help="triage and check the labelled postings on model pairings (§2.4)")
    cmp_.add_argument("--triage-model", help="comma-separated; policy.models.triage by default")
    cmp_.add_argument("--check-model", help="comma-separated; policy.models.evidence_check by default")
    cmp_.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database to read, opened read-only")
    cmp_.add_argument("--brief", action="store_true", help="triage and the check in their brief wording, for this run alone (#133)")
    rc = commands.add_parser("recheck", help="the evidence check again, on other models, for postings it ruled; compared (§2.4)")
    rc.add_argument("--model", help="comma-separated evidence_check models")
    rc.add_argument("--db", help="the database to read, a copy; opened read-only, never written")
    rc.add_argument("--limit", type=int, help="at most this many postings, newest check first")
    rc.add_argument("--cap", type=float, help="dollars: no call starts once the spend and its largest reply would pass it")
    rc.add_argument("--from", dest="from_file", metavar="FILE", help="a recheck file's report again, with no call")
    re_ = commands.add_parser("retriage", help="re-queue postings an older prompt or candidate block judged (§2.4)")
    re_.add_argument("posting_ids", nargs="*", type=int, help="only these, at priority 10")
    re_.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database, never migrated")
    jt = commands.add_parser("jev-test", help="the blind test of Jev: run, label, score, archive (§2.4)")
    jt.add_argument("action", choices=("run", "label", "score", "archive"))
    jt.add_argument("--queue", action="store_true", help="run: every posting the queue shows")
    jt.add_argument("--untriaged", type=int, default=0, help="run: N untriaged postings Python's gate passes, at random")
    jt.add_argument("--cap", type=float, default=JEV_TEST_CAP, help="run: dollars, refused above it (default 0.50)")
    jt.add_argument("--yes", action="store_true", help="run: spend the estimate; archive: archive the list and mark your keeps kept")
    jt.add_argument("--file", help="label, score, archive: a test file under out/gate (default: the newest)")
    jt.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database, never migrated")
    jr = commands.add_parser("jev-regression", help="the Jev gate's blocks measured: run Fable's cases or, with --titles, his title rows; report bar 3's list (§2.4)")
    jr.add_argument("action", choices=("run", "report"))
    jr.add_argument("--yes", action="store_true", help="run: spend the estimate")
    jr.add_argument("--cap", type=float, default=JEV_REGRESSION_CAP, help="run: dollars, refused above it (default 0.50)")
    jr.add_argument("--repeat", type=int, default=1, help="run: send each case N times (default 1)")
    jr.add_argument("--titles", action="store_true", help="run: the title rows, read by the first call's blocks")
    jr.add_argument("--file", help="report: a jev-test file under out/gate (default: the newest)")
    jr.add_argument("--db", default=str(db.DEFAULT_PATH), help="run: the database its calls are logged in, never migrated")
    pd = commands.add_parser("posting-read", help="Haiku's read of a description measured on Fable's cases: run them (estimate first), report each skip (§2.4)")
    pd.add_argument("action", choices=("run", "report"))
    pd.add_argument("--yes", action="store_true", help="run: spend the estimate")
    pd.add_argument("--cap", type=float, default=POSTING_READ_CAP, help="run: dollars, refused above it (default 0.50)")
    pd.add_argument("--repeat", type=int, default=1, help="run: read each case N times (default 1)")
    pd.add_argument("--batch", action="store_true", help="run: each repeat as one batch, at the Batches API's price; the run waits for it")
    pd.add_argument("--file", help="report: a posting-read file under out/gate (default: the newest)")
    pd.add_argument("--db", default=str(db.DEFAULT_PATH), help="run: the database its calls are logged in, never migrated")
    jy = commands.add_parser("jev-replay", help="the last 60 days' postings read by the new title and description reads, and the lists by name (§2.4)")
    jy.add_argument("action", choices=(*REPLAY_CAPS, "report"))
    jy.add_argument("--yes", action="store_true", help="titles, years, unsure: spend the estimate")
    jy.add_argument("--cap", type=float, help="dollars, refused above it (default: titles 2.60, years 0.20, unsure 0.04)")
    jy.add_argument("--days", type=int, help=f"titles: how many days back (default {REPLAY_DAYS})")
    jy.add_argument("--limit", type=int, help="titles: ask only the N newest left; the next run goes on from there")
    jy.add_argument("--new", action="store_true", help="titles: start another replay instead of going on with the newest")
    jy.add_argument("--replay", help="a replay's folder under out/gate (default: the newest)")
    jy.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database read through a copy, its calls logged in it; never migrated")
    jx = commands.add_parser("jev-text", help="jev_text.md's regression set: run it (estimate first), report each block against its bar (§2.6)")
    jx.add_argument("action", choices=("run", "report"))
    jx.add_argument("--yes", action="store_true", help="run: spend the estimate")
    jx.add_argument("--cap", type=float, default=JEV_TEXT_CAP, help="run: dollars, refused above it (default 0.50)")
    jx.add_argument("--file", help="report: a jev-text file under out/gate (default: the newest)")
    jx.add_argument("--db", default=str(db.DEFAULT_PATH), help="run: the database its calls are logged in, never migrated")
    jf = commands.add_parser("jev-fields", help="Jev's read of a form measured: the regression set, or every stored form (§2.7)")
    jf.add_argument("--regression", action="store_true", help="send Fable's regression set (estimate first)")
    jf.add_argument("--stored", action="store_true", help="every stored form's read beside today's group, no call")
    jf.add_argument("--lists", action="store_true",
                    help="write what Jev's read would newly fill, draft or leave to you, and every legal field, no call")
    jf.add_argument("--replay", action="store_true", help="read every kept form again with today's prompt (estimate first)")
    jf.add_argument("--dry-decide", action="store_true",
                    help="what decide would put in each field of a replay, with your profile, no call")
    jf.add_argument("--new", action="store_true", help="--replay: start another instead of going on with the newest")
    jf.add_argument("--folder", help="--replay, --dry-decide: a fields-replay folder under out/gate (default: the newest)")
    jf.add_argument("--repeat", type=int, default=1, help="--regression, --replay: send each form N times (default 1)")
    jf.add_argument("--limit", type=int, help="--stored: the newest N applications")
    jf.add_argument("--labels", help="--stored, --replay, --dry-decide: a YAML of \"<application id>/<field name>\": option, "
                    "your labels; `wrong` marks a line of a list")
    jf.add_argument("--yes", action="store_true", help="--regression, --replay: spend the estimate")
    jf.add_argument("--cap", type=float, default=JEV_FIELDS_CAP, help="--regression, --replay: dollars, refused above it (default 0.50)")
    jf.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database, never migrated")
    jo = commands.add_parser("jev-options", help="Jev's read of what a question's options mean, measured (§2.7)")
    jo.add_argument("--regression", action="store_true", help="the marked rows of option_regression.yaml (estimate first)")
    jo.add_argument("--stored", action="store_true", help="the kept forms' own questions, for jev-fields --dry-decide (estimate first)")
    jo.add_argument("--pull", action="store_true", help="add the kept forms' questions to the set for your marks, no call")
    jo.add_argument("--new", action="store_true", help="--regression: ask them all again instead of going on with the newest run")
    jo.add_argument("--folder", help="--stored: a fields-replay folder under out/gate (default: the newest)")
    jo.add_argument("--repeat", type=int, default=1, help="send each question N times (default 1)")
    jo.add_argument("--yes", action="store_true", help="spend the estimate")
    jo.add_argument("--cap", type=float, default=JEV_OPTIONS_CAP, help="dollars, refused above it (default 0.10)")
    jo.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database, never migrated")
    ps_ = commands.add_parser("posting-sections", help="Jev reads each posting's sections, kept on the posting (§2.6)")
    ps_.add_argument("--regression", action="store_true", help="send Fable's regression set instead, keeping nothing")
    ps_.add_argument("--posting", type=int, action="append", dest="posting_ids", help="read this posting (repeat for more)")
    ps_.add_argument("--limit", type=int, help="read at most N postings, newest first")
    ps_.add_argument("--again", action="store_true", help="read again postings already read with today's prompt")
    ps_.add_argument("--yes", action="store_true", help="spend the estimate")
    ps_.add_argument("--cap", type=float, default=SECTIONS_CAP, help="dollars, refused above it (default 0.50)")
    ps_.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database, never migrated")
    qs = commands.add_parser("questions", help="Jev reads each stored form question, and the gate, on report (§2.6)")
    qs.add_argument("--regression", choices=QUESTIONS_SETS, help="send a regression set instead: question, level or work")
    qs.add_argument("--application", type=int, action="append", dest="application_ids",
                    help="read this application's form (repeat for more)")
    qs.add_argument("--limit", type=int, help="read at most N forms, newest first")
    qs.add_argument("--gate", action="store_true", dest="with_gate", help="run the gate too, against config/topics.yaml")
    qs.add_argument("--work", action="store_true", dest="with_work",
                    help="read the role's work of each form's posting instead: lines, ranks, evidence and field")
    qs.add_argument("--yes", action="store_true", help="spend the estimate")
    qs.add_argument("--cap", type=float, default=QUESTIONS_CAP, help="dollars, refused above it (default 0.50)")
    qs.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database, never migrated")
    cn = commands.add_parser("company-notes", help="the notes of each company whose site its research read (§2.6)")
    cn.add_argument("--company", type=int, action="append", dest="company_ids", help="this company (repeat for more)")
    cn.add_argument("--limit", type=int, help="at most N companies, newest research first")
    cn.add_argument("--again", action="store_true", help="make again notes already made with today's prompt")
    cn.add_argument("--yes", action="store_true", help="spend the estimate")
    cn.add_argument("--cap", type=float, default=NOTES_CAP, help="dollars, refused above it (default 0.50)")
    cn.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database, never migrated")
    jq = commands.add_parser("jev-queue", help="Jev reads every posting the queue shows and archives what it rejects (§2.4)")
    jq.add_argument("--yes", action="store_true", help="spend the estimate and archive what Jev rejects")
    jq.add_argument("--cap", type=float, default=JEV_QUEUE_CAP, help="dollars: refused when the estimate is above it (default 0.50)")
    jq.add_argument("--limit", type=int, help="read only the queue's first N postings")
    jq.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database, never migrated")
    rg = commands.add_parser("regate", help="today's gate 1 over the stored postings still waiting untriaged, no model call (§2.4)")
    rg.add_argument("--dry-run", action="store_true", help="print what it would decide and write nothing")
    rg.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database, never migrated")
    cat = commands.add_parser("recategorize", help="every posting's role kind and triage group again from its title, no model call (§2.4)")
    cat.add_argument("--dry-run", action="store_true", help="print what it would leave and write nothing")
    cat.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database, never migrated")
    bs = commands.add_parser("browser-sends", help="the sends the extension's confirmation recorded, and archived forms filled in your browser; a dry run unless --apply (§2.7)")
    bs.add_argument("--undo", type=int, nargs="+", metavar="ID", help="put these sends back to filled and unsent")
    bs.add_argument("--apply", action="store_true", help="write the --undo; without it nothing is written")
    bs.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database, never migrated")
    fc = commands.add_parser("fold-copies", help="fold stored copies of one job at several locations into one row, no model call (§2.3)")
    fc.add_argument("--dry-run", action="store_true", help="print what it would fold and write nothing")
    fc.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database, never migrated")
    rn = commands.add_parser("rename-companies", help="every company named by a URL or a host, with the name it would take; "
                             "renamed only with --yes, no model call (§2.3)")
    rn.add_argument("--yes", action="store_true", help="rename them; without it a dry run that writes nothing")
    rn.add_argument("--name", action="append", metavar="ID=NAME", help="your name for a company, by its id; repeat it")
    rn.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database, never migrated")
    rp_ = commands.add_parser("refresh-pages", help="rebuild every unsent page from today's bank, no model call; a dry run unless --apply (§2.6)")
    rp_.add_argument("--apply", action="store_true", help="land each page that passes every check")
    rp_.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database, never migrated")
    ra = commands.add_parser("redraft-answers", help="Draft again on every unsent form with drafts, asking first; nothing without --yes (§5)")
    ra.add_argument("--yes", action="store_true", help="queue the jobs the estimate names, up to --cap")
    ra.add_argument("--cap", type=float, default=2.0, help="dollars: no job queued past it (default 2)")
    ra.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database, never migrated")
    for name, what in (("hold", "move the queued triage jobs the poller made to held"),
                       ("hold-failed", "move the triage jobs a connection error failed to held"),
                       ("release", "move every held job back to the queue")):
        held = commands.add_parser(f"backlog-{name}", help=f"{what} (§2.1)")
        held.add_argument("--db", default=str(db.DEFAULT_PATH), help="the database, never migrated")
    bt = commands.add_parser("bench-tailor", help="the tailor loop, the review off, on a model and effort; postings by id (§2.6)")
    bt.add_argument("--postings", help="comma-separated posting ids; required but with --resume, as --model, --effort and --label are")
    bt.add_argument("--model", help="for tailor_resume, or tailor_plan with --select plan")
    bt.add_argument("--effort", help="for the same prompt; an effort line for it in --policy wins")
    bt.add_argument("--judge-model", help="for entailment_judge; policy.models by default")
    bt.add_argument("--judge-effort", help="for entailment_judge; policy.effort by default")
    bt.add_argument("--route", action="store_true", help="drop each posting's stored variant, so the model chooses")
    bt.add_argument("--rewrites", choices=["true", "false"], help="policy.rewrites for this run alone, so off and on compare on one builder; the policy's by default")
    bt.add_argument("--mode", choices=["facts", "bank"], help="policy.tailor_mode for this run alone; the policy's by default")
    bt.add_argument("--select", choices=["plan", "variant"], help="with --mode bank: policy.tailor_select for this run alone")
    bt.add_argument("--cap", type=float, help="refuse the run when its at-most, in dollars, is above this")
    bt.add_argument("--review", action="store_true", help="with --mode facts: the typed review on each page, a scorecard; off by default")
    bt.add_argument("--label", help="the run's folder, out/bench/<label>/")
    bt.add_argument("--db", required=True, help="the database to read, a copy, never either checkout's own; opened read-only")
    bt.add_argument("--batch", action="store_true", help="every Claude call through the bench's own batches, in rounds, at the "
                                                         "batch price (issue 2071)")
    bt.add_argument("--resume", metavar="LABEL", help="go on with a saved run on its own settings: its finished pages kept, only "
                                                      "the rest run; with --db, --cap and --batch alone")
    asks = bt.add_mutually_exclusive_group()
    asks.add_argument("--estimate", action="store_true", help="print the estimate and stop: nothing asked, nothing sent")
    asks.add_argument("--yes", action="store_true", help="send what the estimate names without asking, as the ops runner does")
    bt.add_argument("--brief", action="store_true", help="with --select plan: the plan in its brief wording, for this run alone (#133)")
    ba = commands.add_parser("bench-answers", help="rounds 2 and 3 of the blind test: the set's forms drafted again by the topics "
                                                   "writer in a scratch copy, estimated first; nothing without --yes (§2.6)")
    ba.add_argument("--set", required=True, help="the items to draw again: round2, or round3 under the letter plan")
    ba.add_argument("--label", required=True, help="the run's folder, out/bench/<label>/")
    ba.add_argument("--db", required=True, help="the database to read, a copy, never either checkout's own; opened read-only")
    ba.add_argument("--yes", action="store_true", help="send the calls the estimate names")
    ba.add_argument("--cap", type=float, help="dollars: refuse a run expected above it, and stop at it (default 8, round3 6)")
    ba.add_argument("--sent-from", help="round3: the answers.json of the round 2 run he marked "
                                        "(default out/bench/round2c/answers.json)")
    bm = commands.add_parser("bench-mindset", help="test 1 of the mindset writer: the mindset and the judgment, no letter, on "
                                                   "bench.MINDSET1's postings in each column, estimated first; nothing "
                                                   "without --yes (§2.6, The mindset writer)")
    bm.add_argument("--label", required=True, help="the run's folder, out/bench/<label>/")
    bm.add_argument("--db", required=True, help="the database to read, a sqlite3 .backup copy, never either checkout's own; "
                                                "opened read-only, read once")
    bm.add_argument("--columns", help="comma-separated, of opus-medium, opus-one-call, opus-low, sonnet, sonnet-then-opus "
                                      "(default all five)")
    bm.add_argument("--postings", help="comma-separated posting ids in place of the set")
    bm.add_argument("--yes", action="store_true", help="send the calls the estimate names")
    bm.add_argument("--cap", type=float, help="dollars: refuse a run expected above it, and stop sending once the run has "
                                              "spent it (default 16)")
    brd = commands.add_parser("bench-read", help="Test 0 of the whole-text writer: the reviewer, read_text.md on the "
                                                  "outside model, on the round 4 drafts in a database copy, estimated first; nothing sent without "
                                                  "--go and --cap (§2.6, The whole-text writer; docs/writer/DESIGN.md §14)")
    brd.add_argument("--db", required=True, help="the database to read, a sqlite3 .backup copy, never either checkout's own; "
                                                 "opened read-only, read once")
    brd.add_argument("--label", help="the run's folder, out/bench/<label>/ (default read-<date>-<time>)")
    brd.add_argument("--go", action="store_true", help="send the calls the estimate names; only with --cap")
    brd.add_argument("--cap", type=float, help="dollars: refuse a run expected above it, and start no call that could take "
                                               "the run's spend past it")
    brd.add_argument("--item", action="append", help="<item>=<application id>: the application an item reads where the copy "
                                                     "holds two, as q05=84; may be given again")
    bo = commands.add_parser("bench-outside", help="the outside reader, read_outside.md, a model of another maker, on "
                                                   "the texts of its answer key in a database copy, measured against "
                                                   "the user's comments, estimated first; nothing sent without --go "
                                                   "(§2.6, The whole-text writer: the outside reader; "
                                                   "docs/writer/judge/DESIGN.md §5)")
    bo.add_argument("--db", help="the database to read, a sqlite3 .backup copy, never either checkout's own; opened "
                                 "read-only, read once; required unless --marks")
    bo.add_argument("--label", help="the run's folder, out/bench/<label>/ (default outside-<date>-<time>)")
    bo.add_argument("--models", help="comma-separated gateway names (default openai/gpt-6.1-terra,openai/gpt-6.2-sol); "
                                     "each needs its policy.prices entry")
    bo.add_argument("--repeat", type=int, default=2, help="readings of each text by each model (default 2)")
    bo.add_argument("--go", action="store_true", help="send the calls the estimate names, under --cap")
    bo.add_argument("--cap", type=float, default=2.0, help="dollars: refuse a run expected above it, and start no call "
                                                           "that could take the run's spend past it (default 2)")
    bo.add_argument("--read-file", help="the read.json cli bench-read saved: the cold reader's record beside the outside "
                                        "reader's")
    bo.add_argument("--marks", help="the marks.yaml a run wrote, with the user's marks filled in: prints the bar's lines 3 "
                                    "and 4, no model call")
    bo.add_argument("--item", action="append", help="<item>=<id>: an application id for a round 4 item, a posting id for "
                                                    "an inline one, where the copy holds two; may be given again")
    bw = commands.add_parser("bench-whole", help="Test 0b and rounds 5a, 5b and 5c of the whole-text writer on a database "
                                                 "copy, "
                                                 "estimated first; nothing sent without --go and --cap (§2.6, The whole-text "
                                                 "writer; docs/writer/DESIGN.md §14); the first item that breaks "
                                                 "stops the run, and --resume <label> continues it")
    bw.add_argument("--db", required=True, help="the database to read, a sqlite3 .backup copy, never either checkout's own; "
                                                "opened read-only, read once")
    bw.add_argument("--test", choices=("0b", "5a", "5b", "5c", "5d", "5e", "5f"),    # bench.WHOLE_TESTS; bench loads late
                    help="0b: pass 1 twice, as printed and lean, rule by rule; 5a: the ten items of round 4 with the "
                         "reader's before and after; 5b: ten new items by Sonnet and by Opus; 5c: five new companies' cover "
                         "letters, run as 5a (issue 1294); 5d: five letters three ways, the live writer, the new wording "
                         "in one call, and the choice then the split writer, thinking adaptive, then the new review "
                         "(issue 1329); 5e: round 5c's five and round 5d's five, A2 and B, round 5d's drafts read back from "
                         "--from, then the fact check, the reading note and one revise (issue 1342); 5f: the reframed "
                         "stories test, write_text_onecall's first drafts on the --topics file beside the A2 baseline "
                         "(issue 1350); with --answers, the saved round's own")
    bw.add_argument("--choice-only", action="store_true",
                    help="with --test 5d: select_text.md alone on round 5d's five and round 5c's five, each lead and its "
                         "reason printed, no letter (issue 1329; docs/writer/dec17/TEST.md, Step 0)")
    bw.add_argument("--answers", help="a YAML map from an item, or <item>/<column>, to his answer: each answered letter of "
                                      "the saved round rewritten once with it as the writer's note, then read, checked "
                                      "and mended; answers.json shows its questions, his answer, before and after "
                                      "(issue 1275)")
    bw.add_argument("--from", dest="saved", help="with --answers, the saved round's label, out/bench/<label>/ (default "
                                                 "the folder the answers file is in); with --test 5e, the round 5d run "
                                                 "whose A2 and B drafts e06 to e10 read back (issue 1342)")
    bw.add_argument("--topics", help="with --test 5f: the topics file column F's material is built from, under the "
                                     "checkout, loaded and checked as config/topics.yaml is (issue 1350)")
    bw.add_argument("--from-5d", dest="from_5d", help="with --test 5f: the round 5d run whose A2 drafts f06 to f10's "
                                                      "baselines read back")
    bw.add_argument("--from-5e", dest="from_5e", help="with --test 5f: the round 5e run whose A2 first drafts f01 to "
                                                      "f05's baselines read back")
    bw.add_argument("--baseline", action="store_true", help="with --test 5f: write an A2 letter on config/topics.yaml "
                                                            "for each research item, f11 to f13, as its baseline")
    bw.add_argument("--label", help="the run's folder, out/bench/<label>/ (default whole-<test>-<date>-<time>)")
    bw.add_argument("--resume", help="a run's label, out/bench/<label>/: continue it in its folder from each item's first "
                                     "unfinished step, the steps it kept never sent again and its clean items untouched; "
                                     "its own test, prompts and items, estimated and capped for what is left (issue 1297)")
    bw.add_argument("--go", action="store_true", help="send the calls the estimate names; only with --cap, and only "
                                                      "once a --rehearse of the same command passed on this commit and "
                                                      "copy within 24 hours (issue 1300)")
    bw.add_argument("--rehearse", action="store_true",
                    help="run the whole command free: every reply built from its schema, nothing sent, through the same "
                         "checks, mends, records, pages and resume as --go, refused where --go would be, each step's "
                         "calls printed with their max_tokens; a pass lets the same --go run (issue 1300)")
    bw.add_argument("--cap", type=float, help="dollars: refuse a run expected above it, and start no call or batch that "
                                              "could take the run's spend past it")
    bw.add_argument("--batch", action="store_true", help="send the Claude calls through the bench's own batches, at the "
                                                         "Batches API's price; the run waits for each to end")
    bw.add_argument("--writers", help="round 5b's writers of pass 1 to run, sonnet, opus or both, comma-separated")
    bw.add_argument("--only", help="the round's items to run, by name, comma-separated, as b01,b02; the rest are not read")
    bw.add_argument("--item", action="append", help="<item>=<application id>: the application an item reads where the copy "
                                                    "holds two, as b03=42; may be given again")
    bw.add_argument("--prompts", choices=("dec13", "dec15", "current"),   # bench.WHOLE_PROMPT_SETS; bench loads late
                    help="the one set of prompts to send: dec13, the research brief's of Dec 13, dec15, those that stood "
                         "until Dec 15, or current, Fable's of Dec 15 (the default for 0b); a round with none writes a "
                         "column of dec15 and of current, blind; the reviewer is always the live one (issues 1213, 1233 "
                         "and 1273)")
    btr = commands.add_parser("bench-triage", help="stored triages asked again, in the brief wording or on another effort, "
                                                   "beside their stored results, which cost nothing; estimated first (§2.4)")
    btr.add_argument("--db", required=True, help="a copy made with sqlite3 .backup, never either checkout's own; opened read-only")
    btr.add_argument("--label", required=True, help="the run's folder, out/bench/<label>/")
    which = btr.add_mutually_exclusive_group()
    which.add_argument("--postings", help="posting ids, comma-separated, each with a stored triage")
    which.add_argument("--sample", type=int, help="this many postings triaged on today's prompt and model, spread over apply, "
                                                  "consider and skip, newest first, and every labelled posting the copy holds")
    btr.add_argument("--brief", action="store_true", help="triage and the check in their brief wording, for this run alone (#133)")
    btr.add_argument("--no-check", action="store_true", help="ask no evidence check, whatever the policy or the stored result "
                                                             "had, and score both arms without one (issue 2514)")
    btr.add_argument("--effort", help="the effort of triage and of the check (default the policy's)")
    btr.add_argument("--batch", action="store_true", help="send the calls through the bench's own batches, at the Batches API's "
                                                          "price; the run waits for each to end")
    btr.add_argument("--cap", type=float, help="dollars: send without asking, refused when more is expected, and start no call "
                                               "or batch that could take the run past it; without it the run asks first")
    btr.add_argument("--resume", action="store_true", help="go on with --label's run in its own folder, with its own settings and "
                                                           "postings, paying only for what is missing")
    btr.add_argument("--estimate", action="store_true", help="print the estimate and send nothing")
    bk = commands.add_parser("bench-mindset-key", help="his marks for one column of a bench-mindset run made the answer key, "
                                                       "key-approved.json; no model call (§2.6, The mindset writer)")
    bk.add_argument("--label", required=True, help="the bench-mindset run marked, out/bench/<label>/")
    bk.add_argument("--column", required=True, help="the column his marks are for")
    bk.add_argument("--marks", required=True, help="the review page's export: a JSON list of marks, posting_id, idea "
                                                   "(first, second or neither), pick_right and note")
    bc = commands.add_parser("bench-mindset-compare", help="each column of a bench-mindset run against an approved key: "
                                                           "agrees or differs, and how; compare.json; no model call "
                                                           "(§2.6, The mindset writer)")
    bc.add_argument("--key", required=True, help="the label whose key-approved.json is the key")
    bc.add_argument("--run", required=True, help="the bench-mindset run compared, out/bench/<label>/")
    bc.add_argument("--columns", help="comma-separated, the run's columns compared (default every column it ran)")
    bq = commands.add_parser("bench-mindset-recheck", help="Jev's check of the plan rerun on a saved bench-mindset run's "
                                                           "replies, no Claude call; its Jev cost estimated first, nothing "
                                                           "without --yes (§2.6, The mindset writer; issue 897)")
    bq.add_argument("--label", required=True, help="the bench-mindset run rechecked, out/bench/<label>/")
    bq.add_argument("--yes", action="store_true", help="send the Jev calls the estimate names")
    bq.add_argument("--regression", action="store_true", help="answer Fable's regression set of jev_plan_check.md in place "
                                                              "of the run's replies, its quote rows by Python with no call "
                                                              "(issue 957), and print each block against the bar")
    br = commands.add_parser("bench-review", help="score landed pages or calibration cases, N times each (§2.6)")
    br.add_argument("--from", dest="from_runs", metavar="RUNS", help="comma-separated bench-tailor run.json files")
    br.add_argument("--postings", help="comma-separated: only these postings' pages from --from")
    br.add_argument("--cases", help="a calibration JSONL, tests/fixtures/eval/recruiter_review.jsonl")
    br.add_argument("--engine", default="v1", choices=["v1", "typed"],
                    help="v1, recruiter_review on --model and --effort (the default); or typed, live's review on the policy's models (issue 195)")
    br.add_argument("--model", help="v1 only, required there: for recruiter_review")
    br.add_argument("--effort", help="v1 only, required there: for recruiter_review")
    br.add_argument("--cap", type=float, help="typed only, dollars: refused when the estimate is above it, and the run stops there")
    br.add_argument("--repeat", type=int, required=True)
    br.add_argument("--label", required=True, help="the run's folder, out/bench/<label>/")
    br.add_argument("--db", required=True, help="where past calls are read, a copy, never either checkout's own; opened read-only")
    rs = commands.add_parser("review-suite", help="review the fixed suite N times; each page's mean and SD, and the separation (§2.6)")
    rs.add_argument("--engine", required=True, choices=["v1", "v2", "typed"],
                    help="the review engine: v1, v2 (build 7.3), or typed, live's review on the policy's models: its swing (issue 168)")
    rs.add_argument("--runs", type=int, required=True, help="reviews of each page")
    rs.add_argument("--suite", help="the suite file; tests/fixtures/review/suite/suite.json by default")
    rs.add_argument("--model", help="for recruiter_review, or with --engine v2 every v2 prompt; policy.models by default; never with typed")
    rs.add_argument("--effort", help="for recruiter_review, or with --engine v2 every v2 prompt; policy.effort by default; never with typed")
    rs.add_argument("--bank-from", metavar="LABEL", help="v2: read the bank's verdicts from an earlier v2 suite run's scratch database")
    rs.add_argument("--fresh-bank", action="store_true", help="v2: judge the bank's bullets afresh in every run, so their noise enters the SD")
    rs.add_argument("--pages", type=int, help="typed only: the suite's first N pages")
    rs.add_argument("--cap", type=float, help="typed only, dollars: refused when the estimate is above it, and the run stops there")
    rs.add_argument("--label", required=True, help="the run's folder, out/bench/<label>/")
    rs.add_argument("--db", required=True, help="where past calls are read, a copy, never either checkout's own; opened read-only")
    cr = commands.add_parser("calibrate-review", help="v2 or v1 on the 38 frozen pages (v2 also on the labelled bank bullets), against the user's labels (§2.6)")
    cr.add_argument("--engine", required=True, choices=["v2", "v1", "typed", "jev"],
                    help="the engine calibrated: v2; v1, one recruiter_review call a page; typed (build 7.6); or jev, Jev's "
                         "decisions on the typed labels beside a stored typed run (issue 233)")
    cr.add_argument("--runs", type=int, default=1, help="reviews of each frozen page: 1, the only count the report reads")
    cr.add_argument("--beside", metavar="LABEL", help="v1 only: set a v2 calibration run's answers beside v1's in report.md")
    cr.add_argument("--label", help="the run's folder, out/calibration/<label>/")
    cr.add_argument("--db", help="where past calls are read, a copy, never either checkout's own; opened read-only")
    cr.add_argument("--from", dest="from_label", metavar="LABEL", help="recompute the report from a run's stored answers, with no call")
    cr.add_argument("--cap", type=float, help="typed or jev, dollars: refused above the estimate, and the run stops there")
    cr.add_argument("--model", help="jev only: the pinned Jev version, as typesafe-ai/jev-1.14.0, never the bare alias")
    cr.add_argument("--fallback", metavar="LABEL", help="jev only: a stored calibrate-review --engine typed run, its answers "
                    "standing in for Sonnet; no Anthropic call is made")
    cr.add_argument("--core-from", metavar="LISTS", help="typed, with --from: each item's core from run LISTS's stored lists, the same items")
    cr.add_argument("--lists", metavar="LABEL", help="typed only: review each page on eval-requirements run LABEL's own items, matched to the key")
    cr.add_argument("--brief", action="store_true", help="v2 only: its seven questions in their brief wording, for this run alone (#133)")
    ev = commands.add_parser("eval-requirements", help="requirement extraction against the answer key, before and after escalation (§2.6)")
    ev.add_argument("--model", help="the extraction model, for requirement_lines, requirement_items and requirement_split; the policy's if absent")
    ev.add_argument("--runs", type=int, default=1, help="extractions of each posting")
    ev.add_argument("--label", help="the run's folder, out/requirements/<label>/")
    ev.add_argument("--db", help="where past calls are read, a copy, never either checkout's own; opened read-only")
    ev.add_argument("--cap", type=float, help="dollars: refused above it, and the run stops there")
    ev.add_argument("--escalation", choices=["on", "off"], help="the policy's requirement_escalation if absent")
    ev.add_argument("--set", default="all", choices=["all", "gold", "reworded", "holdout"],
                    help="the 38 under the key, the reworded set, both, or the holdout only (its 13 and their reworded copies)")
    ev.add_argument("--from", dest="from_label", metavar="LABEL", help="recompute the report from a run's stored extractions, with no call")
    ev.add_argument("--rejudge", metavar="LABEL", help="ask requirement_items again on run LABEL's stored lists; paid, with --label, --db, --cap")
    ev.add_argument("--baseline", action="store_true", help="score today's lists (pairs.json) against the key, with no call")
    ev.add_argument("--brief", action="store_true", help="requirement_lines and requirement_lines_check in their brief wording, for this run alone (#133); lean votes as the policy says")
    rr = commands.add_parser("rescore-reviews", help="stored typed reviews scored again under today's rules, no call; prints verdict changes (§2.6)")
    rr.add_argument("--db", required=True, help="a .backup copy; opened read-only, nothing written, unless --write")
    rr.add_argument("--write", action="store_true", help="write each unsent application's changed review back to --db (issue 953)")
    rx = commands.add_parser("reextract-requirements", help="extract the requirement list of active postings again, asking first (§2.6)")
    rx.add_argument("--states", default="triaged,applied", help="posting states to re-extract, comma-separated")
    bs_ = commands.add_parser("bench-select", help="Jev and Python choosing bullets: on the user's labels, or a page beside the Opus plan's; no Claude call; "
                              "or your version reviewed and revised in code beside the Opus page (§2.6)")
    bs_.add_argument("mode", choices=["labels", "pages", "version"], help="labels: Jev on the 38 labelled pages; pages: a second page for the Opus plan's "
                     "unsent pages; version: your version, reviewed with its fixes and revised in code, on --from's postings (issue 383)")
    bs_.add_argument("--label", help="the run's folder, out/select/<label>/")
    bs_.add_argument("--model", help="Jev's pinned version, never the bare alias (default typesafe-ai/jev-1.14.0)")
    bs_.add_argument("--cap", type=float, help="dollars: refused above the estimate, and the run stops there (default 0.50; version, 2)")
    bs_.add_argument("--yes", action="store_true", help="spend: without it the estimate prints and nothing is sent")
    bs_.add_argument("--from", dest="from_label", metavar="LABEL", help="labels: recompute the report from a run's stored answers, with no call; "
                     "version: the pages run whose postings it reads, in its order")
    bs_.add_argument("--typed", action="append", metavar="LABEL", help="labels: the stored calibrate-review --engine typed runs set beside Jev; every one in out/calibration if absent")
    bs_.add_argument("--db", help="pages and version: a copy made with sqlite3 .backup, never either checkout's own; opened read-only")
    bs_.add_argument("--postings", type=int, help="pages: how many postings (default 10)")
    bs_.add_argument("--checkout", metavar="DIR", help="pages and version: the checkout whose out/ holds the pages the copy names; this one if absent")
    for check in (cmp_, rc, bt, br, rs, cr, ev, bs_):          # the paid checks: their own policy lines, never dev's profile (§7)
        check.add_argument("--policy", metavar="FILE", help="policy lines in the profile's shape, a file or the mapping itself in braces, laid over the policy for this "
                           "run alone, a null removing a line; checked, printed and recorded in the run's files; config/ is never written")
    rp = commands.add_parser("bench-report", help="line up bench runs side by side, or copy their pages blind (§2.6)")
    rp.add_argument("runs", nargs="+", help="run.json files")
    rp.add_argument("--blind", metavar="DIR", help="copy each posting's landed PDFs into DIR under shuffled names, the key in DIR/key.json")
    for paid in (bt, ba, bm, br, brd, bw, bo, rs, cr, ev, bs_, btr):  # every paid bench command (issue 890; §2.6, The first paid run of a new prompt)
        paid.add_argument("--first-run-all", action="store_true",
                          help="send every posting at once even when a prompt has never answered; without it such a run goes "
                               "to its first posting alone")
    args = parser.parse_args(argv)
    with llm.settings_at(settings_db(args)):         # a run reads the console's settings of the database it was given (§7, issue 284)
        return dispatch(args)


COPY_RUNS = ("review-suite", "calibrate-review", "eval-requirements", "rescore-reviews", "recheck")
# reextract-requirements isn't one: it acts on this checkout's own database, as poll and discover do (issue 293)


def settings_db(args: argparse.Namespace) -> str | Path | None:
    """Where a command reads the console's settings (§7, issues 284 and 293). A run that takes only a copy (the bench's
    and COPY_RUNS) reads none from either checkout's own database, which it refuses anyway, so not even its policy
    check, before the refusal, opens that file (§11, Nov 5): with no --db it reads none, and with --db the copy's.
    Every other command reads the database its --db names, and with no --db this checkout's own, so a paid command
    such as cli eval runs on the models and thinking set in Settings, and the console's poller_paused stops poll and
    discover (§2.3). reextract-requirements, which acts on this checkout's own database, reads its console values too,
    so a re-extraction runs on the requirement_lines_mode and models set in Settings."""
    path = getattr(args, "db", None)
    if not (args.command.startswith("bench-") or args.command in COPY_RUNS):
        return db.DEFAULT_PATH if path is None else path
    if path is None:
        return None
    bench = importlib.import_module("jobagent.bench")
    own = [db.DEFAULT_PATH]
    try:
        own += [folder / "data" / "pipeline.db" for folder, _ in bench.checkouts()]
    except (OSError, subprocess.SubprocessError, KeyError):    # unknown: this checkout's own is still refused
        pass
    return None if any(bench._same_file(Path(o), path) for o in own) else path


def dispatch(args: argparse.Namespace) -> int:
    """The command `args` names, run (main)."""
    if args.command.startswith("bench-") or args.command in ("review-suite", "calibrate-review", "reextract-requirements", "eval-requirements",
                                                                     "rescore-reviews"):
        return bench_cmd(args)
    if args.command.startswith("backlog-"):
        return backlog_cmd(args.command.removeprefix("backlog-"), path=args.db)
    if args.command == "calibrate":
        return calibrate_cmd(write=args.write, path=args.db, from_file=args.from_file)
    if args.command == "calibrate-voice":
        return calibrate_voice_cmd(db_path=args.db)
    if args.command == "stories":
        return stories_cmd()
    if args.command == "topics":
        return topics_cmd()
    if args.command == "compare":
        split = lambda s: [m.strip() for m in s.split(",") if m.strip()] if s else None
        return compare_cmd(path=args.db, triage_models=split(args.triage_model), check_models=split(args.check_model),
                           policy_file=args.policy, brief=args.brief)
    if args.command == "recheck":
        split = lambda s: [m.strip() for m in s.split(",") if m.strip()] if s else None
        return recheck_cmd(path=args.db, models=split(args.model), limit=args.limit, cap=args.cap,
                           from_file=args.from_file, policy_file=args.policy)
    if args.command == "retriage":
        return retriage_cmd(args.posting_ids, path=args.db)
    if args.command == "jev-test":
        return jev_test_cmd(args.action, queue=args.queue, untriaged=args.untriaged, cap=args.cap, yes=args.yes,
                            file=args.file, path=args.db)
    if args.command == "jev-regression":
        return jev_regression_cmd(args.action, yes=args.yes, cap=args.cap, repeat=args.repeat, titles=args.titles,
                                  file=args.file, path=args.db)
    if args.command == "posting-read":
        return posting_read_cmd(args.action, yes=args.yes, cap=args.cap, repeat=args.repeat, batch=args.batch,
                                file=args.file, path=args.db)
    if args.command == "jev-replay":
        return jev_replay_cmd(args.action, yes=args.yes, cap=args.cap, days=args.days, limit=args.limit, new=args.new,
                              replay=args.replay, path=args.db)
    if args.command == "jev-text":
        return jev_text_cmd(args.action, yes=args.yes, cap=args.cap, file=args.file, path=args.db)
    if args.command == "jev-fields":
        return jev_fields_cmd(regression=args.regression, stored=args.stored, lists=args.lists, replay=args.replay,
                              dry_decide=args.dry_decide, new=args.new, folder=args.folder, repeat=args.repeat,
                              limit=args.limit, yes=args.yes, cap=args.cap, labels=args.labels, path=args.db)
    if args.command == "jev-options":
        return jev_options_cmd(regression=args.regression, stored=args.stored, pull=args.pull, new=args.new,
                               folder=args.folder, repeat=args.repeat, yes=args.yes, cap=args.cap, path=args.db)
    if args.command == "posting-sections":
        return posting_sections_cmd(regression=args.regression, posting_ids=args.posting_ids, limit=args.limit,
                                    again=args.again, yes=args.yes, cap=args.cap, path=args.db)
    if args.command == "questions":
        return questions_cmd(regression=args.regression, application_ids=args.application_ids, limit=args.limit,
                             with_gate=args.with_gate, with_work=args.with_work, yes=args.yes, cap=args.cap,
                             path=args.db)
    if args.command == "company-notes":
        return company_notes_cmd(company_ids=args.company_ids, limit=args.limit, again=args.again, yes=args.yes,
                                 cap=args.cap, path=args.db)
    if args.command == "jev-queue":
        return jev_queue_cmd(yes=args.yes, cap=args.cap, limit=args.limit, path=args.db)
    if args.command == "regate":
        return regate_cmd(dry_run=args.dry_run, path=args.db)
    if args.command == "recategorize":
        return recategorize_cmd(dry_run=args.dry_run, path=args.db)
    if args.command == "browser-sends":
        return browser_sends_cmd(undo=args.undo, apply=args.apply, path=args.db)
    if args.command == "fold-copies":
        return fold_copies_cmd(dry_run=args.dry_run, path=args.db)
    if args.command == "rename-companies":
        return rename_companies_cmd(yes=args.yes, given=args.name, path=args.db)
    if args.command == "refresh-pages":
        return refresh_pages_cmd(apply=args.apply, path=args.db)
    if args.command == "redraft-answers":
        return redraft_answers_cmd(yes=args.yes, cap=args.cap, path=args.db)
    if args.command == "run":
        return run_recorded(args.db)
    if args.command == "rekey-recordings":
        return rekey_cmd(args.check)
    if args.command == "poll":
        return poll_cmd()
    if args.command == "discover":
        return discover_cmd()
    if args.command == "check-open":
        return check_open_cmd()
    if args.command == "deadlines":
        return deadlines_cmd(args.action, yes=args.yes, cap=args.cap, limit=args.limit, path=args.db)
    if args.command == "install-schedule":
        return schedule_cmd(args.remove)
    return eval_cmd(args.prompt, args.cases, model=args.model, record=args.record)


if __name__ == "__main__":
    sys.exit(main())
