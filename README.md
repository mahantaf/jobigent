# Jobigent

A job-search pipeline for one person. It finds engineering roles, judges each one against a record of what the candidate has actually done, tailors a résumé for the roles worth applying to, and drafts the application form. A human reads and approves everything before anything is sent.

**Status: in active development, single user, not yet packaged.** This repository holds the design and the landing page. The code is coming. See [Status](#status).

## The problem

A job search has two expensive parts. The first is reading: hundreds of postings a week, most of them a clear no for reasons a rule could state. The second is writing: a résumé and a set of answers for each role that fits.

Language models can do both, and both go wrong in the same way. A model asked to rate a posting says 7 out of 10 for nearly all of them. A model asked to tailor a résumé improves it by adding things that are not true: a rounder number, a technology the candidate never used, "led" where the record says "built".

Jobigent is built around those two failures. Models extract and draft. Code scores, checks and decides. Nothing is sent without a person approving it.

## How it works

```mermaid
flowchart TD
    A[Company list] --> B[Discovery<br/>find each company's job board]
    B --> C[Poller<br/>nightly diff through board readers]
    C --> D[(SQLite<br/>every posting stored first)]
    D --> E[Gate 1<br/>rules in code, then a small decision model]
    E -->|passes| F[Triage<br/>a model extracts requirements and cites evidence]
    F --> G[Evidence check<br/>a second model rules on each citation, blind]
    G --> H[Score computed in code]
    H --> I[Queue for human review]
    I --> J[Tailor<br/>build a résumé from the fact ledger]
    J --> K[Verification layers<br/>claims, tells, clarity, entailment]
    K -->|fails| J
    K -->|passes| R[Typed review<br/>a different model reads the page]
    R --> M[Form reader and answer drafts]
    M --> N{Human approves}
    N -->|yes| O[Human submits]
    N -->|no| I
    FL[(Fact ledger)] -.-> F
    FL -.-> J
    FL -.-> K
    FL -.-> M
```

### 1. Discovery and polling

A company starts as a name. Discovery turns the name into a job board by probing known hiring platforms and reading the company's careers page. The poller then reads every board each night and stores what changed.

Boards are read through adapters. There are 18 today: 10 for hiring platforms (Greenhouse, Lever, Ashby, Workday, Eightfold, Phenom, Oracle Recruiting Cloud, SAP SuccessFactors, Radancy TalentBrew and Y Combinator company pages) and 8 for single-company career sites. Every adapter returns the same five-field posting shape. Platform-specific JSON never leaves the adapter.

An empty result is treated as a state to explain. A wrong board slug returns valid JSON with an empty list and looks exactly like "no openings". A board that returns nothing three nights in a row raises an alarm that stays until someone fixes it.

### 2. Triage

Every posting is written to the database before anything judges it. A rejected posting that was never stored would look new again tomorrow and cost another model call, every night.

Triage then runs cheapest first:

1. **Rules in code.** Phrases the user has marked as disqualifying, location, contract and short-term titles, seniority outside the target, and fields outside the target. A match is a skip with no model call.
2. **A small decision model.** It answers typed yes-or-no and pick-one questions with a probability for each option. It rejects a posting only when it is nearly certain. A failed call decides nothing.
3. **A screening model.** It splits the posting into requirements and, for each one, cites facts from the candidate's ledger that meet it.
4. **A checking model.** A different model rules on whether each cited fact supports its claim. It sees the posting, the ledger and the citations. It never sees the screening model's reasoning, verdict or score.
5. **A score, computed in code** from those rulings. The check can only lower it.

Everything short of a hard rule is a flag on the row, not a rejection. The user sees the flags and decides.

### 3. The fact ledger

The ledger is a hand-maintained YAML file of the candidate's career facts, grouped by project. Each project lists what the person's role was, the facts with their numbers, the technologies that may be named, phrases that must never be used, and which facts are held back for interviews.

Every generated sentence must be entailed by the facts of one project. A sentence may not:

- state a number that is not in that project's facts,
- name a technology outside that project's list,
- use a phrase the project bans,
- claim a larger role than the record gives. "Led", "owned" and "architected" are three different claims.

### 4. Tailoring, with layered verification

The tailor builds a two-page résumé for one posting from a bank of approved bullets, a set of base layouts and the ledger. The loop is generate, verify, revise, capped at 3 passes. Four layers check each page:

| Layer | Kind | What it catches |
|---|---|---|
| 1. Claims | code | numbers, technology names, durations and banned phrases the cited facts do not back |
| 2. Tells | code | the vocabulary and punctuation that mark text as machine-written |
| 3. Clarity | code, then a model | one achievement per bullet, limits on length, named technologies and numbers; a reader model restates the page and a judge compares the restatement to the facts |
| 4. Entailment | model | "list every assertion not entailed by these facts", asked of a model that never sees the writer's reasoning |

The layers written in code run first. The paid ones run only on a page that is already clean. The PDF is compiled with Tectonic and checked again as a PDF: page count, links, text.

A separate review then reads the compiled page beside the posting, as a recruiter would, and proposes fixes that name bullets from the bank. Its score is computed in code. The reviewer is a different model from the writer, because model judges tend to favor their own output.

### 5. Application forms

The form reader reads an application form and maps each field to a line of the user's profile. The order of resolution is strict:

1. the static profile,
2. a bank of answers the user has already approved,
3. the tailor, for free-text questions only, writing from the ledger under the same checks,
4. park the application and ask.

A field the profile cannot resolve is never guessed. The application parks with a screenshot and waits. A parked application costs a few minutes of attention. A guessed answer to a legal question can cost much more.

### 6. A human approves everything

The console shows each posting's requirements, the evidence cited for each, the score breakdown, the tailored page, the review and the drafted answers. The user edits, approves and submits. A browser extension fills the form in the user's own browser, and the user clicks Submit.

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
