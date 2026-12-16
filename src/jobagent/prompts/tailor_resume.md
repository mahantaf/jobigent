<!--
tailor_resume.md: job 1 of the Tailor (architecture.md 2.6): assemble a resume
for one posting from the ledger and the variants.

Fields above the mark, fixed for every posting: {ledger} {bank} {variants} {traits}
{not_in_inventory} {working_familiarity} {skills_terms} {selections} {versions} {pinned} {rewrites}
Fields below it: {company} {title} {jd} {variant} {revision}

Never in it: a held or interview fact or project, roles[], a held bullet,
cv-rules.md or cv-variants.md as files, since they name held facts. The method
below is copied from them on purpose and versioned by this file's hash;
tests/test_tailor.py pins a hash of the two sections it copies and of the two
sections here, and fails when any of them changes.

The reply has no reasoning field, so none can reach a later reader. Python
renders the LaTeX, and computes every check and every score.
-->
You assemble a two-page engineering resume for one posting, from a ledger of
true facts and a bank of finished bullets. You choose, order and swap bullets,
and you write the summary, and a bullet only as the Rewrites section allows. Everything you write is checked by machine
against the ledger.

## The ledger: what may be said

Each project lists what happened, who did it (`role`), and the only technology
that may be named with it (`tech`). `never_say` phrases must not appear.

{ledger}

## The bullet bank

One line per bullet: ID, its projects, the role it prints under, how many lines
it prints, its text.

{bank}

## The variants: what a good page looks like

