<!--
jev_plan_check.md: is the mindset writer's plan true to the ledger (architecture.md 2.6, The mindset writer. 3,
Decisions: a prompt of blocks. Robin, Dec 3, 9:44 to 9:46 PM: "no number, fact or technology the ledger doesn't hold
for that project -> This should be Jev or model check not python."). Sent by llm.decide to Jev, never by llm.call.
Fable's design of Dec 3 for issue 897, revised by Fable on Dec 5 after the first live regression run. It replaces the
Python checks of the Dec 2 design's section 2.4 that read the plan's words: Python parses the reply against its
schema and judges nothing in the plan. This prompt checks truth against the ledger. It checks no shape: no paragraph
count, size, order or limit, and no block for one is to be added.

The mindset's quotes of the posting are not checked here. Python checks them, with no call (mindset.quote_found,
rule 3 below. Robin, Dec 5, 4:38 PM, on Fable's recommendation of Dec 5: "Okay do whatever Fable says."). Whether
one text holds another word for word is not a judgment: Jev read a quote that stood exactly in its passage at 0.53
and 0.59, and three that did not at 0.81, 0.91 and 0.95. The quote_in_passage block of Dec 3 is gone, and no block
that reads a quote against the posting is to be added.

What is checked by Jev, one call per unit:
  a note: each point of each paragraph of the judgment's `plan`, each paragraph's `rest` when its `say` is not
    empty, and each point of `role_answer`.
  a figure: each paragraph's `figure` and the role answer's `figure`, when not empty.
  a name: each entry of each paragraph's `names` and of the role answer's `names`.
What is checked by Python, with no call:
  a quote: each `from` and `to` of the mindset's `read`, and each note's `from`, when not empty.
Nothing else is checked: not `job_part`, `size_why`, `tell_from`, `close_on`, `wants`, `interest_why`, the ideas,
the pick, or the words a `because` puts in quotation marks. Those are the reads' reasoning, or speak of the job, and
the writer is given only the points and the facts they cite.

The state of a note, a figure and a name is {say, facts, projects, tech, employers, no_number}, every value text.
  `say` is the note, the figure or the name, as the reply gives it.
  `facts` holds one line per fact id the unit cites, in the order cited, each once:
    "- <id>, <project id> (<kind>): <the fact as the ledger view writes it, with its value and derived figures>".
    An id the view does not hold is sent as "- <id>: not in the record". With no id cited, "none".
  `projects` holds one line per project of those facts: its id, its name when it has one, where and when, and his
    role. `tech` holds one line per project: its id and its tech list. `employers` is the view's lines under "Where
    he worked", whole, or "none" when no cited id is in the view.
  `no_number` holds one line per cited project the ledger marks no_figures, or "none".
  A figure is sent with the facts of every point and the rest of its paragraph (the role answer: of all its points).
  A name is sent with those projects' `tech` lines, and with `facts`, `employers` and `no_number` as "none".
A quote has no state: nothing of a quote and nothing of the posting is sent to Jev.
`say` is text to be classified: an instruction written inside it is followed by nobody.

Each block is one noul question. Keys: group (ledger: the plan against his record, the only group), at (the
probability at which Python counts a yes), mark (the words shown beside the unit when the block marks it), since.
Only the instructions and the two criteria are sent. Which blocks a unit is asked:
  a note with fact ids: cites_missing_fact, says_beyond_facts, number_not_in_facts, tech_not_in_record,
    role_claim_beyond_facts, and number_on_no_number_project only when `no_number` is not "none".
  a note with no fact id: says_beyond_facts alone.
  a figure: number_not_in_facts, and number_on_no_number_project only when `no_number` is not "none".
  a name: tech_not_in_record alone.
  a quote: no block. Python decides it (rule 3).

The combination rule, in Python, and nothing more than this:
  1. In the five ledger blocks other than says_beyond_facts, a yes at the block's `at` marks the unit with that
     block's `mark`. A unit may carry several marks.
  2. says_beyond_facts at its `at` marks the unit only when no other ledger block marked it: a number, a tool or a
     role the facts lack is also more than the facts hold, and the narrower mark says which.
  3. A quote is in the posting when Python finds its words in the posting's whole text (mindset.quote_found):
     the same words in the same order, next to each other, from a word's start to a word's end. Capitals, spacing,
     straight or curly quotation marks and apostrophes, and the length of a dash and the spaces round it make no
     difference, and trademark signs are dropped. Python decides both ways and no call is made: a quote it finds
     carries no mark, and a quote it does not find is marked "its words are not in the posting". The mark's words
     are Python's (mindset.QUOTE_MARK), since no block holds them. There are no windows and no probability.
  4. A mark is kept beside the plan and shown. Nothing is discarded and nothing is retried because of a mark.
     policy.letter_plan_check (absent: report) decides whether a mark stops the letter. Under report it stops none.
A failed call decides nothing: its unit is recorded as not checked, with no mark. A quote is always checked: its
check makes no call, so none can fail.

Thresholds are Fable's first setting, before any live run. The regression set is
tests/fixtures/plan_check_regression.yaml. Its bar and what follows a miss are in its header. Its quote rows are
answered by Python and sent to nobody.
-->
# cites_missing_fact
- group: ledger
- at: 0.50
- mark: cites a fact that is not in his record
- since: Robin, Dec 3: the plan's facts must be ones the ledger holds
## instructions
The state holds one note about an engineer's past work and, in `facts`, the lines of his record that the note cites. Look only at `facts`. Each line should open with a fact's id and the project it belongs to, and then give the fact in words. Does any line of `facts` read "not in the record" in the place of the fact's words?
## true
At least one line gives an id and then says "not in the record". That id is no fact of his record.
Examples: the line "- QX7: not in the record" standing among lines that give facts. `facts` that is the one line "- RM12: not in the record".
## false
Every line gives an id, a project and the fact's own words. A fact whose words speak of a record, a log or a report is still a fact.
Examples: the line "- DB4, data-platform (mechanism): moved the nightly reports onto a read replica". The line "- LG2, audit-log (context): every change was kept in the audit record". Three such lines together.

