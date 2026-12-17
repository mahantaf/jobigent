# Jobigent: architecture overview

This is a short public overview. The working system is built from a longer design document that binds the code: a conformance test fails when the two disagree. That document will be published with the source once the single user's own data is separated from it.

## Principles

**Agents for open-ended work, functions for closed-form work.** "Find this company's job listings" is open-ended, because the space of career sites has no bound. An agent with search and fetch tools fits it. "Does this text contain this phrase" is closed-form. A string match is correct, instant, free and easy to audit.

**Cascade by cost, complete by agent.** Each component tries its cheapest capable method first and escalates when that fails. The fast path makes the system cheap enough to leave running. The agent makes it complete.

**Storage is unconditional. Judgment is a column.** Every discovered posting is written before triage runs. Triage updates the row with a verdict, flags and a rationale. It never declines to store.

**Every failure is loud.** A component that produces nothing has to tell "correctly nothing" from "silently broken". An empty result is a state to explain.

**Agents never invent user facts.** Authorization answers, demographics, metrics, dates and titles are configuration or ledger data. No component infers them. A field that cannot be resolved parks the task.

**Every loop has a hard cap.** Iteration limits and cost ceilings on every agent loop. A loop that reaches one parks and asks for input.

## Components

| Component | Shape | Cap | What it does |
|---|---|---|---|
| Worker | a loop over the job table, in three lanes | one job at a time per process | claims jobs, runs their handlers, retries, recovers interrupted work |
| Discovery | reason, act, observe | 6 iterations | turns a company name into a job board and its postings |
| Poller | a nightly diff | none needed | reads every known board, stores new postings, marks missing ones expired |
| Triage | rules, then extraction, then a blind check | two decision calls per run | judges each posting on its title and body |
| Queue | a query, not a service | | what the user reviews tonight |
| Tailor | generate, verify, revise | 3 passes | writes every piece of candidate text from the ledger |
| Application | read, resolve, fill | 40 actions | reads the form, resolves each field, drafts answers |
| Console | a web app over the API | | where the user reads, edits and approves |

Agents are functions. Each takes a payload dict and returns a result dict. They know nothing about HTTP, scheduling or each other. An agent queues its successors by returning them.

## The control plane

The job queue is a SQLite table. There are 12 job kinds. The worker drains the table oldest first within priority, in three lanes:

- **fetch**: polling, discovery and link fetches. This lane makes no model call and needs no API key.
- **triage**: screening and evidence checks, run as several slots at once.
- **main**: tailoring, reviews, forms and every browser job.

A claim is one immediate transaction, so two lanes never take the same job. Each lane recovers only its own interrupted jobs on start.

## A posting's states

```
discovered -> triaged -> queued -> tailored -> applied
     |           |          ^          |
     |           |          +- re-tailor
     |           +- verdict skip ----> rejected
     +- verdict blocked ------------> rejected

any state but applied, once missing from a board that still answers -> expired
```

The move from `triaged` to `queued` is the user's choice. So is the move to `applied`. Once a page is sent, no job replaces it.

## Discovery's cascade

| Step | Method | Handles |
|---|---|---|
| 1 | probe known hiring platforms with slugs derived from the name | the easy fraction |
| 2 | fetch the careers page and look for a platform's fingerprint | slugs nobody would guess |
| 3 | web search, then extraction from the result | the general case |
| 4 | a headless browser, reading the page and its network log | boards rendered by script |
| 5 | mark the company for review | the rest |

Steps 1 and 2 are plain code and are built. Steps 3 and 4 are designed and not built yet. The system records which step resolved each company, so the data says where further work pays.

## Field resolution on a form

```
1. static profile    contact details, links, standard answers, degree, dates
2. answer bank       a normalized match on the question text
3. tailor            free-text questions only, written from the ledger
4. park              screenshot, save state, wait for the user
```

Step 4 is the point. The filler never invents a value.

## Verification of generated text

Prose may be rewritten freely. Claims may not be altered. Four layers:

1. **Claims check, in code.** No number absent from the cited project's facts, no named technology outside its list, no banned phrase, nothing from facts held back for interviews.
2. **Tell lint, in code.** A fixed list of vocabulary and punctuation.
3. **Clarity.** Rules in code for each bullet, then a reader model that restates the page and a judge that compares the restatement with the facts. A restatement the facts do not support is a misread.
4. **Entailment judge, a model.** It lists every assertion the facts do not entail. It never sees the writer's reasoning.

Every judge is asked to extract, never to rate. The model that checks the screener, and the model that reviews the tailor, is a different model from the one whose work it reads.

## Model calls

One module makes every model call. For each call it:

- loads the prompt from its file and hashes it,
- checks the job's token ceiling and the day's cost ceiling,
- validates the reply against that prompt's pydantic schema, and fails the job loudly when it does not fit,
- writes a log row with the prompt, hash, model and token counts,
- replays a recorded reply when running under test.

Decision calls, the yes-or-no and pick-one questions, go to a small decision model through the same module. It returns a choice with a probability for each option. A threshold in code turns that into an action. A failed call decides nothing.

## Design principles of the code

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
