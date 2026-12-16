<!--
jev_rules.md: Robin's voice rules, judged on one sentence of a drafted answer or cover letter (architecture.md
2.6, The form questions: the rules reader. 4, Generated text. 3, Decisions. Robin's rules of Nov 25 and his
answer of Nov 27: a voice rule is a failure when a model judges it, never by a pattern in Python). Sent by
llm.decide to Jev, never by llm.call. One call per sentence, after Python's fact checks.

The state is {question, kind, sentence, before, after, words, first, team}: the question's label ("Cover letter"
for a letter), the section's kind (an answer or a cover letter), the sentence, the sentence before it and the
one after it (empty strings at the ends), the sentence's word count as Python counted it, whether it is the
section's first sentence, and `team`, which reads "asked" when the question asks who did what and "not asked"
otherwise.

Each block is one noul question, worded so that a yes is a fault. Keys: applies (which sentences are asked),
says (the reason given to the rewrite and the edit pass), since. Python counts a yes at
policy.voice_rules_threshold or above (absent 0.80). A yes is a failure of that sentence. A section with a
failed first sentence, or with three failed sentences, goes to the rewrite pass. Every other failed sentence
goes to the edit pass. A sentence that still fails after the edit pass's two passes keeps the best version
(CLAUDE.md rule 8) and marks the draft "Failed a voice rule", with `says`.
-->
# semicolon_or_colon
- applies: every sentence
- says: it uses a semicolon or a colon. End the sentence there and start a new one
- since: Robin, Nov 25, rule 1: no semicolons and no colons in prose. A colon reveal is a red flag
## instructions
Does `sentence` use a semicolon, or a colon that introduces an explanation, a list or a reveal?
## true
A semicolon joins two statements, or a colon is followed by what the first half promised.
[left out of the public code: the working candidate's own material]
## false
It has neither. A colon inside a time, a web address or a ratio does not count, and a hyphen in a compound word does not count.
[left out of the public code: the working candidate's own material]

# list_of_three
- applies: every sentence
- says: it lists exactly three things. Say two, or split it into two sentences
- since: Robin, Nov 25, rule 2: a list of exactly three items is an AI fingerprint
## instructions
Does `sentence` hold a list of exactly three items or three actions in a row, joined by commas with "and" or "or" before the last?
## true
Three nouns, three phrases or three verb phrases stand in one series.
[left out of the public code: the working candidate's own material]
## false
The series has two items, or four or more, or the sentence has no series.
[left out of the public code: the working candidate's own material]

# long_or_tangled
- applies: every sentence
- says: it is too long or carries too many ideas. Split it
- since: Robin, Nov 25, rule 3: long sentences are an AI tell, long and confusing ones above all
## instructions
Is `sentence` too long, or does it carry so many ideas that a reader has to read it twice? `words` is its length. Over 30 words is too long. For the first sentence of a cover letter, over 25 words is too long.
## true
It runs past the limit, or it packs three or more separate ideas into one sentence so that the thread is hard to follow.
[left out of the public code: the working candidate's own material]
## false
It is within the limit and says one or two things clearly.
[left out of the public code: the working candidate's own material]

# intensifier
- applies: every sentence
- says: it uses an intensifier. Say it plainly: interested in, love, proud of
- since: Robin, Nov 25, rule 5: "highly passionate", "rigorously", "rigorous", "proudest"
## instructions
Does `sentence` use a word whose only job is to make a claim sound stronger?
## true
An adverb or adjective turns the claim up: highly, deeply, truly, incredibly, extremely, genuinely, rigorous, rigorously, passionate with an adverb, or a superlative about himself such as proudest.
[left out of the public code: the working candidate's own material]
## false
The claim is stated plainly. "Proud of", "interested in", "love" and "miss" are plain. A measured comparison is plain. A standard compound such as hands-on or high level is not an intensifier.
[left out of the public code: the working candidate's own material]

# redundant_tail
- applies: every sentence
- says: its ending repeats or sums up what was already said. Say the thing once and stop
[left out of the public code: the working candidate's own material]
## instructions
Does `sentence` end with a clause that adds no new fact: one that repeats what the sentence or the one before it already said, sums it up neatly, or sets up a contrast for effect?
## true
The last clause could be cut and nothing would be lost, or it is a tidy closing line.
[left out of the public code: the working candidate's own material]
## false
The sentence ends on a fact, a result or a reason that was not said before.
[left out of the public code: the working candidate's own material]

# input_words
- applies: every sentence
- says: it talks about the pipeline's own inputs. Say "the job description" or name the thing
- since: Robin, Nov 25, t03 and t24: "the posting", "my record", "what the page can't show"
## instructions
Does `sentence` speak of the documents this text was drafted from, as a reader of the application would never call them?
## true
It says the posting, your posting, my record, my career record, career facts, the ledger, or the page in the sense of his résumé.
[left out of the public code: the working candidate's own material]
## false
It names things as an applicant would: the job description, the role, his résumé by that name, or a web page that is part of his work.
[left out of the public code: the working candidate's own material]

# resume_detail
- applies: every sentence
- says: it carries bookkeeping detail no reader needs. Keep what he did and drop the count
- since: Robin, Nov 25, rule 8 and t09: no commit hashes, no spec line counts, no test counts
## instructions
Does `sentence` carry bookkeeping detail about how the work was recorded or measured internally: a commit name, a count of lines, tests, files or labels, a version string, or the name of a library where the plain word would do?
## true
It names a commit, counts lines, tests, files or labels, or names a library where "code" or "a schema" would say the same.
[left out of the public code: the working candidate's own material]
## false
It tells the work in plain terms. A result that belongs to the story is not bookkeeping, and a tool the question asked about is not either.
[left out of the public code: the working candidate's own material]

# names_who_else
- applies: sentences of a section whose `team` is "not asked"
- says: it says who else did the work, which the question did not ask. Say what he did
- since: Robin, Nov 25, rule 13: leave out who else did the work when it isn't asked
## instructions
Does `sentence` say that someone other than the applicant built, implemented or carried out part of the work?
## true
A teammate, a hire or "my team" is the one doing the building in the sentence.
[left out of the public code: the working candidate's own material]
## false
The applicant is the one acting, including when what he did was to lead, mentor or train someone.
[left out of the public code: the working candidate's own material]

# stock_phrase
- applies: every sentence
- says: it uses a stock application phrase. Say the plain fact in his own words
- since: Robin, Nov 12, the stock phrase list. Nov 28, it moves to Jev with the other voice rules
## instructions
Does `sentence` use a stock phrase of job applications, the kind that could stand in any applicant's letter and says nothing about this one?
## true
It holds a phrase such as "I am excited to apply", "I am thrilled", "passionate about", "perfect fit", "great fit", "dream job", "proven track record", "team player", "detail-oriented", "hit the ground running", "results-driven", "self-starter", "I am writing to express my interest" or "thank you for considering my application", or a close variant of one. A buzzword such as "leverage" or "cutting-edge" counts too.
For example "I am excited to apply for this role." and "I have a proven track record of delivering results.".
## false
It states a fact or a reason in plain words, even a warm one.
[left out of the public code: the working candidate's own material]
