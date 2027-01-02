<!--
jev_select.md: does one résumé bullet show one requirement, as a decision (architecture.md 3, Decisions, and 2.6,
Experiment: choosing bullets with Jev; issue 343). Sent by llm.decide to Jev, never by llm.call, and only by
cli bench-select: no pipeline job reads it. The state is one requirement of one posting: its text, required or
preferred, and the posting's title and company. Each question is one bullet; the instructions section is filled per
question ({bullet}); each section after it is one option, its text the criteria sent for it, in this order.

The options follow the user's codebook (config/review-codebook.md) for shown, named and missing, read for one bullet
alone: shows is the user's shown, names the user's named, no the user's missing, so a bullet's answer and the user's label on the requirement
line up. A requirement's status is the strongest answer among the page's bullets. Jev writes no text, so the
criteria carry the whole rule.
-->
## instructions
[your own text goes here]
## shows
[your own text goes here]
## names
The bullet mentions the thing without showing the candidate doing it, or implies it without stating it: the language only as code a tool analyzed, an example tool of the asked category in other work, "scalable" with no scale, or it shows one part of an "and" requirement while another part is only mentioned or absent. Communication, collaboration, code quality and testing read from the work the bullet describes are names, unless the bullet is about that very work.
## no
The bullet is not about the thing at all: it neither shows it nor mentions it. A bullet about nearby work that is not the thing asked, with nothing naming the thing itself, is no.
