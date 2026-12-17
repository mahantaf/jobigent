# Example candidate

Robin Vale is invented. So are Northwind Freight Systems, Tidewater Labs and Lanternfish. Nothing in this folder describes a real person, employer or product. The files exist so the pipeline and the checks have something to run on, and so the tests have a ledger to break.

| File | What it is |
|---|---|
| `claims.yaml` | The fact ledger: roles, projects, facts with their numbers, allowed technologies, banned phrases, audiences. |
| `bullets.tex` | The bullet bank: one LaTeX macro per approved bullet, each with an ID the ledger cites. |
| `candidate.md` | The short candidate block a screening prompt reads. It lists what is not in the inventory. |
| `profile.yaml` | The policy block the offline demo reads: the model, reply limit and token ceiling for each prompt, the thresholds for flags and alarms, and the places at a company. No knob has a default in code. |
| `companies.txt` | The seed list: one invented company a line, with its board's address. |

Run the checks from the repository root:

```
python tools/check_ledger.py --ledger examples/candidate/claims.yaml --bank examples/candidate/bullets.tex --candidate examples/candidate/candidate.md
python tools/check_clarity.py --ledger examples/candidate/claims.yaml --bank examples/candidate/bullets.tex
```

Both print a clean result. To see a failure, change a number in a bullet, name a technology the project does not list, or write "led" where the ledger says "built".

Gate 1's word lists, which titles, locations and phrases are passed over before any model is asked, are the working system's own, in `src/jobagent/agents/triage.py` and `src/jobagent/roles.py`.

The ledger is the only place a fact may come from. The recorded replies under `examples/replies` answer this candidate only: change a fact here and the offline demo stops at the call whose input changed, naming the recording it wanted, until `python -m jobagent.cli rekey-recordings` renames it.
