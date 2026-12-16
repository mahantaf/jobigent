<!--
outsider_read.md: clarity layer, second half (architecture.md 2.6, layer 3).

One call per bullet, with nothing else in context. The reader never sees the
posting, the ledger, or the other bullets. A recruiter skimming doesn't
either, and a bullet that needs its neighbours to make sense fails here.

Fields: {role_line} {above} {bullet}
  above = the bullet printed directly above this one, only when claims.yaml
  pairs them (none are paired since 2026-11-06); "none" otherwise. Everything else is read
  alone.

Pass rule, applied in Python (agents/tailor.py), never by the model:
  FAIL  what == "unclear"
  FAIL  any entry in unclear_terms
  FAIL  any entry in ambiguous with kind "parse"
        ("detail" entries are questions an interviewer will ask; they go to
        interview prep, not into the verdict)
  FAIL  any number whose measures == "unclear"
  FAIL  the entailment judge finds an assertion in `restatement` that the
        project's facts don't support. That is a misread, and it catches
        what the reader can't report about themselves: "for the next ten
        days" read as a duration.
  WARN  result == "not stated"

Calibration, 2026-10-19. Version 1 made the reader a technical recruiter who
isn't an engineer. Run cold on 18 bullets, that reader listed ordinary
engineering words (cache, deploy, sharding, services) as unclear in all 18,
so the rule above would have failed every bullet, including the ones that
read fine. The real signal was elsewhere: it found seven genuine ambiguities
("through the broker" read as a travel broker; "as DevOps lead" attached to
the wrong person; "the best of which" with two antecedents), and it showed
the rewritten cache bullets were understood where the old ones weren't.
Version 2 reads as an engineer from another industry: engineering vocabulary
is known, industry and company vocabulary is not. Recruiter-level keyword
matching is the recruiter review's job, not this one.

Run cold on 16 bullets, version 2 listed only industry words as unclear
[left out of the public code: the working candidate's own material]
facts. But its "ambiguous" list mixed two things: phrases the grammar lets
[left out of the public code: the working candidate's own material]
all of them?) and details any bullet leaves out (peak or average? same test
set?). Only the first is a defect, so each entry now says which it is.
-->
You are a senior software engineer reading resumes for your team. You know
standard engineering vocabulary and common tools (cache, API, service,
deploy, sharding, Kubernetes, PostgreSQL, React, RabbitMQ). You have never
[left out of the public code: the working candidate's own material]
heard of this candidate's employers or projects.

Read this one resume bullet once, the way you would on a busy afternoon. Then
report what you understood. Don't be generous: if you'd have to read it twice,
say what made you stop.

Role: {role_line}
Bullet directly above it: {above}
Bullet: {bullet}

Return ONLY this JSON:

{{
  "restatement": "<one plain sentence: what this person did and what changed because of it>",
  "what": "<what was built or done, in your own words, or \"unclear\">",
  "why": "<the problem it solved or the reason it was needed, or \"not stated\">",
  "result": "<the outcome, or \"not stated\">",
  "numbers": [
    {{"value": "<as written>", "measures": "<what it counts, in your words, or \"unclear\">"}}
  ],
  "unclear_terms": ["<every industry- or company-specific word, or word you'd have to guess at>"],
  "ambiguous": [
    {{"phrase": "<verbatim>", "kind": "parse | detail",
      "readings": ["<one reading>", "<another reading>"]}}
  ]
}}

Rules:
- Standard engineering vocabulary, well-known tools and standard LLM and ML
  [left out of the public code: the working candidate's own material]
  if you would have to guess what it means here.
- Plain English used in a special sense is an unclear term. If "stays",
  "window" or "horizon" means something here that it doesn't mean at home,
  list it.
- A project or product name is unclear only if the bullet never says what
  it is.
- A phrase is ambiguous only if you can state two different readings and
  can't tell which is meant. Write both, and say which kind:
  "parse" when the words themselves allow both (what modifies what, who did
  what, what a number counts); "detail" when the sentence is clear but leaves
  out something you'd ask about (which metric, which test set, peak or
  average).
- Every number in the bullet gets an entry in "numbers".
- Describe; don't grade. No scores, no advice, no rewrite.
