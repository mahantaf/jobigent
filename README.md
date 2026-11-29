# Jobigent

A job-search pipeline for one person. It finds engineering roles, judges each one against a record of what the candidate has actually done, tailors a résumé for the roles worth applying to, and drafts the application form. A human reads and approves everything before anything is sent.

**Status: in active development, single user, not yet packaged.** This repository holds the design, the landing page and a first part of the code: the board readers and the checks written in code. The rest is coming. See [What is in this release](#what-is-in-this-release) and [Status](#status).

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

**In this repository today:** the board readers (step 1) and the code checks of the tailoring floor (step 11), with an invented candidate to run them on. The rest of the diagram is the working system, published part by part; see [What is in this release](#what-is-in-this-release).

The fact ledger is a hand-kept file of the candidate's career facts. No generated sentence may state a number, a technology or a role the ledger does not hold. [ARCHITECTURE.md](ARCHITECTURE.md) has the detail.

## What is in this release

The two ends of the pipeline that stand on their own: reading job boards, and checking text against the fact ledger. Both run offline against example data. Neither calls a model.

| Path | What it is |
|---|---|
| `src/jobagent/ats/` | The board readers' shared parts (one HTTP client with a deadline and a size limit, HTML to text, URL recognition, careers-page fingerprints) and six of the 18 readers: Greenhouse, Lever, Ashby, Y Combinator company pages, Workday and Eightfold, with the pacing the search platforms share. Every reader returns one posting shape, and platform JSON never leaves its module. Also Greenhouse's and Ashby's application forms read as data. |
| `src/jobagent/verify/ledger.py` | Layer 1, the claims check: numbers, technology names, durations, banned phrases, held facts, derived figures, and names a project cannot account for. |
| `src/jobagent/verify/ai_tells.py` | Layer 2: the vocabulary and punctuation that mark text as machine-written. |
| `src/jobagent/verify/clarity.py` | Layer 3, the half written in code: length, density, quantities, one achievement per bullet, jargon. |
| `tools/` | `check_ledger.py` and `check_clarity.py`, the two command-line checks. |
| `examples/candidate/` | An invented candidate: a fact ledger, a bullet bank and a candidate block. |
| `tests/` | 121 tests. They run offline: a test that opens a socket fails. Board replies are hand-written fixtures. |

The example candidate, Robin Vale, is invented, and so is every company, posting and number in `examples/` and `tests/`. The working system runs on one real person's record, which is not in this repository and will not be. Where the code once named that person's own rules, it now reads them from the ledger's `meta` block, and the example ledger shows the shape.

Try it:

```
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
pytest -x -q
python tools/check_ledger.py --ledger examples/candidate/claims.yaml --bank examples/candidate/bullets.tex --candidate examples/candidate/candidate.md
python tools/check_clarity.py --ledger examples/candidate/claims.yaml --bank examples/candidate/bullets.tex
```

Then change a number in `examples/candidate/bullets.tex` and run the first check again.

Two notes for readers of the code. The import name is `jobagent`, the system's working name. Section marks such as `§2.3` in docstrings point into the full design document, which is not published yet; [ARCHITECTURE.md](ARCHITECTURE.md) is its overview.

## Not in this release yet

Each of these exists in the working system. None could be separated from one person's data in time for this release, so none is here.

| Part | Why it is not here yet |
|---|---|
| The database, the job queue and the worker | The schema and its read models cover the whole pipeline and import the scoring and review code. They ship with triage. |
| The model-call module, with logging and replay | It carries the settings of every prompt in the system. It ships with the first prompts. |
| Triage: the rules, the decision model, screening, the evidence check, scoring | The rules in code name one person's targets. They are moving to configuration first. |
| The prompts | Each is being read by hand. Several quote the candidate they were tuned on. |
| The tailor, the résumé layouts and the PDF checks | The layouts and the bullet bank are one person's résumé. An example layout comes with them. |
| The review and its calibration sets | The labels were made on real postings and real pages. Example sets are needed. |
| The answer writer, with its topics and stories | Its material is one person's own writing. |
| The form filler, the API, the console and the browser extension | They sit on top of everything above. |
| Twelve more board readers: four platforms and eight single-company sites | Their notes describe the searches they were recorded from. The four platform readers come next. |
| The setup guide and the scheduling units | Not yet tested on a clean machine. |

## Design principles

**Facts are immutable.** Prose may be rewritten freely. Claims may not change. The check is code first and a model second.

**The model never returns a score.** A model asked for a number anchors on it and bends its other answers to match. Prompts ask for extraction: what the role is, which requirements are met and by which fact. Python computes every score from the extracted fields.

**Every model call is logged.** Each call writes a row with the prompt, its hash, the model and the token counts. Every row a call produces names the model and prompt hash that made it. This cannot be rebuilt later, and tuning a prompt without it is guesswork.

**A small decision model for yes-or-no checks.** Questions that need no generated text go to a small model that returns a choice and its probabilities, at a small fraction of the cost of a general model call. Each new use starts in report mode and is measured against hand labels before it decides anything.

**Prompts are files.** One Markdown file per task, 48 at present, never inline strings. They are revised often and need to diff like code. One module loads them.

**No framework.** Model calls go through one small module on the vendor SDK. Agent loops are plain Python. A framework's abstractions would sit exactly where this design keeps its guarantees: hashed prompts, a log row and a token ceiling for every call, hard caps on every loop, and replay in tests.

**The job queue is a table.** SQLite in WAL mode, one file. Agents are functions: a payload dict in, a result dict out. They queue their successors by returning them. A worker drains the table in three lanes: fetching, triage, and everything else. There is no broker and no ORM.

**Tests replay recorded replies.** Model and job-board responses are recorded once and replayed. The working system's suite has about 6,000 test functions in 293 files. None of them touches the network or a model API. This release carries 121 tests of its own, written against the example data.

**Every loop has a cap.** Discovery stops at 6 iterations, an application at 40 actions, the tailor at 3 revision passes. Each job kind has a token ceiling and each day a cost ceiling. A loop that hits its cap parks and asks. It does not retry.

**The design document binds the code.** One architecture document, about 13,000 lines, describes the system. A conformance test fails when the code and the document disagree. A design change lands in the document before it lands in code.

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

The working system has seven runtime Python dependencies, plus Playwright for the browser jobs. No Docker. This release needs two of them, httpx and PyYAML.

## Status

Jobigent is a working system used daily by one person. It is not a product yet.

| Part | State |
|---|---|
| Polling through 18 board readers | built |
| Discovery by probing and careers-page reading | built |
| Discovery by web search, for arbitrary sites | designed, not built |
| Triage: rules, decision model, screening, evidence check, scoring | built |
| Résumé tailoring with the four layers and the typed review | built |
| Form reading, answer drafts, fill in the user's browser | built |
| Cover letters | designed, being built |
| New console | being built, replacing a single-file console |
| Multi-user support, packaging, install guide | not started |

The table describes the working system, not this repository. What "single user" means in practice: the ledger, the profile, the résumé layouts and the calibration labels in the working system all belong to one person. The public release needs that data separated from the code, with example data in its place. The first part of that work is here. The rest is in progress.

## Coming soon

- The rest of the source, part by part, each with example data. See [Not in this release yet](#not-in-this-release-yet).
- A setup guide that has been tested on a clean machine.
- Notes on calibration: how model judgments were measured against hand labels, and what changed as a result.

There are no install steps for the whole pipeline because none would work yet. Watch the repository to hear when the next part lands.

## License

Apache License 2.0. See [LICENSE](LICENSE).
