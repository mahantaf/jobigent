# Jobigent

A job-search pipeline for one person. It finds engineering roles, judges each one against a record of what the candidate has actually done, tailors a résumé for the roles worth applying to, and drafts the application form. A human reads and approves everything before anything is sent.

**Status: in active development, single user, not yet packaged.** This repository holds the design and the first half of the pipeline as code that runs: job boards read, every posting stored, rules in code, a screening model and a second reader, and a fit score computed in Python. It runs end to end on an invented candidate with no API key. The second half, tailoring and applying, is not here yet. See [What runs today](#what-runs-today) and [Status](#status).

## The problem

A job search has two expensive parts. The first is reading: hundreds of postings a week, most of them a clear no for reasons a rule could state. The second is writing: a résumé and a set of answers for each role that fits.

Language models can do both, and both go wrong in the same way. A model asked to rate a posting says 7 out of 10 for nearly all of them. A model asked to tailor a résumé improves it by adding things that are not true: a rounder number, a technology the candidate never used, "led" where the record says "built".

Jobigent is built around those two failures. Models extract and draft. Code scores, checks and decides. Nothing is sent without a person approving it.

## How it works

![How Jobigent works: sixteen numbered steps from a job board to an application you approve](docs/how-it-works.svg)

| Steps | Where | What happens |
|---|---|---|
| 1 to 3 | Top row | 18 board readers poll each night. Every posting is stored before anything judges it, then queued. |
| 4 to 9 | Triage floor | Rules in code and a small decision model drop the clear cases. A screening model cites a ledger fact for each requirement, a second model checks each citation blind, and code computes the score. You pick the roles. |
| 10 to 16 | Tailoring floor | The tailor builds a résumé from the fact ledger. Code checks and an entailment judge send it back for at most 3 passes. A different model reviews the compiled page, form answers come from your profile and are never guessed, and you approve and submit. |

**In this repository today:** steps 1 to 8, without the small decision model of step 5, and the code checks of step 11. The diagram shows the working system; the rest of it is published part by part.

The fact ledger is a hand-kept file of the candidate's career facts. No generated sentence may state a number, a technology or a role the ledger does not hold. [ARCHITECTURE.md](ARCHITECTURE.md) has the detail.

## What runs today

```
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
pytest -x -q
python -m jobagent.cli run --recorded
```

The last command needs no network and no key. It reads three job boards from recorded replies, stores twelve postings, and takes each one through triage:

```
ran 16 jobs
poll: 4 boards, 12 new postings stored, 0 entries that would not parse, 1 empty or failed
  Quillfeather (greenhouse/quillfether): HTTP 404, day 1
jobs: 16 done
model calls logged: 7 (39100 tokens in, 2341 out)

  1  apply      92  triaged     Kestrel Yard: Backend Engineer, Scheduling
     Apply: fit 92%, and every required row of weight 4 or 5 is met.
     flags: met_without_evidence
  6  apply      92  triaged     Pinecrest Metering: Software Engineer, Evaluation Tooling
     Apply: fit 92%, and every required row of weight 4 or 5 is met.
     flags: asks for 8+ years of experience, answers applications within two weeks, yoe_above_8
 10  consider   83  triaged     Saltmarsh Analytics: Software Engineer, Pipelines
     Consider: required row 3 (weight 4), 'Experience operating Kubernetes clusters in production', is not fully met.
     flags: a team of nine
  9  skip       30  rejected    Pinecrest Metering: Platform Engineer, Data Plane
     Skip: fit 30% is under 55%.
     flags: on site in Columbus, met_without_evidence
  2  skip        -  rejected    Kestrel Yard: Engineering Manager, Platform
     off-target title: Manager
  ...
```

What that run shows, in the order it happens:

1. **Storage comes first.** All twelve postings are in the database before any rule or model sees one. A rejected posting that is not stored comes back as new the next night and is paid for again.
2. **Eight never reach a model.** Gate 1 is string matching in code: a phrase marked as disqualifying, a location clearly elsewhere, a title for short-term work, a level or a field this candidate is not looking for. Each keeps its reason and can be overridden.
3. **The model extracts and never scores.** For the other four it lists each qualification the posting asks for, splits it into parts, and cites a ledger fact for each part it calls met. The prompt has no field for a score and the reply's schema refuses one.
4. **Code checks every quote and every citation.** A requirement that is not in the posting word for word earns nothing. A skill "met" by citing no ledger fact earns nothing and is flagged (`met_without_evidence`).
5. **A second reader checks the citations blind.** It sees the rows and the cited facts, never the first reader's reasons or verdict. Its rulings can lower a score and never raise one. For posting 10 it read one citation as partial: the fit fell from 100 to 83 and the verdict from apply to consider.
6. **The verdict is Python's.** For posting 9 the model said "consider". Its core requirement is missing, the fit is 30, and the verdict is skip. A model's own skip is the one thing that overrules code.
7. **An empty board is counted, not accepted.** The fourth company's slug is misspelt, so its board answers 404. The poll records the error and day 1 of its streak. After three days it is an alarm (`python -m jobagent.cli alarms`), because a wrong slug looks exactly like no openings.

Look closer:

```
python -m jobagent.cli show 10        # each row, each citation, each ruling, both prompt hashes
python -m jobagent.cli postings       # the list again, from the database
python tools/check_ledger.py --ledger examples/candidate/claims.yaml --bank examples/candidate/bullets.tex --candidate examples/candidate/candidate.md
python tools/check_clarity.py --ledger examples/candidate/claims.yaml --bank examples/candidate/bullets.tex
```

Then break something. Change a fact in `examples/candidate/claims.yaml` or a word in a posting under `examples/boards/`, delete `var/jobigent.db`, and run again: the run stops at the call whose input changed and names the recording it wanted. A recording answers exactly one filled prompt. [examples/README.md](examples/README.md) says what each example posting is there to show.

### The recorded replies are hand-written

The model replies under `examples/replies/` were written by hand, one for each behavior above. They are not a model's output, and the token counts in them are estimates. They exist so the code after the model call can be run and tested by anyone: the working system's own tests replay recordings in the same way, from the same kind of file. What this release shows is what the code does with a reply, not how good any model's replies are.

### With a model key

```
pip install -e '.[live]'
export JOBAGENT_ANTHROPIC_API_KEY=...
python -m jobagent.cli run --recorded-boards --db var/live.db
```

This sends the two prompts to a live model for the four postings that pass gate 1, on the recorded boards. It costs money, the model named in `examples/candidate/profile.yaml` must be one your key can call, and this path was not exercised for this release: it is the working system's call with parts cut (see below), and the cut version has run only on recordings.

To use your own record, copy `examples/candidate/`, replace every fact and every list, and set `JOBAGENT_CONFIG` to the copy. Without `--recorded-boards` the boards are fetched live from the companies on your seed list.

## What is in the repository

| Path | What it is | How it relates to the working system |
|---|---|---|
| `src/jobagent/ats/` | Six of the 18 board readers (Greenhouse, Lever, Ashby, Y Combinator company pages, Workday, Eightfold), their shared HTTP client, HTML to text, URL recognition. Two application forms read as data. | The system's code. |
| `src/jobagent/agents/triage.py` | Gate 1's rules, the reply schemas, the score, the verdict, the flags, the candidate block, the evidence check. | The system's module, cut. What was cut is listed at its top. |
| `src/jobagent/agents/poll.py` | The nightly poll of ATS boards: store, expire, count empty boards. | The system's module, cut. |
| `src/jobagent/prompts/` | `triage.md` and `evidence_check.md`. | The system's prompts with what they said about one person taken out. |
| `src/jobagent/db.py` | Connection, transactions, migration, row access, the shared queries. | Reduced. The functions are the system's; the schema is 4 tables of its 20. |
| `src/jobagent/jobs.py`, `worker.py` | The job queue as a table: claim, run, park, defer, retry, recover, three lanes. | Reduced. No cancelling, no overnight run, one triage worker. |
| `src/jobagent/llm.py` | Prompt loading, hashing, the token ceiling, the call log, replay. | Reduced. No cost ceilings, no batches, no decision model. |
| `src/jobagent/cli.py`, `recorded.py`, `tools/rekey_recordings.py` | The command line above, boards answered from files, and a tool that renames recordings after an edit. | Written for this repository. |
| `src/jobagent/verify/` | The first three of the tailoring checks, the parts written in code: claims against the ledger, machine-written vocabulary, clarity. | The system's code. |
| `examples/` | An invented candidate, three recorded boards, seven hand-written replies. | Invented. Nothing is copied from real data. |
| `tests/` | 232 tests. A test that opens a socket fails. | Written for this repository. |

Every module's docstring says which of those it is. "Reduced" means a smaller version of the system's module: the functions that are there are the ones the system runs, and whole features that belong to unpublished stages are absent, not stubbed.

The example candidate, Robin Vale, is invented, and so is every company, posting and number in `examples/` and `tests/`. The working system runs on one real person's record, which is not in this repository and will not be. Where the code once held that person's own rules, it now reads them from files: gate 1's word lists from `targets.yaml`, the policy knobs from `profile.yaml`, the ledger's own rules from its `meta` block.

Two notes for readers of the code. The import name is `jobagent`, the system's working name. Section marks such as `§2.3` in docstrings point into the full design document, which is not published yet; [ARCHITECTURE.md](ARCHITECTURE.md) is its overview.

## Not in this repository yet

Each of these exists in the working system.

| Part | Why it is not here yet |
|---|---|
| The small decision model that reads a posting before the screening model | Its prompts were tuned on one person's labels and are being rewritten for an example. |
| Discovery: finding a company's board from its name | It ships with the four remaining platform readers. Here a seed line gives the board's address. |
| The day's cost ceiling, the overnight run and its batches | They sit on a price table and a schedule that ship with the setup guide. The per-job token ceiling is here. |
| The per-company cap and the queue the user picks from | They belong to the step where a person chooses, which ships with the console. |
| The tailor, the résumé layouts and the PDF checks | The layouts and the bullet bank are one person's résumé. An example layout comes with them. |
| The review and its calibration sets | The labels were made on real postings and real pages. Example sets are needed. |
| The answer writer, with its topics and stories | Its material is one person's own writing. |
| The form filler, the API, the console and the browser extension | They sit on top of everything above. |
| Twelve more board readers: four platforms and eight single-company sites | Their notes describe the searches they were recorded from. The four platform readers come next. |
| The setup guide and the scheduling units | Not yet tested on a clean machine. |

## Design principles

**Facts are immutable.** Prose may be rewritten freely. Claims may not change. The check is code first and a model second.

**The model never returns a score.** A model asked for a number anchors on it and bends its other answers to match. Prompts ask for extraction: what the role is, which requirements are met and by which fact. Python computes every score from the extracted fields. In this repository: `agents/triage.py`, `scoring` and `decide`.

**Every model call is logged.** Each call writes a row with the prompt, its hash, the model and the token counts. Every row a call produces names the model and prompt hash that made it. This cannot be rebuilt later, and tuning a prompt without it is guesswork. In this repository: `llm.py`, `call` and `log_call`.

**A small decision model for yes-or-no checks.** Questions that need no generated text go to a small model that returns a choice and its probabilities, at a small fraction of the cost of a general model call. Each new use starts in report mode and is measured against hand labels before it decides anything.

**Prompts are files.** One Markdown file per task, never inline strings. The working system has 57; two are here. They are revised often and need to diff like code. One module loads them.

**No framework.** Model calls go through one small module on the vendor SDK. Agent loops are plain Python. A framework's abstractions would sit exactly where this design keeps its guarantees: hashed prompts, a log row and a token ceiling for every call, hard caps on every loop, and replay in tests.

**The job queue is a table.** SQLite in WAL mode, one file. Agents are functions: a payload dict in, a result dict out. They queue their successors by returning them. A worker drains the table in three lanes: fetching, triage, and everything else. There is no broker and no ORM. In this repository: `jobs.py`, 300 lines.

**Tests replay recorded replies.** Model and job-board responses are recorded once and replayed. The working system's suite has several thousand test functions, and none of them touches the network or a model API. This repository carries 232 tests of its own, written against the example data.

**Every loop has a cap.** Discovery stops at 6 iterations, an application at 40 actions, the tailor at 3 revision passes. Each job kind has a token ceiling and each day a cost ceiling. A loop that hits its cap parks and asks. It does not retry.

**The design document binds the code.** One architecture document describes the system. A conformance test fails when the code and the document disagree. A design change lands in the document before it lands in code.

## Stack

| Layer | Choice | Instead of |
|---|---|---|
| Language | Python 3.11+, standard library first | |
| Datastore and queue | SQLite, raw SQL, WAL mode | Postgres, an ORM, Celery, Redis |
| API | FastAPI on uvicorn | |
| Model calls | the Anthropic SDK, from one module | LangChain, LangGraph, LlamaIndex, agent SDKs |
| Decision calls | a small decision model over an AI gateway, plain HTTP | a second general model call per check |
| Model replies | one pydantic schema per prompt | |
| HTTP | httpx | |
| Browser | Playwright, launched per job and torn down | a browser agent |
| PDF | Tectonic to compile, pypdf to read | a full TeX distribution, poppler |
| Console | React and TypeScript, built by Vite to static files | a Node server at run time |
| Extension | plain JavaScript, Manifest V3, no build step | |
| Scheduling | systemd user units or launchd agents | cron |
| Tests | pytest, offline | live calls in tests |

The table is the working system's. This repository needs three packages to run, httpx, PyYAML and pydantic, and the Anthropic SDK only for a live call. No Docker.

## Status

Jobigent is a working system used daily by one person. It is not a product yet.

| Part | Working system | This repository |
|---|---|---|
| Polling through 18 board readers | built | 6 readers; the poll of ATS boards |
| Discovery by probing and careers-page reading | built | not yet |
| Discovery by web search, for arbitrary sites | designed, not built | |
| Triage: rules in code, screening, evidence check, scoring | built | here, and it runs |
| Triage: the decision model before screening | built | not yet |
| Résumé tailoring with the four layers and the typed review | built | the three code checks only |
| Form reading, answer drafts, fill in the user's browser | built | two forms read as data |
| Cover letters | designed, being built | |
| New console | being built, replacing a single-file console | not yet |
| Multi-user support, packaging, install guide | not started | |

What "single user" means in practice: the ledger, the profile, the résumé layouts and the calibration labels in the working system all belong to one person. A public release needs that data separated from the code, with example data in its place. That is done for the first half of the pipeline and in progress for the second.

## Coming next

- The four remaining platform readers, with discovery.
- The tailor, with an example layout, and the rest of the checks.
- A setup guide that has been tested on a clean machine.
- Notes on calibration: how model judgments were measured against hand labels, and what changed as a result.

There are no install steps for the whole pipeline because none would work yet. The commands above run everything that is here.

## License

Apache License 2.0. See [LICENSE](LICENSE).
