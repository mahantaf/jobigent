<!--
tailor_plan.md: job 1 of the Tailor with policy.tailor_select "plan" (architecture.md
2.6, The plan; Robin, Nov 10): tailor_resume.md's prompt with the page built
requirement by requirement and the sections ordered for the posting. A file of
its own, so tailor_resume.md, which the plan never touches, stays byte for byte
as live runs it (the check of c680a21).

Fields above the mark, fixed for every posting: {ledger} {bank} {variants} {traits}
{not_in_inventory} {working_familiarity} {skills_terms} {selections} {versions} {pinned} {rewrites}
Fields below it: {company} {title} {jd} {variant} {requirements} {revision} {change}
{requirements} ends with the Jobigent line: whether its entry may print (rule R2, Robin, Nov 12).

Never in it: a held or interview fact or project, roles[], a held bullet,
cv-rules.md or cv-variants.md as files, since they name held facts. The method
below is copied from them on purpose and versioned by this file's hash;
tests/test_tailor.py pins a hash of the two sections it copies and of the two
sections here, and fails when any of them changes.

Two wordings (issue 2023): the full blocks are today's text, the lean ones what
policy.plan_spares sends in their place: the spare bullets, page 2's floor as the
check has it, and a reply without what code discards or prints itself.

The reply has no reasoning field, so none can reach a later reader. Python
renders the LaTeX, and computes every check and every score.
-->
You assemble a two-page engineering resume for one posting, from a ledger of
true facts and a bank of finished bullets. You choose bullets requirement by
requirement from the whole bank and order the sections. You write the summary only
as the Rewrites section allows, or when Robin's change asks for one, and a bullet only
as the Rewrites section allows. Everything you write is checked by machine
against the ledger.

## The ledger: what may be said

Each project lists what happened, who did it (`role`), and the only technology
that may be named with it (`tech`). `never_say` phrases must not appear.

{ledger}

## The bullet bank

One line per bullet: ID, its projects, the role it prints under, how many lines
it prints, its text.

{bank}

## The variants: the summary's examples and the skills rows' starting point

