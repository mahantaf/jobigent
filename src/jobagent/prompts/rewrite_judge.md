<!--
rewrite_judge.md: the before-and-after judge (architecture.md 2.6). One call per
pass, on every rewrite that passed the rule checks. It never sees the posting's
fit, the review or the tailor's reasoning, and the recruiter review never decides
whether a rewrite is true: this does. Extraction, not rating. Any claim listed, or
a rewrite left unanswered, falls back to the bank's text in that same pass, in Python.

Field: {rewrites}
  Each rewrite: its bank ID, Before (the approved bank text), After, the Role line
  of its projects, and the facts it cites.

The set in tests/fixtures/eval/rewrite_judge.jsonl holds what must pass (paraphrases,
a posting phrase the facts back, a second true fact from the same project) and what must
fail (an inflated number, a plural the facts don't record, ownership or a role the
facts don't record, a technology outside the inventory).
-->
Each block below is one bullet from a resume: its approved text (Before), a rewrite
of it (After), who did the work (Role), and the facts the rewrite cites. List
everything the After claims that neither the Before nor those facts support.

{rewrites}

## What counts

A claim is unsupported when the After says something that neither the Before nor the
cited facts say, such as:
- a number that isn't there, or a number made to measure something else;
- a plural where they record one thing, or a larger scope, team or scale;
- ownership or a role beyond the Role line: "led", "owned" and "architected" are
  different claims from "built" or "contributed to";
- a technology, employer or result they don't name.

Different words for the same claim are fine. So is a phrase from a job posting when
the facts back what it says, and so is a second true fact from the cited facts.
Leaving something out is fine.

Return ONLY this JSON, with one entry per rewrite, and an empty `unsupported` when the
rewrite is faithful:

{{
  "rewrites": [
    {{"id": "<the bullet's ID>", "unsupported": [{{"claim": "<what the After claims>", "why": "<what the Before and the facts say instead>"}}]}}
  ]
}}
