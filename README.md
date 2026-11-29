# Jobigent

A job-search pipeline for one person. It finds engineering roles, judges each one against a record of what the candidate has actually done, tailors a résumé for the roles worth applying to, and drafts the application form. A human reads and approves everything before anything is sent.

**Status: in active development, single user, not yet packaged.** This repository holds the design and the landing page. The code is coming. See [Status](#status).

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

The fact ledger is a hand-kept file of the candidate's career facts. No generated sentence may state a number, a technology or a role the ledger does not hold. [ARCHITECTURE.md](ARCHITECTURE.md) has the detail.

## Design principles

**Facts are immutable.** Prose may be rewritten freely. Claims may not change. The check is code first and a model second.

**The model never returns a score.** A model asked for a number anchors on it and bends its other answers to match. Prompts ask for extraction: what the role is, which requirements are met and by which fact. Python computes every score from the extracted fields.

**Every model call is logged.** Each call writes a row with the prompt, its hash, the model and the token counts. Every row a call produces names the model and prompt hash that made it. This cannot be rebuilt later, and tuning a prompt without it is guesswork.

**A small decision model for yes-or-no checks.** Questions that need no generated text go to a small model that returns a choice and its probabilities, at a small fraction of the cost of a general model call. Each new use starts in report mode and is measured against hand labels before it decides anything.

**Prompts are files.** One Markdown file per task, 48 at present, never inline strings. They are revised often and need to diff like code. One module loads them.

**No framework.** Model calls go through one small module on the vendor SDK. Agent loops are plain Python. A framework's abstractions would sit exactly where this design keeps its guarantees: hashed prompts, a log row and a token ceiling for every call, hard caps on every loop, and replay in tests.

**The job queue is a table.** SQLite in WAL mode, one file. Agents are functions: a payload dict in, a result dict out. They queue their successors by returning them. A worker drains the table in three lanes: fetching, triage, and everything else. There is no broker and no ORM.

**Tests replay recorded replies.** Model and job-board responses are recorded once and replayed. The suite has about 6,000 test functions in 293 files. None of them touches the network or a model API.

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

There are seven runtime Python dependencies, plus Playwright for the browser jobs. No Docker.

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

What "single user" means in practice: the ledger, the profile, the résumé layouts and the calibration labels in the working system all belong to one person. The public release needs that data separated from the code, with example data in its place. That work is in progress.

## Coming soon

- The source code, with an example ledger and profile.
- A setup guide that has been tested on a clean machine.
- Notes on calibration: how model judgments were measured against hand labels, and what changed as a result.

There are no install steps here because none would work yet. Watch the repository to hear when the code lands.

## License

Apache License 2.0. See [LICENSE](LICENSE).
