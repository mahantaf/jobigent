<!--
jev_requirements.md: the requirement question as a decision (architecture.md 3, Decisions, and 2.6,
Calibration: the jev engine; issue 233). Sent by llm.decide to Jev, never by llm.call. One call per
page: the state is the page's items keyed in print order, as the typed review reads them, and each asked
requirement is one choice question. The instructions section is filled per question ({item}, {section});
each section after it is one option, its text the criteria sent for it, in this order.

The options and their criteria are review_requirements.md's three answers with the close-call rules of
Robin's codebook (config/review-codebook.md) folded in. Jev writes no text and gives no quote, so code
can't correct an answer as it corrects the typed review's: the criteria carry the whole rule.
-->
## instructions
[left out of the public code: the working candidate's own material]
## shown
[left out of the public code: the working candidate's own material]
## missing
The thing is not on the page at all: no bullet shows it and nothing names it. A bullet about nearby work that is not the thing asked, with nothing naming the thing itself, is missing; so is a requirement with two parts joined by "and" when one part is nowhere on the page.
