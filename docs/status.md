# Status

Jobigent is a working system used daily by one person. It is not a product yet.

Since Dec 16, 2026, every release of the working system publishes its full code here, with that person's record, profile, resume layouts, stories and calibration labels replaced by an invented candidate's or left out.

| Part | Working system | This repository |
|---|---|---|
| Polling through 21 board readers | built | the code |
| Discovery by probing and careers-page reading | built | the code |
| Triage: rules in code, screening, evidence check, scoring | built | the code, tested on recorded replies |
| Resume tailoring with its checks and the typed review | built | the code; the real layouts and labels stay private |
| Form reading, answer drafts, filling in the user's browser | built | the code |
| Cover letters | being tested | the code |
| Console | built | `ui/` |
| Multi-user support, packaging, install guide | not started | |

## What stays private

The record of the real candidate (facts, stories, topics, writing samples), the profile with the answers a form asks, the resume layouts and the calibration labels. They are one person's data. The code reads them from `config/`, which here holds the example candidate's.

## Coming next

- The offline end-to-end run on recorded replies, back on the full code.
- Example data for tailoring, answers and letters, so they run here on the example candidate too.
- A setup guide tested on a clean machine.
- Notes on calibration: how model judgments were measured against hand labels, and what changed as a result.
