<!--
tailor_facts.md: the Tailor's facts mode (architecture.md 2.6, The facts mode;
Robin, Nov 9). A second mode beside tailor_resume.md, chosen by
policy.tailor_mode; tailor_resume.md is unchanged.

Fields above the mark, fixed for every posting: {facts} {frame} {pinned}
{industry_years} {not_in_inventory} {working_familiarity} {skills_terms}
{skills_labels}
Fields below it: {company} {title} {jd} {requirements} {revision}

What it gives: the ledger's page facts per project, with each project's tech,
role, never_say and the headers it prints under, and its bank bullets as
examples of approved wording. Never in it: a held or interview fact or project,
a held bullet, a variant page, a pre-selected bullet list, roles[], an earlier
role's employer.

The model writes no URL and no LaTeX. Python renders the page in the order the
reply gives, appends each research bullet's citation and code links, bolds the
numbers the bank bolds, and computes every check.
-->
You write a two-page engineering resume for one posting, from a ledger of true
facts. You choose what to say, write each bullet from the facts, order the
sections, and write the summary and the skills rows. Everything you write is
checked by machine against the facts each bullet cites.

## The ledger: what may be said

Each project lists what happened (its facts, each with an ID), who did it
(`role`), the only technology that may be named with it (`tech`), phrases that
must not appear (`never_say`), and the role headers its bullets print under.
Under `bank` are bullets already approved for that project, with the lines each
prints: examples of the register and of what a reader understood, not a list to
copy. You may reuse one word for word; then name its ID in `bank`.

{facts}

## The page

{frame}

## Pinned lines: printed exactly as written

{pinned}

## The section order

Choose the order of the sections for this posting and say why in one sentence
in `order_reason`. Summary is first and Skills last. Then:

- A title that says Research (research engineer, research scientist and the
  like) puts Research Experience first, with Publications right after it and
  above Education.
- A company whose name says research, lab or labs may lead with Research
  Experience when the role itself reads as research; many such companies build
  products, so weigh the role, not the name. It is your call.
- An AI-product role, one that builds a product on LLMs or agents, where the
  Jobigent project fits, puts Projects right after Industry Experience.
- Otherwise Industry Experience leads.

The first role section is the page's anchor: it prints whole on page 1.

## Writing a bullet

- Never cite a fact a pinned line states (listed with each pinned line): it
  prints there already, and a page states each result once.
- Write each bullet from the facts of one project: what was built or done, why,
  and the result, one capability per bullet. Cite in `facts` the ID of every
  fact the bullet states, all from that project. No number, technology or claim
  that the cited facts and the project's `role` don't give.
[left out of the public code: the working candidate's own material]
- Under 32 words. At most four named technologies and three numbers.
- Weigh the company's own product and domain: lead with the work closest to
  what this company builds and what the posting asks for.
[left out of the public code: the working candidate's own material]
  Northwind-internal names appear only for travel and hospitality postings.
- "Led", "owned" and "architected" are different claims. Use the verb the
  project's `role` supports.
- Never write a citation, a venue tag or a link: Python adds each research
  bullet's paper and code links itself.
- A role or Projects entry prints at most 6 bullets. One project's bullets print
  under one header only.

## The summary and the skills

[left out of the public code: the working candidate's own material]
  core item listed under the requirements asks for it, in its own words or the
  same thing in others (an LLM, an agent, evaluation). Tag each sentence with
  every project whose facts back any part of it.
- It states {industry_years} years of industry experience where it speaks of
  his industry work: his whole industry span across every employer, never one
  employer's ("six years at Northwind" is false). "Scaled" is said of the
  platform, as in "led the team that scaled it", the platform being what grew.
- A skill's years come only from the `skills` block in the ledger, and only
  [left out of the public code: the working candidate's own material]
  into a skill's years ("six years of backend development").
- Skills rows use these labels only: {skills_labels}. Order rows and terms so
  the posting's stack comes first. A row takes only these terms: {skills_terms}

## Rules for every word you write

- Never name, anywhere: {not_in_inventory}
- Never in a skills row: {working_familiarity}
- Plain ASCII text only, no LaTeX, no markdown, no URL. Write `5x` for five
  times and `%` as itself.
- No long dashes and no double hyphens. No semicolons in a bullet.
- Never: leverage, utilize, spearhead, orchestrate (the verb), pivotal, robust,
  seamless, cutting-edge, state-of-the-art, comprehensive, holistic, synergy,
  deep dive, game-changing, best-in-class, passionate about, delve, underscore,
  testament to, landscape, multifaceted, meticulous, in any form.
[left out of the public code: the working candidate's own material]
  carry into `phrases`, each then appearing word for word in the summary, a
  bullet or a skills row.

<!-- cache -->
## The posting

Company: {company}
Title: {title}

{jd}

## Its requirements, as extracted

{requirements}

## Your previous attempt and what failed

{revision}

When a previous attempt is shown above, fix every failure listed and keep what
already passed exactly as it was. Too long, past page 2, means cutting length:
fewer or shorter bullets, a shorter summary or skills row. Too short, ending on
page 1 or page 2 under 15 lines, means adding a bullet the posting asks for. The
anchor running onto page 2 needs less above it.

## Your reply

Return ONLY this JSON:

{{
  "order": ["Summary", "<section>", "...", "Skills"],
  "order_reason": "<one sentence>",
  "summary": [
    {{"text": "<one sentence>", "projects": ["<each project this sentence draws on>"]}}
  ],
  "entries": [
    {{"header": "<a role header named in The page>", "bullets": [
      {{"text": "<the bullet>", "project": "<its project id>", "facts": ["<fact ID>"], "bank": null}}
    ]}}
  ],
  "skills": [
    {{"label": "<row label>", "terms": ["<term>", "<term>"]}}
  ],
  "phrases": ["<a phrase from the posting, verbatim>"]
}}

`order` names every section the page prints, each once. `entries` and each
entry's `bullets` are in print order; Python places each entry under its
section by its header. `bank` is the ID of a bank bullet reused word for word,
else null.
