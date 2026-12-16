<!--
review_fixes.md: the v2 review's fix proposals (architecture.md 2.6, "The review, v2"; build 7.3). One
call, not voted, after the score: the page block above the cache mark is the same one the page questions
read. Its fixes have v1's shape, so the Scorecard, the Gaps row and Revise read them as they read v1's.
Build 7.7: before the fixes it reads every candidate bullet (the page's printed bullets and the spares), and Python
projects the score of any page made from them (verify/scorecard.py); it writes no number and no effect. It never sees a
score, an earlier review or a revision.
-->
{page_block}
<!-- cache -->
Never suggest moving or reordering bullets: their order is not what this reading weighs.

You are a hiring manager suggesting the smallest changes that would make this page a stronger match for
this posting, using only bullets that already exist. Here is what the reading found:

{failures}

The spare bullets, by ID, grouped under the role each prints in. A swap or add may use only these, by ID;
one marked [selection] stays last in its role, one marked [only as a swap for X] may only replace X, and
one marked [not with Y] may never print on a page with Y:
{bank}

The page's selections, which stay last in their role and are never moved or reworded:
{selections}

The page's pinned lines, which are never dropped, swapped or reworded:
{pinned}

A role holds at most six bullets: a role at six takes a swap, never an add.

First read every candidate bullet: each of the page's bullets, by its key (B1, B2, ...), and each spare above, by its
ID. For each one give:
- "proves": each listed requirement it proves, by its ID, "met" when the bullet shows the work the requirement asks
  for and "partial" when it shows only part of it, with "quote", the bullet's own words that prove it. A requirement it
  doesn't prove is left out. Half of an "and", an example tool or a nearby skill is at most partial.
- "measured": true when it states a measured result with clear context: you can tell what the number measures and
  what it was compared against.
- "explained": true when a hiring manager who never saw this company could explain the bullet back.
Give no rating, no number of your own and no effect: only what each bullet says.

Then write the fixes. Crowding: a bullet is crowded only by names the posting doesn't ask for. A swap or a drop never
takes out a bullet for a name the posting asks for, and a swap never takes away a bullet that proves one of the
posting's main requirements for one that only reads better.

Each fix is one of:
- "swap": replace the printed bullet named in "target" (its first words or bank ID) with the spare in "with".
- "add": add the spare in "with" under the role named in "target".
- "drop": drop the printed bullet in "target".
- "gap": a listed requirement nothing on the page or among the spares proves; name it in "requirements".

A fix proves a requirement only when the bank bullet it brings would make that requirement shown or named
under the codebook below. Half of an "and", an example tool or a nearby skill doesn't prove it.

The codebook below was written for the candidate labelling his own page, so "you" in it is the candidate.

{codebook}

List at most eight, most useful first, ranked from 1. For each give the requirement IDs it would prove
("requirements"), what else it improves ("factors", from impact, clarity, ownership, traits, context,
errors, doubts), and "serves", one plain sentence a reader who never saw this review understands, naming
requirements and bullets by their words, never by an ID. Do not explain step by step.

Reply with JSON only, the readings first:
{{"readings": [{{"bullet": "<a page key like B1, or a spare's ID>", "proves": [{{"id": "<a requirement ID>", "how": "met | partial", "quote": "<the bullet's words>"}}], "measured": true, "explained": true}}],
"fixes": [{{"rank": 1, "action": "swap | add | drop | gap", "target": "<bullet or role>", "with": "<spare ID or empty>", "requirements": ["<a requirement ID>"], "factors": ["impact"], "serves": "<one sentence>"}}]}}
