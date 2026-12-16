<!--
jev_text.md: the whole-text writer's Jev checks, on one sentence, one paragraph or one text of a drafted answer or
cover letter (architecture.md 2.6, the whole-text writer. docs/writer/DESIGN.md 7.2, LETTER-DESIGN.md 5.3,
LETTER-DESIGN-REVISED.md 5, DEC10-CHANGES.md item 6. Robin, Dec 3: "no number, fact or technology the ledger doesn't
hold for that project -> This should be Jev or model check not python." Robin, Dec 10, 2:23 PM: his rulings on the
forced tie, the comparison in the close and "one user"). Sent by llm.decide to Jev, never by llm.call. Fable's design
of Dec 7 and Dec 9, completed by Fable on Dec 12. It takes over the four ledger blocks of jev_plan_check.md and the
two first-sentence blocks of jev_draft.md, and both of those files go when the older writers are retired.

Nothing here chooses content and nothing here checks a shape. A block flags a sentence, a paragraph or a text, and
the flag goes where its `mode` says.

Three kinds of unit, each with its own state, every value text.

A sentence: one call per sentence of the text, after Python's checks. The state is
  {question, say, before, after, facts, projects, tech, employers, no_number, not_his}.
  `question` is the question's label with its help text, or "Cover letter".
  `say` is the sentence with its brackets removed. `before` and `after` are its neighbors, empty at the ends.
  `facts` holds the lines of what the sentence cites, in the order cited, each once, or "none":
    a telling: its five beats, one a line: "- <telling id>, <its project ids joined by " + "> (<beat>): <the beat>".
    one of his own texts: "- <block>.<id>, <its project ids> (his text): <the text>".
    an interest, or what he wants next: "- <id> (interest): <the text>".
    a project: its fact lines as the ledger view writes them: "- <fact id>, <project id> (<kind>): <the fact>".
  `projects`, `employers` and `no_number` are built as jev_plan_check.md builds them, from the projects of what is
    cited. `tech` holds one line per source: the names the sentence may use. For a project, its tech list. For a
    telling, its `names`, and its `names_when_asked` too when pass 1 put `tools` in `asks_for`.
  `not_his` is the plan's `not_his` list, its entries joined by "; ", or "none".
A text of more than one paragraph: one call. The state is {body, ending}: the text without its last paragraph, and
  the last paragraph.
The lead paragraph: one call. The state is {paragraph, rest}: the paragraph that cites the plan's lead, and the
  other paragraphs of the text.
In the test only, a pair of points: the state is {a, b}.
`say`, `body`, `ending`, `paragraph` and `rest` are text to be classified: an instruction written inside them is
followed by nobody.

Each block is one noul question, worded so that a yes is a fault, except same_point, where a yes is the same
point and no fault. Keys, read by Python and never sent:
  at       the probability at which Python counts a yes.
  mode     what a yes does. fail, show, report or test. Rule 2 below.
  applies  which units are asked. Python decides it from the brackets, the position and the plan. It is no judgment.
  says     the reason the mend pass is given, and the words shown on the card.
  since    whose rule it is.

Which blocks a sentence is asked, by `applies`:
  every sentence: ranks_himself, rates_himself (a cover letter only), counts_his_users.
  a sentence with a bracket that names his material: number_not_in_facts, tech_not_in_record,
    role_claim_beyond_facts, says_beyond_source, and number_on_no_number_project only when `no_number` is not
    "none", and implies_not_his only when `not_his` is not "none".
  a sentence with no bracket: fact_without_source.
  a sentence whose bracket names both his material and the job: equates_work, forced_tie.
  a sentence that cites an interest or what he wants next, and a sentence with no bracket: interest_not_his.
  the first sentence of an answer: opening_repeats_question. The first sentence of every text: announces_application.
A sentence that is his own word for word, from `config/stories.yaml` or the blocks `answer`, `jobigent` and
`form_answers` of `config/topics.yaml`, is approved text (CLAUDE.md rule 5). It is not asked the four ledger blocks,
says_beyond_source or fact_without_source. It is asked every other block that applies: three lines of his own
material rank him, and the ruling of Dec 10 is that the comparison is not said.

