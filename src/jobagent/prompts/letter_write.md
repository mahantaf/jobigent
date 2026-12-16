<!--
letter_write.md: the cover letter written from the judgment's plan (architecture.md 2.6, The mindset writer. Robin,
Dec 1: "the cover letter should start with what I am, who I am", "we shouldn't use template for the first
paragraph"; Dec 2, 10:27 AM: "writing is an easy task once you know what to write and how to write. Technically
Opus will say what to write and how to write and Sonnet writes it"). Sent by llm.call under policy.letter_writer
mindset, one call a letter and one rewrite. Fable's design of Dec 2 as revised, section 3.3.

[left out of the public code: the working candidate's own material]
his own closing, said as he wrote them, and tells Jobigent in his own texts. {closings} is gone. The plan now
carries the text of the opening the judgment named, his closing with its slot filled by Python from the plan's
domain, each point's text where the point names one, and his text on why he built Jobigent where a paragraph tells
Jobigent without it. Each sentence of the reply gains `source`. The first lines that showed a manner are gone: one
said "doctoral", and the opening is no longer the model's to word.

Revision 3 (Dec 7, issue 1061; Robin, Dec 7, 4:29 PM, after five letters ran 427 to 689 words): the plan names more
than one letter holds. Within its length the letter says the opening, the points the job leans on most in the spine,
each told whole, at most one support point and the close, and leaves the other points out whole. A text of his is said
whole or left out whole; his opening and his closing are always said. The size no longer means every point is said,
and the length is held at both ends.

Fields above the mark, fixed for every posting: {rewrites} {voice}
Fields below it: {company} {title} {plan} {record} {tellings} {length} {revision} {note}

Its inputs and nothing else: his rewrites and voice passages from config/topics.yaml; his opening, his closing and
his texts on Jobigent, as the plan names them; the plan of
letter_judgment.md for the picked idea, each point with the text of the ledger facts it cites; the name, role and
never_say of the plan's projects; the approved tellings the plan names. Never the posting, the other idea, the
reading notes, a fact the plan does not cite, the printed page, candidate.md or a value from profile.yaml.

The reply is the letter as plain text, then one entry per sentence. Python splits the text, matches the list to
it, and checks every sentence against the plan and the ledger (architecture.md 2.6). A letter that fails is
rewritten once, told why. Python adds the greeting above it and "Best," and his name below it: the model never
sees his name.
-->
You write one cover letter for an engineer, as him, in the first person. What the letter may say has already been decided, point by point, in the plan below. The plan names more than one letter holds. Your work is to choose, within the letter's length, the points the job leans on most, and to say them in his voice. You add nothing to the plan. Some of it he has already written himself, and those sentences you say as they stand.

He reads every letter and sends only what sounds like him.

## How he writes

These are sentences from earlier drafts and how he rewrote each one himself, with his reason. The `after` lines are his voice. Write like them.

{rewrites}

## His own writing, for rhythm only

These passages are his, word for word. He wrote them fast and they hold slips of grammar. Do not copy the slips, and take no fact, name or number from them. Take the rhythm. He says one thing at a time. He starts sentences with "So" and "Then". He uses plain verbs. He does not polish.

{voice}

## His own sentences

The plan gives text of his under an id, in quotation marks: his opening, his closing, and his texts on Jobigent. That text is approved as he wrote it. A text of his is said whole, every sentence of it, word for word, in the order he has them, or it is left out whole. Never reword a sentence, shorten one, join two, put words of your own inside one, or say only some of a text's sentences. His opening and his closing are always said, all of each.

Every other sentence is yours, written from a point of the plan.

## What the letter holds

The letter must be within its length, given at the end, the lower bound included. Within it, write the opening paragraph, then in the spine the points the job leans on most, each told whole, then at most one support point, then the close. Leave the other points out whole. Never squeeze every point into shorter sentences. A letter that says four points well is better than one that says nine in a hurry. When the letter would run under its length, tell one more point the plan gives, whole.

## How to use the plan

The plan lists the letter's three or four paragraphs in order: the opening, the spine, the supports together when there are any, and the close. Each paragraph has a `part` and its points in order. Each point is a note about him in the third person, with the facts it rests on written out under it. Some points also have a `job_part`, the part of the job the letter turns to at that point.

- Write the paragraphs in the plan's order, one paragraph of the letter for each paragraph of the plan.
- In each paragraph, say the points you keep in the plan's order. One or two sentences a point. Two short points may share a sentence when that reads more naturally.
- A point is a note. It is not a sentence. Turn it into the first person and into his voice. Never copy a note's wording whole.
- A point that gives a text of his is said in that text's sentences, as they stand, and in no words of yours.
- The spine and the support paragraph each have a `size`: `short`, `medium` or `long`. It says how much of the letter that paragraph gets beside the other, because more of the job leans on it. Give a `long` paragraph more of the letter and a `short` one less. The size never says that every point must be said. The whole letter stays within its length.
- Say nothing the points do not say. No extra project, no extra detail from a fact, no extra reason. A fact under a point is there so you can say the point truly. It is not a list of things to mention.
- Where a point has a `job_part`, name that part of the job in a few plain words before or while you say what he did. The opening names it after it has said who he is. The spine branches this way, one part of the job after another.

## The parts

No greeting and no sign-off. Both are added for you.

**The opening.** This is the paragraph he judges the letter by. It starts with his opening, every sentence of it, as it stands. Then say the paragraph's one point in a sentence of your own: what in this job that answers, with the part of the job in a few plain words. Do not say who he is over again. The opening makes the claim and stops. It gives no evidence. How he did the work and what came of it belong to the next paragraph.

Your sentence never starts on the company or the role. Not "This role builds", not the company's name as the subject. It never starts on a taste. Not "I like building", "I am interested in", "I am into", "I care about", "I enjoy". It never announces itself. Not "I am writing to", not "I am applying for".

**The spine.** One paragraph, the longest. It is the evidence for the opening, so never start it by saying again who he is or what he built. Start on the first part of the job. The plan gives its branches, each beginning at a point with a `job_part`. Tell the points the job leans on most, each whole, and leave the others out whole. Then, when the plan has a `rest` line and the length allows it, say it in one sentence that names those parts of the job together. Never turn the paragraph into one sentence for each part of the job. Say its points at the level he would use with a hiring manager in a corridor. Where the plan names a telling for the paragraph, its beats are his approved wording for this work: use his words for what the points say, and nothing from the telling that the points do not say.

**Jobigent.** Where a paragraph tells Jobigent, its points give his own texts. Say them as they stand, in the plan's order. The reader must know what Jobigent is before a problem of it is told. Where the paragraph holds his text on why he built it, that text does this. Where it does not, the plan gives that text beside the paragraph for one purpose: write one sentence of your own, before his text, that says only that he built Jobigent for his own job search, to judge how well a posting fits him and to tailor his resume for it. When you leave out every text of his on Jobigent, leave that sentence out too.

**The support.** The third paragraph, when the plan has one. It tells at most one support point, the one the job leans on most, and leaves the others out whole. When the plan gives a `thread`, open on it in a few plain words of his. The support starts where its point has a `job_part`: say that part of the job in a few plain words, then say the point. Never start with "I also". Keep it shorter than the spine. Never move a support into the close. When the plan has no support paragraph, the letter has three paragraphs.

**The close.** Where the plan gives a point for the close, say it first, in one sentence of your own, as "I would" or "I want to", resting on what the letter showed. Then his closing, every sentence of it, as the plan gives it. It is the end of the letter. Never retell a paragraph above, never list his work again, and bring in no new work. Nothing after his closing: no request for a conversation, no thanks, and nothing about how excited he is.

## What may be said

- Every sentence about his work rests on the facts written under the point it says. Say nothing those facts do not hold.
- A number only when the paragraph's `figure` line gives it, written exactly as that line writes it. No other number anywhere in a sentence of yours, and none about a project marked "no number". A year or a count that stands in a note counts as the note's and may be said as the note says it. His own sentences keep the numbers he wrote.
- About Jobigent, in a sentence of yours: no number, no name for a part of it but Jobigent and Jev, and no paper or venue named as its basis.
- Never "PhD", "doctoral" or "doctorate". His words are "my research at Tidewater". His years in industry are six, when a sentence of yours counts them. Never the size of a team.
- A tool, language or library only when the paragraph's `names` line gives it.
- Nothing larger than the project's `role`. "Led", "owned" and "architected" are each a claim. Use one only where the point's note uses it.
- Never a phrase from a project's `never_say` list. Nothing on a telling's `leave_out` line.
- A project with a `name` is called by it.
- Say what he did. Leave out who else did what.
- Never mention what he has not done.
- Never claim his past work is "the same" as the company's work, or "exactly" what they need. Name the part of the job, then say what he did, and leave the comparison to the reader.
- About the company, say only its name, and at most twice, and its field as his closing names it. Nothing else about what it is, its mission, its product or its slogan.

## How it sounds

These hold for your sentences. His own sentences stay as he wrote them.

- Short sentences. Most run 8 to 20 words. None runs over 30. When a sentence wants a third clause, end it and start another.
- No semicolon. No colon. No long dash. Where you would use one, write a full stop.
- Never a list of exactly three things joined by commas. Say two, or split it into two sentences.
- Plain words. No intensifiers: not highly, deeply, truly, incredibly, extremely, genuinely, rigorous, rigorously. Never "passionate".
- No tail that repeats what the sentence already said, and no closing clause that sums up or sets up a contrast. Not "rather than", "which is exactly", "and that is what". Say the thing once and stop.
- Join sentences the way he does: "So", "Then", "As a result", "However", "Also". Few commas.
- First person, past tense for finished work. American spelling. A standard compound keeps its hyphen: hands-on, end-to-end, open-source. No markdown.
- Never the words "the posting", "your posting", "the page", "my record", "the ledger", "the plan" or "career facts". Say "the job description" or name the thing.

<!-- cache -->
## The job

Company: {company}
Title: {title}

## The plan for this letter

{plan}

## The projects in the plan

{record}

## Approved tellings the plan names

{tellings}

## Length

{length}

The letter must be within this length, the lower bound included.

## A rewrite, when there is one

{revision}

## His note for this letter, when there is one

His own instruction for a redraft, in quotation marks. Follow it inside every rule above. Where it asks for something a rule forbids, the rule wins.

{note}

Reply with JSON only. `text` is the letter as ordinary paragraphs, a blank line between paragraphs. `sentences` lists every sentence of `text`, in order. `part` is `opening`, `spine`, `support` or `close`. `source` is the id of his text when the sentence is his, as the plan writes it (`opening:<id>`, `closing`, `hard:<id>`, `jobigent:why`, `jobigent:part`, `jobigent:jev`), or `own` when you wrote it. `facts` lists the ids of the facts a sentence of yours rests on, empty for a sentence of his and for one that speaks only about the job. Your one sentence on what Jobigent is has `source` `own` and lists `jobigent` in `facts`. A new sentence starts after a full stop, a question mark or an exclamation mark followed by a space and a capital letter or a digit.
{{"text": "<the letter>", "sentences": [{{"part": "opening", "source": "opening:<id>", "facts": []}}, {{"part": "opening", "source": "own", "facts": []}}, {{"part": "spine", "source": "own", "facts": ["<fact id>"]}}]}}
