# Walkthrough

The recorded run below is the first release's offline demo. Since the full code was published on Dec 16, 2026, its command is being brought back on it; until then `pytest -x -q` runs everything offline.

```
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
pytest -x -q
python -m jobagent.cli run --recorded
```

The last command needs no network and no key. It reads four job boards from recorded replies, stores twelve postings, and takes each one through triage:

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

## The recorded replies are hand-written

The model replies under `examples/replies/` were written by hand, one for each behavior above. They are not a model's output, and the token counts in them are estimates. They exist so the code after the model call can be run and tested by anyone: the working system's own tests replay recordings in the same way, from the same kind of file. What this release shows is what the code does with a reply, not how good any model's replies are.

## With a model key

```
pip install -e '.[live]'
export JOBAGENT_ANTHROPIC_API_KEY=...
python -m jobagent.cli run --recorded-boards --db var/live.db
```

This sends the two prompts to a live model for the four postings that pass gate 1, on the recorded boards. It costs money, the model named in `examples/candidate/profile.yaml` must be one your key can call, and this path was not exercised for this release: it is the working system's call with parts cut (see below), and the cut version has run only on recordings.

To use your own record, copy `examples/candidate/`, replace every fact and every list, and set `JOBAGENT_CONFIG` to the copy. Without `--recorded-boards` the boards are fetched live from the companies on your seed list.