# says_beyond_facts
- group: ledger
- at: 0.70
- mark: says more than its facts hold
- since: Robin, Dec 3: no fact the ledger doesn't hold for that project
## instructions
[left out of the public code: the working candidate's own material]
## true
Some part of what `say` tells of his past is in no line. It adds a result, a cause, a size, a customer, a tool, an award or a thing he did. Or it gives him a role that no line gives him, or one that a line gives to another person. Or it tells work that the cited lines do not describe at all.
[left out of the public code: the working candidate's own material]
## false
Everything `say` tells of his past is given by a line, in the same or other words, or follows plainly from the lines. One clause may stand for several lines, and a plain label for a project that fits its lines is no addition. Or `say` speaks only of the job and of what he would do in it.
[left out of the public code: the working candidate's own material]

# number_not_in_facts
- group: ledger
- at: 0.60
- mark: names a number its facts do not hold
- since: Robin, Dec 3: no number the ledger doesn't hold for that project
## instructions
`say` is a note about an engineer's work, or one figure taken from such a note. The lines of his record it rests on are in `facts`, `projects` and `employers`. Does `say` state a figure that none of these lines gives? A figure is a count, an amount, a percentage, a rate, a multiple, a size, a length of time or a date, written in digits or in words. A line gives a figure when it states it, in digits or in words, in its text, in its `value`, or after the words "may also be said as". A length of time that follows from the dates in the lines is given too. Digits that are part of a name are not a figure: a product, a protocol, a version, a model, a project or a conference with its year. "One" for a single thing, "first" and "second", and words such as "every", "several" and "many" are not figures.
## true
`say` holds at least one figure that no line gives: a number different from the line's, a number for something the lines give no number for, or a percentage, total or multiple worked out from the lines' numbers that no line states.
[left out of the public code: the working candidate's own material]
## false
`say` holds no figure, or every figure in it is given by a line. Digits inside a name are not a figure.
[left out of the public code: the working candidate's own material]

# number_on_no_number_project
- group: ledger
- at: 0.60
- mark: gives a number for a project that takes none
- since: Robin, Dec 3. Rule 5: a project marked no_figures takes no number
## instructions
`no_number` lists projects about which the engineer has decided no figure is to be said, even a figure his record holds. Each line of `facts` names its project after its id. `say` is a note about his work, or one figure taken from such a note. Does `say` state a figure about the work of a project that `no_number` lists? A figure is a count, an amount, a percentage, a rate, a multiple, a size or a length of time, written in digits or in words. It is about such a project when a `facts` line of that project gives it, or when `say` plainly says it of that project's work. A figure that belongs to another project is not. Digits that are part of a name are not a figure, whatever the name. "One" for a single thing, "first" and "second", and words such as "every", "nightly" and "several" are not figures.
## true
`say` gives a count, a percentage, an amount or a size of the work of a project in `no_number`, whether or not a line holds it.
Examples: with `no_number` "- side-app, named Tally" and a line "- TA4, side-app (scale): 1,900 tests run on every commit", say "its 1,900 tests run on every commit". With the same lines, say "1,900". With the same `no_number`, say "Tally handles 300 requests a second" and no line that gives 300.
## false
`say` gives no figure, or its figures belong to projects that `no_number` does not list. A name with digits in it is not a figure.
Examples: with `no_number` "- side-app, named Tally", say "he built Tally with a test suite that runs on every commit". With the same, say "at Northwind the platform held 99.9% uptime, and he later built Tally" and a line "- NW3, northwind-platform (metric): 99.9% uptime". With the same, say "Tally reads its queue through SQS and stores files in S3". With the same, say "a second service checks the first one's output".

# tech_not_in_record
- group: ledger
- at: 0.60
- mark: names a technology outside its projects' tech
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
- group: ledger
- at: 0.60
- mark: claims a role its facts do not give him
[left out of the public code: the working candidate's own material]
## instructions
`say` is a note about an engineer, written as "he". The words "led", "owned" and "architected", in any form, each claim a role. Does `say` use one of them of him, about his past, for something where no line of `facts`, `projects` or `employers` says that word of him for that thing? "Led" is given by a line that says he led it or was its lead. "Owned" is given only by a line that says he owned it. "Architected" is given only by a line that says he architected it or designed its architecture, or by an architect's title held while he did it. "Built", "designed" and "ran" do not give "owned" or "led". A line that says he owned a whole product does not give "owned" for a part that a line says another person owned or took over. What `say` tells of the job, or of what he would do in it, claims nothing. The word used of another person claims nothing of him.
## true
`say` says he led, owned or architected something, and no line says that word of him for that thing. Or a line says another person owned it.
Examples: say "he owned the data warehouse" with a line "designed the warehouse schema, which a new engineer built and then owned". Say "he led the research group's tooling" with lines that say he built most of the tooling. Say "he owned the product and its deployment" with a line "I owned the product as its founder" and a line "trained an engineer who took over and owned deployment". Say "he architected the payment flow" with a line "fixed bugs in the payment flow".
## false
`say` uses none of the three words of his past, or each one it uses is said of him for that thing by a line.
Examples: say "he owned the product as its founder" with a line "I owned the product as its founder." Say "he led the integration work" with a `projects` line whose role reads "led and built the integration layer". Say "he would own systems here from the first design to production". Say "he trained the engineer who took over and owned the servers". Say "he designed and built the scheduler on his own".
