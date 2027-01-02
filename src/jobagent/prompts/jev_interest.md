<!--
jev_interest.md: which of the applicant's stated interests is closest to one section of a job posting
(architecture.md 2.6, The form questions: the opening. 3, Decisions. Robin, Nov 27, on the order of precedence).
Sent by llm.decide to Jev, never by llm.call. One call per section read, at most three per choice.

The state is {title, section, text}: the job's title, which section of the posting `text` is (responsibilities,
about_role or qualifications, or posting when it has no sections), and that section's text cut to 2,500
characters.

One question, `interest`. Each section after the instructions is one option, named as config/topics.yaml names
its interest with underscores, its text the criteria sent for it, in this order. A test holds the two lists
equal, and a new interest needs its option written here by Fable.

Python applies the order of precedence of the design's section 3.3 to the probabilities.
-->
## instructions
The state is one job: its `title` and one part of its posting (`text`, and `section` says which part it is). An applicant has a few reasons, stated in his own words, for wanting certain kinds of work. Choose the reason that the work in `text` would satisfy best. Judge only by `text`, and by the work it describes, not by the company's industry.
## example_1
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_2
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_3
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_4
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_5
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_6
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_7
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_8
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_9
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_10
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_11
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_12
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_13
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_14
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_15
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_16
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_17
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_18
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_19
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_20
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_21
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_22
One reason the applicant gives for wanting a kind of work, and the work it fits.
## example_23
One reason the applicant gives for wanting a kind of work, and the work it fits.