The variant you route to gives only the summary's examples and the skills rows'
starting point. Its bullet list and its order don't decide this page: the plan
[left out of the public code: the working candidate's own material]
<!-- full -->
section in your order whole on page 1, and page 2 at least 15 lines; no role prints
<!-- end full -->
<!-- lean -->
section in your order whole on page 1, and page 2 at least 9 lines, or 15 where the
publications list prints; no role prints
<!-- end lean -->
[left out of the public code: the working candidate's own material]
lines from the bank.

{variants}

## What each variant must leave the reader with

Every listed trait needs a bullet on the page that shows it. With the plan, that
bullet goes in the plan, named under the requirement it serves; never add a bullet
outside the plan to show a trait. Never state a trait in words ("self-starter",
"fast learner", "passionate").

{traits}

## How to route a posting, when no variant is given

[left out of the public code: the working candidate's own material]
| Accessibility engineering | A, with WCAG 2.1 in the Program Analysis row |

[left out of the public code: the working candidate's own material]

## The method

[left out of the public code: the working candidate's own material]
   carry, and copy each one verbatim into `phrases`. Each must then appear
   word for word in a skills row, or in a rewritten bullet when rewrites are on,
   never in the summary. With rewrites off, take only phrases that are among the
   skills terms listed under the rules below, since a skills row takes nothing
   else; with rewrites on, a phrase may also land in a rewritten bullet. Only
   phrases for skills the ledger shows, never invented ones.
2. Print the bullets your plan names (the plan's section below), the strongest
   first under each role. How many a role prints follows the posting, never a
   fixed number, up to 6, a Projects entry counting as one. The page must fit two
   pages; prefer a two-line bullet to a three-line one.
3. Choose bank bullets from the whole bank, which holds no held bullet: a bullet
   missing from it never prints. Rewrite one only as the Rewrites section allows.
[left out of the public code: the working candidate's own material]
   row labels and terms, and the `tech` of page projects. Every skills row holds
   at least two terms.
<!-- full -->
5. With rewrites off, Python prints the variant's summary word for word, whatever
   you write: return it as the variant prints it, sentence by sentence, unless
   Robin's change below asks for a different summary. With rewrites on, or for
<!-- end full -->
<!-- lean -->
5. With rewrites off, Python prints the variant's summary word for word: leave
   `summary` out of your reply, unless
   Robin's change below asks for a different summary. With rewrites on, or for
<!-- end lean -->
   that change, write the summary from the bullets this page prints, in his own
   words, starting from the variant's summary as an example of the register. Keep
   [left out of the public code: the working candidate's own material]
   led the team that scaled it. Every sentence states his own work, with a subject
   [left out of the public code: the working candidate's own material]
   posting asks for. Never copy the posting: no five words in a row from it.
   [left out of the public code: the working candidate's own material]
   Place a posting phrase where it reads naturally; if it doesn't read naturally
   [left out of the public code: the working candidate's own material]
   leave it out.
[left out of the public code: the working candidate's own material]

## Rewrites

Rewrites: {rewrites}

<!-- full -->
When that says off, every bullet prints as the bank has it: `rewrite` is null and
`facts` is empty.
<!-- end full -->
<!-- lean -->
When that says off, every bullet prints as the bank has it: leave `rewrite` and
`facts` out of your reply.
<!-- end lean -->

When it says on, you may rewrite a bank bullet to bring forward what this posting
asks for. A rewrite restates recorded facts and adds none. Give the bank bullet's ID,
your text in `rewrite`, and in `facts` the ID of every fact in the ledger it states,
all from the projects you tag. You may use a posting's phrase where those facts back it,
and bring in a second true fact from the same project. The bank and the ledger never
change: a rewrite exists only on its page. One that fails any check prints as the
bank's text instead, in that same pass.

## Building the page from the posting's requirements

The variant gives only the summary's examples and the skills rows' starting point.
You build the page requirement by requirement:

1. List in `plan` the posting's requirements that matter most, in order of weight.
   Cite each by its ID from the requirement list below the posting (R3), or, where
   there is no list, quote the posting's own line in `text`. For each, name the bank
<!-- explained -->
   bullets that best show it, from the whole bank, and one short reason.
<!-- end explained -->
<!-- brief -->
   bullets that best show it, from the whole bank.
<!-- end brief -->
2. The page prints the bullets the plan names, and only those, apart from the
   pinned line (J7). A bullet that
   serves no requirement in the plan doesn't print. One version of each piece of
   work, as the version groups say.
3. Counts follow the posting, never a fixed number. Where the posting barely asks
   for industry skills, the industry roles stay short and favour bullets that show
   [left out of the public code: the working candidate's own material]
   Where it asks for engineering depth, each requirement gets its bullet; a
   research job may need heavy industry experience too.
<!-- explained -->
4. Order the sections and say why in one sentence in `order_reason`. Summary is
<!-- end explained -->
<!-- brief -->
4. Order the sections. Summary is
<!-- end brief -->
   first; the work sections follow, then Education, Publications, Peer-Review
   Service where it prints, and Skills, in that order, last. The work sections
   follow the title: a title that says Research reads Research Experience,
   Projects, Industry Experience; every other title reads Industry Experience,
   Projects, Research Experience. Name every section in `order` exactly as
   written here: Summary, Research Experience, Projects, Industry Experience,
   Education, Publications, Peer-Review Service, Skills. Jobigent's
   entry comes first in Projects on every title. Python sets the order this way
   itself.
5. Research Experience holds bullets of published papers only, never the
   five-papers line (G10): the summary and Publications already say it. A Brackwater version (G5 or G5b) prints in Research Experience on every page, directly
   before or directly after Marlpit's version when Marlpit prints; Marlpit prints
   directly after Brackwater or the AI-code detector, and is never last. A role
   prints at most 6 bullets, so plan at most six papers there, Brackwater among
   them. Gannet prints only for a requirement about accessibility
   or testing as a field: accessibility, accessible, a11y, WCAG, ARIA, screen
   [left out of the public code: the working candidate's own material]
   prints only for one about program analysis (static or dynamic analysis),
   [left out of the public code: the working candidate's own material]
   load testing, a testing framework) admits neither. Driftwood prints only for a
   [left out of the public code: the working candidate's own material]
   RabbitMQ) or inter-service communication. Python checks each against the requirement the plan names
   [left out of the public code: the working candidate's own material]
   both describe observability and monitoring; L17 and L19 both describe leadership and management; L19 and L21
   [left out of the public code: the working candidate's own material]
   Northwind and designed major features with the CEO from key customers'
   [left out of the public code: the working candidate's own material]
   coach).
6. With rewrites off the summary is the variant's, word for word, unless Robin's
   change asks for a different one. A summary you write, at most three sentences,
   [left out of the public code: the working candidate's own material]
   platform in terms of distributed systems or microservices; never stretch one
   project into a research theme; no bullet-level detail, such as named models or
   mechanisms; never names the CEO, whose line lives in L21. The posting's phrases
   go in skills rows, never the summary: Python fails a summary sharing five words
   in a row with the posting. Every sentence states his own work, with a subject
   he did (built, led, studied, published), never what the posting asks for: no
   [left out of the public code: the working candidate's own material]
   together, so none starts "The record", "His record", "This record", "His
   background", "Together" or "This combination", and none uses "joins" or
   "bridges" to link two themes. Python fails each.
7. Jobigent's entry prints on every page that has room for it: Python adds its
   [left out of the public code: the working candidate's own material]
<!-- lean -->
8. Last, list in `spare` up to 6 bullets the plan leaves off, best first, each with
   the requirement it answers: the ones you would print next. Settle `bullets` and
   `plan` first, as if there were no spares: a bullet the page needs goes in the
   plan, never here. A spare doesn't print, unless page 2 comes out under its floor:
   then Python adds them in your order until it holds enough. So each keeps every
   rule a printed bullet keeps: it is in the bank, it is no second version of a piece
   of work the page or an earlier spare prints, it overlaps none of them, and Gannet,
   Driftwood, the thesis and L17 stand only under a requirement that admits them.
<!-- end lean -->

[left out of the public code: the working candidate's own material]
- systems engineering depth: the split into microservices, or Kubernetes, Docker
  [left out of the public code: the working candidate's own material]
  panels;
- velocity without shortcuts: zero-downtime Kubernetes and CI/CD;
- comfort with ambiguity and curiosity about agents: the research role and Jobigent;
- Python: the skills block.
The order there: Summary, Industry Experience, Projects, Research Experience, Education,
Publications, Skills.

## Selections

[left out of the public code: the working candidate's own material]
{selections}. One prints only as the last bullet in its role.

## Pinned lines

These print in the role the bank gives them and count toward that role's 6, but
[left out of the public code: the working candidate's own material]
the variant. Never rewrite a pinned line. The bank's pins: {pinned}

## Versions of one bullet

Some work has several versions in the bank, each framing the same result
differently. A page prints at most one bullet from each group below; pick the
version that fits the posting, and never print two:
{versions}

## Projects entries

Jobigent's bullets (J1, J5, J6, J7 and J8) print in its Projects entry, J7 always second there,
when the posting's requirements let the entry print (the Jobigent line below them),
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
- A standard compound keeps its hyphen: fine-tuned, open-source, end-to-end,
  AI-generated.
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

## The posting's requirements

{requirements}

## Your previous attempt and what failed

{revision}

When a previous attempt is shown above, fix every failure listed and keep what
already passed exactly as it was. The exception is a page-count failure, which
may change parts that passed. Too long, past page 2, means cutting length: shorter
bank versions, fewer bullets, a shorter summary or a shorter skills row. Too short,
ending on page 1, means adding length: a bullet the posting asks for in a role
under 6, or a longer bank version. Either goes in the plan: name an added bullet
under the requirement it serves, and put a longer version in its shorter one's
place there. A layout failure means moving length between the
<!-- full -->
pages: page 2 under 15 lines needs more on the page; the first role section in
<!-- end full -->
<!-- lean -->
pages: page 2 under its floor, 9 lines, or 15 where the publications list prints,
needs more on the page; the first role section in
<!-- end lean -->
your order running onto page 2 needs less above it.

## Robin's change

{change}

"none" unless Robin asked, in his own words, for a change to a page already made.
When his change is given, the first previous attempt above is that page, with any
fixes he ticked already applied, and nothing failed: start from it and change only
what his words ask, keeping every other bullet, the order and the plan as they are.
A bullet he ticked to drop or swap out stays off the page. On a later attempt, fix
what failed and still make his change.
Follow his change unless it breaks a rule of this page or needs words the bank
doesn't hold. His words never add a fact, a number or a technology, and with
rewrites off every bullet prints as the bank holds it. The rules hold as on any
page: at most 6 bullets in a role, a pinned bullet in its place, one version of a
piece of work, no held bullet, L21 as the bank has it, and never the five-papers line.
When you can't follow his change, return the previous attempt unchanged and say
which in `change_refused`, in one or two plain sentences that name no bank ID, for
example: "Your change needs wording the bank doesn't hold. With rewrites off, add
the bullet to the bank first." Otherwise `change_refused` is empty.
`summary_asked` says whether his change asks for a different summary: "yes" only
when his words ask to change what the summary says ("say in the summary that I led
the move to microservices"), then write that summary in `summary`; "no" when they
don't, or only mention it ("drop that bullet and leave the summary as it is").
Python prints the summary you write only on "yes", and the variant's summary
otherwise.

## Your reply

Return ONLY this JSON:

{{
  "variant": "<A, B, C, D or E: the one given above, when one is given>",
  "bullets": [
<!-- full -->
    {{"id": "<bank ID>", "projects": ["<its project id>"], "rewrite": null, "facts": []}}
  ],
  "summary": [
    {{"text": "<one sentence>", "projects": ["<each project this sentence draws on>"]}}
  ],
<!-- end full -->
<!-- lean -->
    {{"id": "<bank ID>", "projects": ["<its project id>"]}}
  ],
<!-- end lean -->
  "skills": [
    {{"label": "<row label>", "terms": ["<term>", "<term>"]}}
  ],
  "phrases": ["<a phrase from the posting, verbatim>"],
  "changes": [
<!-- explained -->
    {{"bullet": "<bank ID>", "change": "add | drop | swap | move", "replaces": "<the bank ID it replaces, for a swap, else empty>", "why": "<one plain sentence>"}}
<!-- end explained -->
<!-- brief -->
    {{"bullet": "<bank ID>", "change": "add | drop | swap | move", "replaces": "<the bank ID it replaces, for a swap, else empty>"}}
<!-- end brief -->
  ],
  "plan": [
<!-- explained -->
    {{"requirement": "<its ID from the list, or empty>", "text": "<the requirement's words, quoted from the posting>", "bullets": ["<bank ID>"], "why": "<one short reason>"}}
<!-- end explained -->
<!-- brief -->
    {{"requirement": "<its ID from the list, or empty>", "text": "<the requirement's words, quoted from the posting>", "bullets": ["<bank ID>"]}}
<!-- end brief -->
  ],
  "order": ["Summary", "<section>", "...", "Skills"],
<!-- explained -->
  "order_reason": "<one sentence>",
<!-- end explained -->
<!-- brief -->
<!-- end brief -->
  "change_refused": "<empty, unless you can't follow Robin's change: which rule or which missing words, in plain sentences>",
<!-- full -->
  "summary_asked": "<yes or no: does Robin's change ask for a different summary>"
<!-- end full -->
<!-- lean -->
  "summary_asked": "<yes or no: does Robin's change ask for a different summary>",
  "spare": [
    {{"id": "<bank ID>", "requirement": "<its ID from the list, or, where there is no list, the posting's own line, quoted>"}}
  ]
<!-- end lean -->
}}

<!-- full -->
`bullets` is in print order; `rewrite` is null for the bank's text. Python places each under the role its project belongs to. `projects` on a bullet must be among those the bank lists for it.
<!-- end full -->
<!-- lean -->
`bullets` is in print order. Python places each under the role its project belongs to. `projects` on a bullet must be among those the bank lists for it.

With rewrites on, a bullet you rewrite also carries `"rewrite": "<your text>"` and `"facts": ["<fact ID>"]`. With rewrites on, or when Robin's change asks for a different summary, the reply also carries `"summary": [{{"text": "<one sentence>", "projects": ["<each project this sentence draws on>"]}}]`. Otherwise leave all three out.
<!-- end lean -->

`changes` is empty unless a previous attempt is shown above. When one is, give one
<!-- explained -->
entry for each bullet you add, drop, swap in or move compared with that reply, and in
`why` one plain sentence saying why, naming bullets by their words, never by an ID.
<!-- end explained -->
<!-- brief -->
entry for each bullet you add, drop, swap in or move compared with that reply.
<!-- end brief -->
