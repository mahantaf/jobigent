<!--
jev_topic.md: which piece of the applicant's work is closest to one section of a job posting (architecture.md 2.6,
The form questions: the topic. 3, Decisions. Robin, Nov 25, 6:55 PM, and Nov 27 on the order of precedence). Sent
by llm.decide to Jev, never by llm.call. One call per section read, at most three per choice.

The state is {title, section, text, question}: the job's title, which section of the posting `text` is
(responsibilities, about_role or qualifications, as jev_sections.md labelled it, or posting when it has no
sections), that section's text cut to 2,500 characters, and the question's label with its help text ("Cover
letter" for a letter).

One question, `topic`. Each section after the instructions is one option, named as config/topics.yaml names its
topic with underscores, its text the criteria sent for it, in this order. The options are every topic of the
file. A test holds the two lists equal, and a new topic needs its option written here by Fable.

Python reads the probability of each option, keeps the candidates the question's kind allows, and applies the
order of precedence: responsibilities first, then about_role, then qualifications. A section decides when its
first candidate is at 0.50 or above and leads by 0.15. Otherwise the candidates within 0.15 of the first go on
to the next section. The full rule is in the design, section 3.3.
-->
## instructions
The state is one job: its `title`, one part of its posting (`text`, and `section` says which part it is), and a `question` its application form asks. An applicant will answer with one piece of his own past work. Choose the piece whose kind of work is closest to what `text` says. Judge only by `text`. Judge by the work it describes, not by the company's industry.
## example_1
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_2
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_3
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_4
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_5
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_6
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_7
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_8
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_9
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_10
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_11
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_12
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_13
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_14
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_15
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_16
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_17
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_18
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_19
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_20
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_21
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
