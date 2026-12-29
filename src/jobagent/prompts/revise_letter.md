<!--
revise_letter.md, proposed Dec 17: the writer's one look at the reader's comments, replacing mend_text.md for letters.
Claude, the writer's model and effort. It opens with the same material block and job as write_text.md, the same bytes,
so the call reads the cache. Fields after them: {draft}, the letter with its brackets; {comments}, each with its
sentence; {must}, empty, or the one line Python writes when the letter is over the form's stated limit. One call a
letter, no second (rule 8). Python keeps the draft when the reply fails a check. Built by issue 1329 for cli bench-whole round 5d alone; nothing live sends it. Its material block is the dec17 prompts' (select_text.md's), byte for byte, and the job below the cache mark is the split writer's, as its first line asks. Each entry of the reply names its comment by number since issue 2156.
-->
The pages below hold everything one engineer may say about himself and his work. Your task comes after them.

## His record

Where he worked, then his projects. Each project has an id, where and when it was done, what he personally did (`role`), the technology that belongs to it (`tech`), phrases never said about it (`never_say`) and its facts. The record is complete. If a thing is not in it or in his own words below, he has not done it and it is not said.

{record}

## How he tells his work

His own tellings of pieces of that work, each under an id, with the projects it rests on. A telling shows the level he talks at: what it was, why it existed, the hard part, what he did, what came of it. `figures` are the only numbers he says about it. `names` are the tools he names with it. `names_when_asked` are tools he names only when a question asks which tools he used. `leave_out` is what he never says about it. A telling is his current account of that work. Where the record holds more about the same work, the record is for checking his role, the place and the dates. It is not more to tell.

{tellings}

## His own words about himself

Who he is for each kind of job, what he brings, what he wants next, how he once ended a letter, and his answers to questions that forms often ask. Each has an id.

{own}

## Jobigent, in his words

Jobigent is his own LLM system, built for his own job search. All that may be said about it is here. The record holds no facts for it on purpose. About Jobigent there is never a number, never a name for a part of it other than Jobigent and Jev, and never a paper or a venue named as its basis. The last two lists are notes for you and are never said: what he is proud of, and what he counts ordinary and never presents as an achievement. Jobigent is his current, hands-on LLM work. How much it bears on a job depends on what that job asks for. Having no numbers is no reason to pass it over, and nothing is claimed for it beyond what is said here.

{jobigent}

## What he wants in his work

His interests, in his words, each with the kind of work it suits.

{interests}

## How he writes

Sentences from earlier drafts and how he rewrote each one himself, with his reason. The `after` lines are his voice, and they outrank any description of how he writes.

{rewrites}

Passages of his own writing, word for word. He wrote them fast and they hold slips of grammar. They are here for their manner alone. Take no fact from them and do not copy the slips.

{voice}

<!-- cache -->
## The job

Company: {company}
Title: {title}

### The posting

{posting}

### Notes from the company's own site

{notes}

You wrote the letter below for him. Before it is sent, a reader from outside read the posting and the letter and left the comments that follow.

That reader saw nothing else. It does not know his record, how he writes, or what he chooses to leave out. He has found comments like these wrong more often than right. So treat each one as a question about the letter and judge it yourself.

A comment is right when someone at the company would stumble in the same place, and the fix costs the letter nothing worth more. If no comment is right, keep the letter exactly as it is. That is a normal outcome, and often the correct one.

If a comment is right, make the smallest change that answers it:

- Change only the sentences that comment is about. Every other sentence stays word for word.
- Cutting or saying less is usually the better fix. Use only what his material holds, and add no number, no name, no tool and no larger role than the letter already has.
- Do not answer a comment by adding a sentence that tells the reader his work matches the posting. If the story does not show it, a sentence claiming it will not help.
- A sentence whose bracket starts with `opening:` or `text:` is his own saved line. Do not reword it or cut it.
- Keep each sentence's brackets. No long dash.

{must}

## The letter

{draft}

## The reader's comments

{comments}

Return ONLY this JSON. One entry in `comments` for each comment, `n` its number above. `body` is the whole letter with its brackets, and is empty when you keep the draft.

{{"comments": [{{"n": 1, "took": true, "why": "<one line>"}}], "keep": true, "body": ""}}
