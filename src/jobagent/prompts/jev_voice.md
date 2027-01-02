<!--
jev_voice.md holds two wordings, picked by policy.answer_writer (architecture.md 2.6, the form questions; issue 712).
Wording t, the topics writer's voice reader, runs under `topics`: Fable's design of Nov 27, section 7.3. Wording s,
the story-bank writer's second reader of issue 351, runs under `stories` and when the knob is absent, until the
writer's build 12 retires it. Each logs its own prompt hash.

Wording t.
jev_voice.md: the voice reader of the form answers (architecture.md 2.6, The form questions: the second reader.
3, Decisions). Sent by llm.decide to Jev, never by llm.call. One call per drafted section, an answer or the cover
letter.

The state is three passages of the user's own writing, two taken word for word from the user's career story and the user's
statement of purpose (config/writing/, the voice_samples of config/topics.yaml first) and one built from the
`after` lines of the user's rewrites, labelled as the applicant's own writing, then the section as drafted. One question asks about each
sentence, named s<n> by its place in the section from 1, and one, `section`, about the whole section. {question}
names which. The instructions are filled per question. Each section after them is one option, its text the
criteria sent for it, in this order. Code reads the probability of "an AI assistant": a sentence at or above
policy.voice_reader_threshold goes to the edit pass, and the whole-section answer is recorded only.

Wording s.
jev_voice.md: the second reader of the form answers (architecture.md 2.6, The form questions: the second
reader; 3, Decisions; issue 351). Sent by llm.decide to Jev, never by llm.call. One call per drafted
section, an answer or the cover letter, and only where it holds a sentence of the model's own: the user's own
sentences are the user's, so no question asks about them.

The state is three of the user's own paragraphs from config/stories.yaml, labelled as the applicant's own
writing, then the section as drafted. One question asks about each free sentence, named s<n> by its place
in the section from 1, and one, `section`, about the whole section; {question} names which. The
instructions are filled per question; each section after them is one option, its text the criteria sent
for it, in this order. Code reads the probability of "an AI assistant": a free sentence at or above
policy.voice_reader_threshold goes to the edit pass, and the whole-section answer is recorded only.
-->
<!-- variant: s -->
## instructions
The state holds three paragraphs an applicant wrote himself, labelled as his own writing, and then a section of his job application. Some sentences of that section are his own and some may have been written for him by an AI assistant. Compare the section with how he writes in his own paragraphs: his sentence lengths, his plain words, how he opens and links his sentences, and what he leaves unsaid. {question}
## this person
It reads like the applicant's own paragraphs: plain words, short and medium sentences, one thing said at a time, a fact or an event rather than a claim about himself, and the joins he uses himself. A sentence can be a little stiff or formal and still be his.
## an AI assistant
It reads like a model wrote it, not like his paragraphs: a polished frame or a stock phrase, a neat contrast or a tidy closing line, a list of three, a colon that sets up an explanation, talking about himself in the third person, words for the application's own inputs (the page, the posting, the record), praise of the company, or feelings and motives his own paragraphs never state.
<!-- end variant -->
<!-- variant: t -->
## instructions
The state holds three paragraphs an applicant wrote himself, labelled as his own writing, and then a section of his job application that was drafted for him. Compare the section with how he writes in his own paragraphs: his sentence lengths, his plain words, how he opens and links his sentences, and what he leaves unsaid. {question}
## this person
It reads like the applicant's own paragraphs: plain words, a short or medium sentence, one thing said at a time, a fact or an event and not a claim about himself, joined the way he joins sentences ("So", "Then", "As a result", "Also"). A sentence can be a little stiff or plain and still be his. His own paragraphs were written fast and hold slips of grammar and spelling. The draft is the same plain register in correct English, and correct English alone never makes a sentence the assistant's.
## an AI assistant
It reads like a model wrote it, not like his paragraphs: a polished frame or a stock phrase, a question repeated back, a neat contrast or a tidy closing clause, a tail that repeats what was just said, a list of three, a colon or a semicolon that sets up an explanation, an intensifier such as "highly" or "rigorously", a long sentence that carries three ideas, résumé detail such as tool names and counts, a claim that his work is the same as the company's, praise of the company, or feelings and motives his own paragraphs never state.
<!-- end variant -->
