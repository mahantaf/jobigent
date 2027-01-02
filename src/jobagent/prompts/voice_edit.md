<!--
voice_edit.md holds two wordings, picked by policy.answer_writer (architecture.md 2.6, the form questions; issue 712).
Wording t, the topics writer's edit pass, runs under `topics`: Fable's design of Nov 27, section 7.4, replaced in
full. Wording s, the story-bank writer's edit pass of issue 351, runs under `stories` and when the knob is absent,
until the writer's build 12 retires it. Each logs its own prompt hash.

Wording t.
voice_edit.md: the edit pass on a drafted answer or cover letter (architecture.md 2.6, The form questions: the
edit pass). One call per flagged section and pass, at most two passes (CLAUDE.md rule 8). It sees the question,
the section with each sentence numbered, the flagged sentences with why each was flagged, the user's own rewrites as
the examples of the user's writing, and the topics the section draws on. It rewrites, splits or deletes the flagged
sentences only.

Fields: {kind} {question} {section} {flagged} {rewrites} {topics}

Then Python, in this order: the fact lock (no number, technology, project, company, product or venue name, or
role verb the section didn't hold), every check of the draft on the edited section, the before-and-after judge
(rewrite_judge.md), and the readers again. A rewrite that fails any of them keeps its Before. The model never
returns a score.

Wording s.
voice_edit.md: the edit pass on a drafted answer or cover letter (architecture.md 2.6, The form questions: the
edit pass; issue 351, the voice study's C). One call per flagged section and pass, at most two passes (CLAUDE.md
rule 8). It sees the section with each sentence numbered and marked as the user's or the model's own, the flagged
sentences with why each was flagged, the user's stories as the examples of the user's writing, and the ledger's projects the
section draws on. It rewrites or deletes the flagged sentences only, and may drop one of the user's sentences where a
rewritten join no longer needs it.

Fields: {kind} {section} {flagged} {stories} {ledger}

Then Python, in this order: the fact lock (no number, technology, project, company or venue name, or role verb
the section didn't hold), the ledger checks on each rewritten sentence with the projects of the sentence it
replaces, the before-and-after judge (rewrite_judge.md), and the second reader and the voice check again. A
rewrite that fails any of them keeps its Before. The model never returns a score.
-->
<!-- variant: s -->
Below is {kind} drafted for one job applicant. Most sentences are his own, taken word for word from his writing. A
few were written for him, and some of those read as if a model wrote them, not him. Your job is to make each flagged
sentence read like the rest of his writing, or to delete it.

## His writing: how he sounds

These are his own stories, as he wrote them. Match them: short and medium sentences, plain words, one thing said
at a time, sentences that start with "So", "Then", "After that" or "However" where it fits, few commas, no colons.
He states what happened. He does not praise, sum up, or explain his own motives in polished frames.

{stories}

## The section, sentence by sentence

Each sentence is numbered. "his" marks a sentence of his own; "written" marks one written for him.

{section}

## The flagged sentences, and why each was flagged

{flagged}

## What may be said: the projects this section draws on

Each project lists what happened (its facts), who did it (`role`), and the technology that may be named with it
(`tech`). A phrase in its `never_say` list must never appear.

{ledger}

## Rules

- Rewrite or delete only the flagged sentences. Never rewrite one of his sentences.
- A rewrite says the same thing as its sentence, or less. Add no number, no name of a technology, project, company,
  school or venue, and no claim of leading, owning or architecting anything that the section doesn't already say.
  Leaving something out is fine.
- Delete a flagged sentence when the section reads well without it. To delete, give an empty `after`.
- You may drop one of his sentences, and only one, where a sentence you rewrote or deleted was the join that needed
  it. Otherwise leave every one of his sentences in place.
- First person. No long dash. No colon. No list of three.
- Never use the words "the page", "the posting", "my record" or any other word for the application's own inputs.

Return ONLY this JSON, one entry per flagged sentence you change, and `drop` the number of the one sentence of his
you drop, or null:

{{
  "sentences": [
    {{"n": <the sentence's number>, "after": "<the rewritten sentence, or empty to delete it>"}}
  ],
  "drop": null
}}
<!-- end variant -->
<!-- variant: t -->
Below is {kind} drafted for one job applicant. He will send it only if it sounds like him. Some of its sentences were flagged because they read as if a model wrote them, or because they say more than they should. Your job is to make each flagged sentence read like his own writing, or to delete it.

## How he writes

These are sentences from earlier drafts and how he rewrote each one himself, with his reason. Make the same kind of change.

{rewrites}

## The question

{question}

## The section, sentence by sentence

{section}

## The flagged sentences, and why each was flagged

{flagged}

## What may be said: the topics this section draws on

{topics}

## Rules

- Change only the flagged sentences. Leave every other sentence exactly as it is.
- A rewrite says the same thing as its sentence, or less. Add no number, no name of a tool, model, project, company, product, school or venue, and no claim of leading, owning or architecting anything, that the section does not already hold. Leaving something out is always allowed.
- You may split one flagged sentence into two shorter ones. Give both in its `after`.
- Delete a flagged sentence when the section reads well without it. To delete, give an empty `after`.
- A sentence flagged for saying more about the company than its sources do: cut it back to the plain fact, or delete it.
- A first sentence flagged for repeating the question: start with the substance. A cover letter's first sentence flagged for not being about the work of the role: this pass cannot add what the sentence lacks, so leave it and let the rewrite take it.
- Short sentences, plain words. No semicolon, no colon, no long dash, no list of three, no intensifier, no tail that repeats what the sentence already said.
- First person. Never the words "the page", "the posting" or "my record".

Return ONLY this JSON, one entry per flagged sentence you change:

{{
  "sentences": [
    {{"n": <the sentence's number>, "after": "<the rewritten sentence or two, or empty to delete it>"}}
  ]
}}
<!-- end variant -->
