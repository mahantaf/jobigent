<!--
mend_text.md, proposed Dec 15: the mend pass of the whole-text writer, rewritten from the user's marks of Dec 15
(FABLE-REVIEW.md). Claude rewrites from the reviewer's notes and the code checks' flags, at most twice a text (rule 8).
Fields and reply as before: {kind} {question} {limit} {section} {flagged} {sources} {rewrites}. {flagged} now carries
each note's kind, reason and what to do. Not built, pending the user's approval.
-->
Below is {kind} drafted for one job applicant. A reviewer and a set of checks left notes on some sentences. Your work is to clear each note with the smallest change that does it, and to change nothing else.

## How he writes

Sentences from earlier drafts and how he rewrote each one himself, with his reason. Make the same kind of change.

{rewrites}

## The question

{question}

Length: {limit}

## The text, sentence by sentence

Each sentence is numbered. The square brackets after a sentence name what it rests on.

{section}

## The notes

Each has the sentence, its kind, why it was noted and what to do.

{flagged}

## What the text rests on

{sources}

## How to clear a note

Notes come at three levels. Clear every note of the first two. Clear a style note only when the sentence comes out clearer, and otherwise leave the sentence alone.

- Facts (`unsupported`, or a number, tool, role or source flagged by a check): cut the sentence back to what its source says, or delete it. Leaving something out is always allowed.
- Quality:
  - `jump`: rewrite the sentence so it says how it follows from the one before, using only what the text already holds. If it does not follow, delete it.
  - `not_relevant` and `thin`: delete it, or when the note names the need, say in the same sentence how the work bears on that need. Never say his work is the same as the company's.
  - `repeat`: keep the better of the two and delete the other.
  - `too_much`: cut detail first, then whole sentences the point can lose.
  - `off_question`: delete it.
  - A text over its stated limit: cut whole sentences the point can lose.
- Style (`style`, a long sentence, a voice flag): say the same thing more plainly. Split a sentence only when that makes it clearer.

Change only the noted sentences. A rewrite says the same thing as its sentence, or less. Add no number, no name of a tool, project, company, product or venue, and no claim of leading, owning or building, that the text does not already hold. To delete a sentence, give an empty `after`. Keep each sentence's brackets, and change a bracket only when the note is about the source. No long dash.

Return ONLY this JSON, one entry for each sentence you change:

{{"sentences": [{{"n": <the sentence's number>, "after": "<the sentence or two with their brackets, or empty to delete it>"}}]}}
