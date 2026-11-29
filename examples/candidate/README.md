# Example candidate

Robin Vale is invented. So are Northwind Freight Systems, Tidewater Labs and Lanternfish. Nothing in this folder describes a real person, employer or product. The files exist so the checks in `src/jobagent/verify/` have something to run on, and so the tests have a ledger to break.

| File | What it is |
|---|---|
| `claims.yaml` | The fact ledger: roles, projects, facts with their numbers, allowed technologies, banned phrases, audiences. |
| `bullets.tex` | The bullet bank: one LaTeX macro per approved bullet, each with an ID the ledger cites. |
| `candidate.md` | The short candidate block a screening prompt reads. It lists what is not in the inventory. |

Run the checks from the repository root:

```
python tools/check_ledger.py --ledger examples/candidate/claims.yaml --bank examples/candidate/bullets.tex --candidate examples/candidate/candidate.md
python tools/check_clarity.py --ledger examples/candidate/claims.yaml --bank examples/candidate/bullets.tex
```

Both print a clean result. To see a failure, change a number in a bullet, name a technology the project does not list, or write "led" where the ledger says "built".

To use your own record, copy the folder, replace every fact with yours, and keep the shape. The ledger is the only place a fact may come from.