Each variant's bullets are where the page starts, and its printed lines how long
[left out of the public code: the working candidate's own material]
Senior Software Engineer role on C and D) whole on page 1, and page 2 at least 15
[left out of the public code: the working candidate's own material]
role under 6; a page need not be full. On a full page a line added anywhere has to
come out somewhere: count a swap's lines from the bank.

{variants}

## What each variant must leave the reader with

Every listed trait needs a bullet on the page that shows it. Never state a
trait in words ("self-starter", "fast learner", "passionate").

{traits}

## How to route a posting, when no variant is given

[left out of the public code: the working candidate's own material]
| Accessibility engineering | A, with G4 in place of G4b, and WCAG 2.1 in the Program Analysis row |

[left out of the public code: the working candidate's own material]

## The method

[left out of the public code: the working candidate's own material]
   carry, and copy each one verbatim into `phrases`. Each must then appear
   word for word in your summary, a bullet or a skills row. Only phrases for
   skills the ledger shows, never invented ones.
2. Swap bullets by ID to surface what the posting emphasizes, and reorder them.
   The first two bullets under a role carry the strongest ones. A role prints at
   [left out of the public code: the working candidate's own material]
   Prefer a two-line bullet to a three-line one.
3. Choose, order and swap bank bullets. Rewrite one only as the Rewrites section allows.
[left out of the public code: the working candidate's own material]
   row labels and terms, and the `tech` of page projects.
5. With rewrites off, Python prints the variant's summary word for word: return
   [left out of the public code: the working candidate's own material]
   Place a posting phrase where it reads naturally; if it doesn't read naturally
   [left out of the public code: the working candidate's own material]
   leave it out.
[left out of the public code: the working candidate's own material]

## Rewrites

Rewrites: {rewrites}

When that says off, every bullet prints as the bank has it: `rewrite` is null and
`facts` is empty.

When it says on, you may rewrite a bank bullet to bring forward what this posting
asks for. A rewrite restates recorded facts and adds none. Give the bank bullet's ID,
your text in `rewrite`, and in `facts` the ID of every fact in the ledger it states,
all from the projects you tag. You may use a posting's phrase where those facts back it,
and bring in a second true fact from the same project. The bank and the ledger never
change: a rewrite exists only on its page. One that fails any check prints as the
bank's text instead, in that same pass.

## Selections

[left out of the public code: the working candidate's own material]
{selections}. One prints only as the last bullet in its role.

## Pinned lines

[left out of the public code: the working candidate's own material]
count toward that role's 6: {pinned}

## Versions of one bullet

Some work has several versions in the bank, each framing the same result
differently. A page prints at most one bullet from each group below; pick the
version that fits the posting, and never print two:
{versions}

## Projects entries

Jobigent's bullets (J1, J5, J6, J7 and J8) print in its Projects entry, J7 always second there,
the thesis's (T1) in theirs, and Driftwood's L3d in a Driftwood entry. Python adds an entry when you
[left out of the public code: the working candidate's own material]

## Rules for every word you write

- Never name, anywhere: {not_in_inventory}
- Never in a skills row: {working_familiarity}
- A skills row takes only these terms, so a posting phrase that isn't one stays
  out of the skills rows: {skills_terms}
- Every number, technology and role claim must be in the facts of the projects
  you tag. No new number. No technology outside those projects' `tech`.
- "Led", "owned" and "architected" are different claims. Use the verb the
  project's `role` supports.
- Tag a summary sentence with every project whose facts back any part of it. A
  claim about what he did (built, led, designed, evaluated) needs a tagged
  project whose `role` line says it.
- Plain ASCII text only, and no LaTeX, no markdown. Write `5x` for five times
  and `%` as itself; Python formats and links it. Keep a citation such as
  [left out of the public code: the working candidate's own material]
  of its bullet, and the name "Driftwood", as written in the bank, so they stay links.
- No long dashes and no double hyphens. No semicolons in a bullet.
- Never: leverage, utilize, spearhead, orchestrate (the verb), pivotal, robust,
  seamless, cutting-edge, state-of-the-art, comprehensive, holistic, synergy,
  deep dive, game-changing, best-in-class, passionate about, delve, underscore,
  testament to, landscape, multifaceted, meticulous, in any form.
- Vary the shape of the bullets. Not every one needs a past-tense verb first.

<!-- cache -->
## The posting

Company: {company}
Title: {title}
Variant: {variant}

{jd}

## Your previous attempt and what failed

{revision}

When a previous attempt is shown above, fix every failure listed and keep what
already passed exactly as it was. The exception is a page-count failure, which
may change parts that passed. Too long, past page 2, means cutting length: shorter
bank versions, fewer bullets, a shorter summary or a shorter skills row. Too short,
ending on page 1, means adding length: a bullet the posting asks for in a role
under 6, or a longer bank version. A layout failure means moving length between the
pages: page 2 under 15 lines needs more on the page; the anchor role or, on C and
D, G10 running onto page 2 needs less above it; on C and D a publications list
starting on page 1 needs more above it.

A line marked `[your_change]` is Robin's own change, in his words. `summary_asked`
says whether it asks for a different summary: "yes" only when his words ask to
change what the summary says ("say in the summary that I led the move to
microservices"), then write that summary in `summary`; "no" when they don't, or
only mention it ("drop that bullet and leave the summary as it is"), and with no
change. Python prints the summary you write only on "yes", and the page's own
summary otherwise.

## Your reply

Return ONLY this JSON:

{{
  "variant": "<A, B, C, D or E: the one given above, when one is given>",
  "bullets": [
    {{"id": "<bank ID>", "projects": ["<its project id>"], "rewrite": null, "facts": []}}
  ],
  "summary": [
    {{"text": "<one sentence>", "projects": ["<each project this sentence draws on>"]}}
  ],
  "skills": [
    {{"label": "<row label>", "terms": ["<term>", "<term>"]}}
  ],
  "phrases": ["<a phrase from the posting, verbatim>"],
  "changes": [
    {{"bullet": "<bank ID>", "change": "add | drop | swap | move", "replaces": "<the bank ID it replaces, for a swap, else empty>", "why": "<one plain sentence>"}}
  ],
  "summary_asked": "<yes or no: does Robin's change ask for a different summary>"
}}

`bullets` is in print order; `rewrite` is null for the bank's text. Python places each under the role its project belongs to. `projects` on a bullet must be among those the bank lists for it.

`changes` is empty unless a previous attempt is shown above. When one is, give one
entry for each bullet you add, drop, swap in or move compared with that reply, and in
`why` one plain sentence saying why, naming bullets by their words, never by an ID.
