# Examples

Everything under this folder is invented and hand-written. No file here was recorded from a real job board, a real model or a real person.

| Folder | What it holds |
|---|---|
| `candidate/` | An invented candidate, Robin Vale: the fact ledger, the bullet bank, the candidate block, the policy knobs (`profile.yaml`) and the seed list of companies. See its own README. |
| `boards/` | What three job boards would answer, one file a board, at `<platform>/<slug>.json`. Four invented companies are on the seed list; the fourth has a misspelt slug and no file, so its board answers 404. |
| `replies/` | What a model would answer, one file a call, at `<prompt>/<key>.json`. Each was written by hand to show one behavior. None is a model's output, and the token counts in them are estimates. |

## The offline demo

```
python -m jobagent.cli run --recorded
```

It needs no network and no key. It polls the three boards below and the misspelt fourth, stores twelve postings in `var/jobigent.db` (or the file `--db` names), takes each through gate 1, triage and the evidence check on the recorded replies, and prints each posting's verdict, fit, state and reason. Delete `var/jobigent.db` to run it from the start again.

## How a recorded reply is found

A reply's file name is a hash of the model's name and of every character the model would have read: the prompt file, the candidate block built from the ledger, and the posting. A recording therefore answers exactly one filled prompt. Change the prompt, a fact in the ledger or a word of a posting, and the run stops at that call and names the file it wanted. Nothing falls back to a nearby recording.

After an edit you meant, `python -m jobagent.cli rekey-recordings` renames each example reply to the name now wanted, using the `for` line each one carries. It renames files and nothing else: whether the hand-written reply still fits your edit is for you to read.

## What each example posting shows

| Posting | What happens |
|---|---|
| Kestrel Yard, Backend Engineer, Scheduling | Goes to the model. Apply at 92. The model called Terraform partly met and cited only the candidate's own text; code gives a skill with no ledger fact nothing and flags it. |
| Kestrel Yard, Engineering Manager | Gate 1: an off-target title, a manager's. No model call. |
| Kestrel Yard, Software Engineering Intern | Gate 1: a title for short-term work. |
| Kestrel Yard, Backend Engineer in Berlin | Gate 1: the location rule. |
| Kestrel Yard, Backend Engineer, Port Systems | Gate 1: a hard-stop phrase, U.S. Person, in the description. Blocked. |
| Pinecrest Metering, Software Engineer, Evaluation Tooling | Apply at 92. Asks for 8+ years, which is a flag and never a rejection. The second reader notes a qualification no row covered. |
| Pinecrest Metering, Account Executive | Gate 1: the title names no engineering work. |
| Pinecrest Metering, Solutions Engineer | Gate 1: the field table, read in the title's role. |
| Pinecrest Metering, Software Engineer, Meter Ingest | The model said consider. Its core requirement is missing, so the fit computed in code is 30 and the verdict is skip. |
| Saltmarsh Analytics, Software Engineer, Pipelines | The model said apply with every row met. The second reader, who never sees the first one's reasons, read one citation as partial. The fit fell from 100 to 83 and the verdict to consider. |
| Saltmarsh Analytics, Firmware Engineer | Gate 1: the field table. |
| Saltmarsh Analytics, Office Coordinator | Gate 1: no engineering work. |
| Quillfeather | No posting: the board's slug is wrong, the poll records HTTP 404 and counts day 1 of its empty streak. |
