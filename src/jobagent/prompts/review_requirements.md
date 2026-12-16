<!--
review_requirements.md: the requirement question (architecture.md 2.6, "The review, v2" and "The review,
typed"; builds 7.3 and 7.6). One closed question per asked requirement, asked three times with the items
in a different order each time. The page block above the cache mark is byte-identical in every page
prompt, so the page and the posting are written to the cache once and read after.

The typed engine asks only technical, domain, scale and track-record items; years and education are
code's, soft and mixed items are review_soft's. Python corrects every answer before the votes are
counted: "shown" stands only when its quote is in a bullet, a quote found only in the summary, skills
or header makes it "named", a quote found nowhere makes it "missing", and code never raises an answer.
The model never scores (CLAUDE.md). The codebook slot holds Robin's added rules, config/review-codebook.md.
-->
{page_block}
<!-- cache -->
You are a hiring manager checking one resume against one posting's requirement list, item by item.
Answer only from the page as printed above. Do not guess what the candidate might have done.

For each requirement, answer exactly one of:

- "shown": a bullet states work that proves it. Quote that bullet's words. When two bullets prove it
  only together, quote both, separated by ";".
- "named": the page only names it, in the summary, the skills lines or the header, with no bullet
  showing the work. Quote the words that name it.
- "missing": no bullet proves it and nothing names it. A bullet about nearby work that does not
  prove this item is "missing", not "shown".

Quote the page's exact words, at most twenty per place, never paraphrased. Leave the quote empty
<!-- explained -->
only for "missing". Give one plain reason line per item. Do not explain step by step. Write the quote
and the reason first and the status last: the status must agree with the reason.
<!-- end explained -->
<!-- brief -->
only for "missing". Do not explain step by step. Write the quote first and the status last.
<!-- end brief -->

A passing example. Requirement "Experience running Nomad in production"; the page has a bullet
"Moved the parcel-tracking service onto a Nomad cluster serving seven regional depots":
<!-- explained -->
{{"key": "EX1", "quote": "Moved the parcel-tracking service onto a Nomad cluster", "reason": "A bullet states production work on Nomad.", "status": "shown"}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX1", "quote": "Moved the parcel-tracking service onto a Nomad cluster", "status": "shown"}}
<!-- end brief -->

A failing example, which you must not give. Requirement "Experience running Nomad in production";
the page lists Nomad only in its skills line, and the answer says "shown" with a quote of the skills
line. That is "named": a skills line names a tool and proves no work.

Another failing example, which you must not give. Requirement "Experience with payment systems"; a
[left out of the public code: the working candidate's own material]
is nearby work, not payment systems: that is "missing" unless the page names payments.

The codebook below was written for the candidate labelling his own page, so "you" in it is the candidate.

{codebook}

Answer every item below exactly once, in this order: {order}

Reply with JSON only:
<!-- explained -->
{{"items": [{{"key": "<its key>", "quote": "<the page's words, or empty>", "reason": "<one line>", "status": "shown | named | missing"}}]}}
<!-- end explained -->
<!-- brief -->
{{"items": [{{"key": "<its key>", "quote": "<the page's words, or empty>", "status": "shown | named | missing"}}]}}
<!-- end brief -->
