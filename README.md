# Jobigent

Jobigent is a job-search pipeline for one person. It reads job boards each night, judges every posting against a hand-kept record of what the candidate has done, tailors a resume for the roles worth applying to, and drafts the application form. A person approves everything before it is sent.

The full system is in daily use by one person. Every release of it publishes its full code here, with that person's record replaced by an invented candidate. [Status](docs/status.md) says what runs here today and what comes next.

In use so far: 36,785 postings stored, about 80% of them dropped before a model call, 111 applications sent.

## How it works

![How Jobigent works: sixteen numbered steps from a job board to an application you approve](docs/how-it-works.svg)

| Steps | Where | What happens |
|---|---|---|
| 1 to 3 | Top row | 18 board readers poll each night. Every posting is stored before anything judges it, then queued. |
| 4 to 9 | Triage floor | Rules in code and a small decision model drop the clear cases. A screening model cites a ledger fact for each requirement, a second model checks each citation blind, and code computes the score. You pick the roles. |
| 10 to 16 | Tailoring floor | The tailor builds a resume from the fact ledger. Code checks and an entailment judge send it back for at most 3 passes. A different model reviews the compiled page, form answers come from your profile and are never guessed, and you approve and submit. |

**In this repository today:** steps 1 to 8, without the small decision model of step 5, and the code checks of step 11. The diagram shows the working system; the rest of it is published part by part.

The fact ledger is a hand-kept file of the candidate's career facts. No generated sentence may state a number, a technology or a role the ledger does not hold. [ARCHITECTURE.md](ARCHITECTURE.md) has the detail.

## Why it is built this way

Language models fail at this work in two ways. Asked to rate a posting, a model says 7 out of 10 for nearly all of them. Asked to tailor a resume, it adds things that are not true: a rounder number, a technology the candidate never used, "led" where the record says "built".

So models extract and draft, and code scores, checks and decides.

- **The model never returns a score.** It lists what a posting asks for and cites a fact for each part it calls met. The reply's schema refuses a score. Python computes the fit and the verdict.
- **Facts are immutable.** The fact ledger is a hand-kept file of career facts. No generated sentence may state a number, a technology or a role the ledger does not hold.
- **A second reader checks every citation blind.** It never sees the first reader's reasons or verdict. Its rulings can lower a score and never raise one.
- **Every call is logged and every loop is capped.** Each model call writes a row with its prompt hash, model and token counts. A loop that hits its cap parks and asks. It does not retry.
- **No framework.** Model calls go through one module on the vendor SDK. The job queue is a SQLite table. Tests replay recorded replies and never touch the network.

[ARCHITECTURE.md](ARCHITECTURE.md) has all ten, with the reasons for each.

## Run it

```
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
pytest -x -q
```

The tests need no network and no key: model and board replies are recorded, and a test that opens a socket fails. The first release's end-to-end run on recorded replies, which polls four boards, stores twelve postings and takes each through triage, is being brought back on the full code. [The walkthrough](docs/walkthrough.md) shows its output and what to look for in it.

## What is in the repository

The full code of the working system: 21 board readers, the nightly poll, discovery, triage with its rules, schemas, score and evidence check, the job queue and worker, the model-call module with its log and replay, the tailor and its checks, the review, the answer and letter writer, the form filler, the API, the console in `ui/`, and 275 tests.

The example candidate, Robin Vale, is invented, and so is every company, posting and number in `examples/` and `tests/`. The working system runs on one real person's record, which is not in this repository and will not be. [The repository map](docs/repository.md) says what each path is.

## Stack

Python 3.11+, standard library first. SQLite in WAL mode with raw SQL as both datastore and queue. FastAPI, the Anthropic SDK, pydantic, httpx, Playwright, Tectonic, and a React and TypeScript console. No Docker, no ORM, no broker, no agent framework. [ARCHITECTURE.md](ARCHITECTURE.md) has the full table and what each choice replaced.

## More

- [Jobigent's website](https://mahantp.dev/jobigent)
- [The author's portfolio](https://mahantp.dev)
- [ARCHITECTURE.md](ARCHITECTURE.md): the design, the principles and the stack
- [docs/walkthrough.md](docs/walkthrough.md): the recorded run and what it shows
- [docs/repository.md](docs/repository.md): what each path is
- [docs/status.md](docs/status.md): what is built, what is published, what comes next
- [examples/README.md](examples/README.md): what each example posting is there to show

## License

Apache License 2.0. See [LICENSE](LICENSE).