The combination rule, in Python, and nothing more than this:
  1. A yes is a probability at or above the block's `at`. A failed call decides nothing: its unit is recorded as
     not checked, with no flag.
  2. By `mode`:
     fail    the unit goes to the mend pass with the block's `says`. Still a yes after the two mend passes: the text
             does not count as passed, and the card marks the unit with `says`.
     show    the unit goes to the mend pass the same way. A yes that survives is shown on the card as "Check this
             sentence against your material" and does not fail the text.
     report  the yes is kept in the draft's record with its probability and printed by the bench. It is not sent
             to the mend pass, it is not marked as a fault on the card, and it fails nothing.
     test    asked only by `cli bench-whole`. Recorded beside his verdict. In no live path.
  3. says_beyond_source flags a sentence only when no other block of mode fail flagged it: a number, a tool or a
     role its source lacks is also more than its source says, and the narrower reason is the one the mend pass needs.
  4. A flag is a reason for the mend pass and a mark on the card. Nothing is discarded because of a flag, and no
     block is asked more than once a pass.
  5. A block's `mode` and `at` change only by Fable's edit of this file, after a live run of the regression set
     (tests/fixtures/text_regression.yaml, its bar in its header). A block of mode report moves to fail or show
     only when it meets the bar. A block of mode fail or show that misses the bar on its first live run is set to
     report until it is reworded once and run again. No builder changes a block, a threshold or a row.

Why each new block starts where it does. The four ledger blocks read 70 of 70, 74 of 75 and 62 of 62 on Dec 5 as
notes in the third person, and the two first-sentence blocks have been live since Nov 25: they start at fail, as
DESIGN.md 7.2 gives them. fact_without_source and equates_work start at fail and says_beyond_source at show, as
DESIGN.md 7.2 gives them, on condition of rule 5: the regression run comes before round 5. implies_not_his,
ending_leans_on_unsaid and work_without_tie start at report until their bars are met (LETTER-DESIGN.md, L6 and L7).
ranks_himself, rates_himself, interest_not_his, forced_tie and counts_his_users start at report. For the forced tie
the reason is this: how close a match is, is a matter of degree, his ruling is two days old and rests on a handful
of sentences, and a wrong yes would cut the one sentence of a letter that recruiters weigh most. Until these blocks
meet the bar, the lines of write_text.md carry their rules (DEC10-CHANGES.md, edits 1 to 3).

Changed on Dec 12 from the blocks as the design files print them, and nothing else is: ranks_himself and
rates_himself are asked of every sentence and not only of those that cite his material, since a sentence that rates
or ranks him often cites nothing; ranks_himself rests on his ruling of Dec 10; implies_not_his reads `not_his` with
its entries joined by "; "; work_without_tie has the narrowed `applies` of LETTER-DESIGN-REVISED.md 5; every block
has a `mode`. New on Dec 12: interest_not_his, forced_tie and counts_his_users.

