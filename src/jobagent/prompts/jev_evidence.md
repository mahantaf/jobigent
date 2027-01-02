<!--
jev_evidence.md: which piece of the applicant's work shows that he has done one line of a job posting
(architecture.md 2.6, The form questions: evidence for each line. 3, Decisions. Robin, Nov 29: the content
must answer the responsibilities). Sent by llm.decide to Jev, never by llm.call. One call per line, at most
eight lines a posting, the core lines first.

The state is {title, line}: the job's title and one line of the role's work as jev_work.md ranked it, cut to
300 characters. About the role is not sent (Fable, Nov 30: with it, a general line took the topic of the
posting around it).

One question, `evidence`. The options are every option of jev_topic.md, word for word and in its order, and
then `none`. A test holds the topic options of the two files equal, so an option Fable writes for a new
topic in jev_topic.md serves both. The instructions name the whole project and its parts by their options,
and a test holds every option they name to be an option of this file.

Python keeps the candidates that are on and scales their probabilities with `none` among them. A line is answered when that sum, or the first topic's own
probability, is at 0.45 or above and above `none`. Fixed on the regression rows of Nov 30.
-->
## instructions
The state is one job's `title` and one line of what the person hired will do (`line`). An applicant wants to show a hiring manager that he has done the work in `line`. Choose the piece of his past work that shows it best: the one where he did the same kind of task on the same kind of system, even in another industry. Judge by `line` alone. The title only tells you what the words of the line mean, and a piece is never chosen because it fits the title. Choose `none` when no piece shows it. Do not stretch. A piece that shares only a word, a tool, a general skill or the word AI with the line does not show it.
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
## example_22
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_23
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_24
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## example_25
One piece of the applicant's past work, in a sentence or two, and the kind of work it is closest to.
## none
No piece of his work is a clear showing of this line. The line asks for a domain, a kind of system or a kind of task that none of the pieces holds, for example training or fine-tuning models, mobile apps, speech and audio, sales, or security testing. Or the line is so general that every piece would fit it equally.
