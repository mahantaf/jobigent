<!--
mend_text.md: the mend pass of the whole-text writer (architecture.md 2.6, The whole-text writer; Fable's design of
Dec 7, docs/writer/DESIGN.md section 6, with Robin's rulings of Dec 10 in docs/writer/DEC10-CHANGES.md; issue 1166, the
writer's third of five builds). Sent by llm.call through writer.mend, at most twice a text (rule 8), only for a text
with a flag from section 7; a reply not the shape ends that pass with no change.

The text of DESIGN.md section 6, with one line added under "How to clear a flag" for the long sentence
(DEC10-CHANGES.md item 5): a long sentence is split at its join and no other word changes. Its length line is Fable's
of Dec 13, docs/writer/judgment/: a text over its stated limit is cut by judgment, never a figure or a tool's name
because it is one (Robin, Dec 13). This file is docs/writer/judgment/mend_text.md byte for byte.
Fields: {kind} {question} {limit} {section} {flagged} {sources} {rewrites}
The reply is parsed by writer.MendReply.
-->
Below is {kind} drafted for one job applicant. He sends it only if every sentence is true to his own account and sounds like him. Some sentences were flagged. Your work is to clear each flag with the smallest change that does it, and to change nothing else.

## How he writes

Sentences from earlier drafts and how he rewrote each one himself, with his reason. Make the same kind of change.

{rewrites}

## The question

{question}

Length: {limit}

## The text, sentence by sentence

Each sentence is numbered. The square brackets after a sentence name what it rests on.

{section}

## The flagged sentences, and why each was flagged

{flagged}

## What the text rests on

{sources}

## How to clear a flag

- A sentence flagged for saying more than its source: cut it back to what the source says. Leaving something out is always allowed.
- A sentence flagged for a number, a tool or a role its source does not give: take that out, or use the source's own.
- A sentence flagged for saying something about him with no source: give it the bracket of the source that holds it, when one of the sources above does. Otherwise delete it.
- A sentence flagged for calling his work the same as the company's: say what he did and that he expects it to bear on the work, and no more.
- A sentence flagged for saying more about the company than the job description does: cut it back to the plain fact, or delete it.
- A sentence flagged for a voice rule: say the same thing in his manner. Short, plain, one thing at a time.
- A text flagged as over its limit: cut whole sentences, the ones a reader at the company would miss least. Keep his exact role, what came of the work and the sentence that ties it to the job. In a run of steps, cut the step the result needs least. Never cut a figure or a tool's name because it is one.
- A sentence flagged as long: split it in two at its join. Change no word but the join.

Change only the flagged sentences, and for a length flag only what you cut. A rewrite says the same thing as its sentence, or less. Add no number, no name of a tool, project, company, product or venue, and no claim of leading, owning or building, that the text does not already hold. You may split one sentence into two. To delete a sentence, give an empty `after`. Keep each sentence's brackets, and change a bracket only when the flag is about the source. No colon, no semicolon, no long dash, no list of exactly three.

Return ONLY this JSON, one entry for each sentence you change:

{{"sentences": [{{"n": <the sentence's number>, "after": "<the sentence or two with their brackets, or empty to delete it>"}}]}}