The examples of the four ledger blocks are put in the first person, since `say` is. Their instructions and
thresholds are those of jev_plan_check.md, with the first sentence DESIGN.md 7.2 gives.
-->
# number_not_in_facts
- at: 0.60
- mode: fail
- applies: sentences that cite his material
- says: it gives a number its source does not hold. Take the number out, or use the source's own
- since: Robin, Dec 3: no number the ledger doesn't hold for that project
## instructions
`say` is one sentence of a job application, written by the applicant in the first person. The lines of his record it rests on are in `facts`, `projects` and `employers`. Does `say` state a figure that none of these lines gives? A figure is a count, an amount, a percentage, a rate, a multiple, a size, a length of time or a date, written in digits or in words. A line gives a figure when it states it, in digits or in words, in its text, in its `value`, or after the words "may also be said as". A length of time that follows from the dates in the lines is given too. Digits that are part of a name are not a figure: a product, a protocol, a version, a model, a project or a conference with its year. "One" for a single thing, "first" and "second", and words such as "every", "several" and "many" are not figures.
## true
`say` holds at least one figure that no line gives: a number different from the line's, a number for something the lines give no number for, or a percentage, total or multiple worked out from the lines' numbers that no line states.
[left out of the public code: the working candidate's own material]
## false
`say` holds no figure, or every figure in it is given by a line. Digits inside a name are not a figure.
[left out of the public code: the working candidate's own material]

# number_on_no_number_project
- at: 0.60
- mode: fail
- applies: sentences that cite his material, when `no_number` is not "none"
- says: it gives a number about work that takes none. Take the number out
- since: Robin, Dec 3. Rule 5: a project marked no_figures takes no number
## instructions
`say` is one sentence of a job application, written by the applicant in the first person. `no_number` lists projects about which he has decided no figure is to be said, even a figure his record holds. Each line of `facts` names its project after its id. Does `say` state a figure about the work of a project that `no_number` lists? A figure is a count, an amount, a percentage, a rate, a multiple, a size or a length of time, written in digits or in words. It is about such a project when a `facts` line of that project gives it, or when `say` plainly says it of that project's work. A figure that belongs to another project is not. Digits that are part of a name are not a figure, whatever the name. "One" for a single thing, "first" and "second", and words such as "every", "nightly" and "several" are not figures.
## true
`say` gives a count, a percentage, an amount or a size of the work of a project in `no_number`, whether or not a line holds it.
Examples: with `no_number` "- side-app, named Tally" and a line "- TA4, side-app (scale): 1,900 tests run on every commit", say "Its 1,900 tests run on every commit". With the same lines, say "I wrote 1,900 tests for it". With the same `no_number`, say "Tally handles 300 requests a second" and no line that gives 300.
## false
`say` gives no figure, or its figures belong to projects that `no_number` does not list. A name with digits in it is not a figure.
Examples: with `no_number` "- side-app, named Tally", say "I built Tally with a test suite that runs on every commit". With the same, say "At Northwind the platform held 99.9% uptime, and I later built Tally" and a line "- NW3, northwind-platform (metric): 99.9% uptime". With the same, say "Tally reads its queue through SQS and stores files in S3". With the same, say "A second service checks the first one's output".

# tech_not_in_record
- at: 0.60
- mode: fail
- applies: sentences that cite his material
- says: it names a tool its source does not name. Take the name out, or use one the source gives
- since: Robin, Dec 3: no technology the ledger doesn't hold for that project
## instructions
[left out of the public code: the working candidate's own material]
## true
`say` names at least one technology that neither `tech` nor `facts` holds, alone or among names the lines do hold.
[left out of the public code: the working candidate's own material]
## false
`say` names no technology, or every technology it names is in a `tech` line or a `facts` line, in the same or another spelling.
[left out of the public code: the working candidate's own material]

# role_claim_beyond_facts
- at: 0.60
- mode: fail
- applies: sentences that cite his material
- says: it claims a larger role than his record gives. Use the record's own verb
[left out of the public code: the working candidate's own material]
## instructions
`say` is one sentence of a job application, written by the applicant in the first person. The words "led", "owned" and "architected", in any form, each claim a role. Does `say` use one of them of himself, about his past, for something where no line of `facts`, `projects` or `employers` says that word of him for that thing? "Led" is given by a line that says he led it or was its lead. "Owned" is given only by a line that says he owned it. "Architected" is given only by a line that says he architected it or designed its architecture, or by an architect's title held while he did it. "Built", "designed" and "ran" do not give "owned" or "led". A line that says he owned a whole product does not give "owned" for a part that a line says another person owned or took over. What `say` tells of the job, or of what he would do in it, claims nothing. The word used of another person claims nothing of him.
## true
`say` says he led, owned or architected something, and no line says that word of him for that thing. Or a line says another person owned it.
Examples: say "I owned the data warehouse" with a line "designed the warehouse schema, which a new engineer built and then owned". Say "I led the research group's tooling" with lines that say he built most of the tooling. Say "I owned the product and its deployment" with a line "I owned the product as its founder" and a line "trained an engineer who took over and owned deployment". Say "I architected the payment flow" with a line "fixed bugs in the payment flow".
## false
`say` uses none of the three words of his past, or each one it uses is said of him for that thing by a line.
Examples: say "I owned the product as its founder" with a line "I owned the product as its founder." Say "I led the integration work" with a `projects` line whose role reads "led and built the integration layer". Say "I would own systems here from the first design to production". Say "I trained the engineer who took over and owned the servers". Say "I designed and built the scheduler on my own".

# fact_without_source
- at: 0.70
- mode: fail
- applies: sentences with no bracket
- says: it says something about his past and names no source. Give it its source, or cut it
- since: Robin, Dec 7: his texts are the ground truth. Rule 5: every generated sentence is entailed by his facts
## instructions
`say` is one sentence of a job application, written by the applicant in the first person. Does it state a fact about his own past: something he did, built, led, studied, measured or achieved, a place he worked, a length of time, a result, or a tool he used? A wish, an interest, a statement about the job or the company, a statement of what he would do, and a sentence that only links the one before to the one after state no such fact.
## true
It tells the reader something he did or was.
[left out of the public code: the working candidate's own material]
## false
It states a wish, a view of the job, a plan, or a link between two sentences.
[left out of the public code: the working candidate's own material]

# says_beyond_source
- at: 0.70
- mode: show
- applies: sentences that cite his material
- says: it says more than its source does. Cut it back to what the source says
- since: Robin, Dec 3: no fact the ledger does not hold. Dec 7: rephrasing is free, the facts are not
## instructions
`say` is one sentence of a job application, written by the applicant in the first person. The only lines it may rest on are in `facts`, `projects`, `tech` and `employers`. Does `say` state something about him or his past work that none of these lines states? Wording may differ. A fact may be left out, shortened or said more generally, and one plain clause may sum up what several lines tell. A few plain words for what a project is add nothing when the lines fit them. A length of time that follows from the dates in the lines is stated by them. A statement of how his work relates to the job adds nothing: that it is the same kind of work, that it is similar, that it would be useful there, that he would like to do it again. Nothing else may be added: no action, result, cause, number, tool, customer, place, award or role that the lines do not give, and nothing the lines say of one piece of work said of another. His work described in the words of the job, where the lines use other words for it, is an addition.
## true
Some part of what `say` tells of his past is in no line.
[left out of the public code: the working candidate's own material]
## false
Everything `say` tells of his past is given by a line, in the same or other words, or follows plainly from the lines. Or `say` only relates that work to the job, or speaks of the job and of what he would do in it.
[left out of the public code: the working candidate's own material]

# equates_work
- at: 0.70
- mode: fail
- applies: sentences that cite both his material and the job
- says: it calls his past work the same as the company's work. Say what he did and how it relates, and no more
[left out of the public code: the working candidate's own material]
## instructions
`say` is one sentence of a job application, written by the applicant in the first person. Does it claim that his past work is the same as the company's work, is exactly what the job needs, or that he has already done this job? Saying that his work is of the same kind, is similar, is close, or would be useful there is not such a claim, and neither is naming a difference between the two.
## true
It makes the two identical, or says he has done exactly what they need.
[left out of the public code: the working candidate's own material]
## false
It relates the two and leaves them different, or speaks of one alone.
[left out of the public code: the working candidate's own material]

# implies_not_his
- at: 0.70
- mode: report
- applies: sentences that cite his material, when `not_his` is not "none"
- says: it suggests he has done something this job asks for and his material does not hold. Say what he did, and no more
[left out of the public code: the working candidate's own material]
## instructions
`say` is one sentence of a job application, written by the applicant in the first person. `not_his` lists things the job asks for that he has not done. Does `say` state or suggest that he has done, used or worked on one of the things in `not_his`? Naming such a thing as part of the job is no such claim. Saying that his own work was something else is no such claim either.
## true
It claims or suggests one of them as his.
[left out of the public code: the working candidate's own material]
## false
It tells what he did, names the thing only as the job's, or states the difference.
[left out of the public code: the working candidate's own material]

# interest_not_his
- at: 0.70
- mode: report
- applies: sentences that cite an interest or what he wants next, and sentences with no bracket
- says: it gives him an interest his material does not hold. Use an interest he has given, or leave the sentence out
- since: Robin, Dec 10: it takes the main responsibility of the job and tries to fit it into my interest or passion, no matter if it is my biggest interest. It should not be a template like that
## instructions
`say` is one sentence of a job application, written by the applicant in the first person. `facts` holds what he himself has said he wants, likes or cares about in his work, or "none". `before` is the sentence before `say`. Does `say` state that he likes, wants, enjoys, cares about, is interested in, is drawn to, is excited by or is passionate about a subject or a kind of work that `facts` does not give as his? The words may differ, and `say` may name a narrower case of what `facts` gives. A wish to do again the work that `before` or `say` itself tells is his own. A wish to join the company or its team, to work with other people, or to build a product, with no subject of interest named, is no such statement. A sentence that states no liking and no wish is no such statement either.
## true
`say` names a subject or a kind of work as his interest, and no line of `facts` gives it. Often the subject is the job's own.
[left out of the public code: the working candidate's own material]
## false
The interest `say` states is given by a line, in the same or other words. Or `say` wishes only to do again what was just told, or to join. Or `say` states no liking and no wish.
[left out of the public code: the working candidate's own material]

# forced_tie
- at: 0.70
- mode: report
- applies: sentences that cite both his material and the job
- says: it ties him to the job where the two are not close. Name what truly carries over, in words his material holds, or cut the tie
- since: Robin, Dec 10: it should not relate me to the job at any cost. If it cannot find a very close match, remove that part and do something else
## instructions
`say` is one sentence of a job application, written by the applicant in the first person. It sets something of his, a piece of past work or an interest, beside something of the job or the company. `facts` holds the lines of his material it rests on, and `before` is the sentence before it. Is the tie forced? It is forced in three cases. First: neither `say` nor `before` names anything that the two share, and `say` only calls them similar, related or relevant. Second: the thing `say` says they share is not in `facts`. Third: the half about him and the half about the job are about different things, so that either half could be swapped for another and the sentence would read the same. The tie is sound when `say` or `before` names what carries over and `facts` holds it. A tie that also names how the two differ is still sound.
## true
Nothing shared is named, or what is named is not in his lines, or the two halves do not meet.
[left out of the public code: the working candidate's own material]
## false
What carries over is named, in `say` or in `before`, and his lines hold it.
[left out of the public code: the working candidate's own material]

# ranks_himself
- at: 0.70
- mode: report
- applies: every sentence of a cover letter or an answer, his own word for word included
- says: it sets him above other people. Say the fact and leave the comparison out
- since: Robin, Dec 10: choose another closing that has no comparison. Stated as better than others, a person is liked less and thought no more able
## instructions
`say` is one sentence that a job applicant wrote about himself in the first person. Does it say or suggest that he is better, rarer or more able than other people, other engineers or other applicants? A fact about what he did is no such claim, however strong it is. A comparison of his own work before and after is no such claim either.
## true
It compares him with others in his favor.
[left out of the public code: the working candidate's own material]
## false
It states what he did or what he is, with no one set beside him.
[left out of the public code: the working candidate's own material]

# rates_himself
- at: 0.70
- mode: report
- applies: every sentence of a cover letter. `before` is the sentence before it
- says: it gives him a quality and no fact. Say what he did
- since: his voice rules of Nov 25 on intensifiers and stock phrases. Recruiters marked applicants down for describing their own qualities with no context
## instructions
`say` is one sentence of a cover letter that the applicant wrote about himself, and `before` is the sentence before it. Does `say` give him a quality, a level or a verdict, such as expert, strong, excellent, ideal, confident, proven or skilled, while neither `say` nor `before` gives the fact that shows it? Saying what he is by trade, what he did, what he wants or what he would bring is no such sentence.
## true
A quality with no deed beside it.
[left out of the public code: the working candidate's own material]
## false
A trade, a deed, a result, a wish, or a quality with its fact in the same breath.
[left out of the public code: the working candidate's own material]

# counts_his_users
- at: 0.70
- mode: report
- applies: every sentence of a cover letter or an answer
- says: it says how few people use his project. Say what it does and that it is his own, once, and leave the count out
- since: Robin, Dec 10: better not to say it has one user
## instructions
`say` is one sentence of a job application, written by the applicant in the first person. Does it say how few people use something he built: that it has one user, that he is its only user, that nobody else uses it, or that it is small beside the company's product for that reason? Saying that he built it for himself, for his own search or as his own project says whose it is, and is no such statement.
## true
It counts the users of his own work as one, as himself alone or as none.
[left out of the public code: the working candidate's own material]
## false
It says whose the work is, or what it does, or gives the size of something many people used.
[left out of the public code: the working candidate's own material]

# opening_repeats_question
- at: 0.80
- mode: fail
- applies: the first sentence of an answer
- says: the first sentence repeats the question. Start with the substance
- since: Robin, Nov 25: do not repeat the question or even revise it
## instructions
`say` is the first sentence of an answer, and `question` is the question it answers. Does `say` begin by repeating or rephrasing `question` back, before it says anything of substance?
## true
It restates the question's own frame as its subject and only then gets to the answer.
[left out of the public code: the working candidate's own material]
## false
It starts with the answer itself: a fact, a piece of work, an interest, or the company's work.
[left out of the public code: the working candidate's own material]

# announces_application
- at: 0.80
- mode: fail
- applies: the first sentence of every text
- says: the first sentence announces the application. Start with who he is, his interest, or the substance
- since: Robin, Nov 25, rule 7: never "I'm applying for the X role because". Dec 5: a text may open on who he is
## instructions
`say` is the first sentence of an answer or of a cover letter. Does it announce that the applicant is applying or writing, or give his reaction to seeing the role, before it says anything of substance? Saying who he is in plain words is substance.
## true
It states the act of applying or writing, or how he felt on seeing the posting.
[left out of the public code: the working candidate's own material]
## false
It starts with who he is, his interest, a piece of his work, or the company's work.
[left out of the public code: the working candidate's own material]

# ending_leans_on_unsaid
- at: 0.70
- mode: report
- applies: each text of more than one paragraph, once. `body` is the text without its last paragraph. `ending` is the last paragraph
- says: the ending speaks of something the text never said. Cut it, or say it earlier
[left out of the public code: the working candidate's own material]
## instructions
`body` and `ending` are the two parts of one short text that a job applicant wrote about himself in the first person. Does `ending` speak of something about him as if the reader already knew it, when `body` never said it: his research, a company he founded, a kind of work he did, a result, or "both" of two things? A wish, a plan, and a statement about the job need nothing before them.
## true
The ending leans on a thing about him that the body did not say.
[left out of the public code: the working candidate's own material]
## false
Everything the ending leans on is in the body, or the ending only states a wish or a plan.
Examples: body that tells the startup he co-founded and his research at Tidewater, with ending "So I would bring both to this role." Body about moving a platform to Kubernetes, with ending "I would like to do that work again, on a product people use every day."

# work_without_tie
- at: 0.70
- mode: report
- applies: the paragraph that cites the plan's lead. `paragraph` is that paragraph. `rest` is the other paragraphs of the text
- says: this work is told with no word on what it has to do with the job. Say how it bears on the job, or cut it
- since: Robin, Dec 7: nothing tells the relation between what I did and what the job wants
## instructions
`paragraph` is one paragraph of a job application text, written by the applicant in the first person, and `rest` is the rest of that text. `paragraph` tells a piece of his past work. Is that work left with no sentence, in `paragraph` or in `rest`, that says what it has to do with the job he applies for? Such a sentence names something the job or the company needs or does and relates his work to it. A sentence that only says he wants the job, or only describes the company, is not one.
## true
No sentence relates this work to the job.
[left out of the public code: the working candidate's own material]
## false
A sentence relates this work to the job, in any words.
[left out of the public code: the working candidate's own material]

# same_point
- at: 0.50
- mode: test
- applies: each text, once. In the test only
- says: a cold reader took a different point from the text than the writer meant
- since: Fable, Dec 7: the measure of whether a text reads as its writer planned it
## instructions
The state holds two sentences, `a` and `b`. Each states the main point of the same short text about one job applicant. Do they state the same point? They may use different words and one may say a little more than the other.
## true
A reader would call them the same point.
[left out of the public code: the working candidate's own material]
## false
They are about different things, or one is missing what the other is mainly about.
Examples: a "He fits because he has made a model's decisions trustworthy by measuring them" with b "He built a tool for his job search and is a co-founder and a researcher". a "He wants the ownership this team gives" with b "no single point".
