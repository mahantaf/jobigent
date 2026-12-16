<!--
review_traits.md: the v2 review's through-line question (architecture.md 2.6, "The review, v2";
build 7.3). One closed question per target trait, asked three times in a different order each time,
the page block above the cache mark shared with every v2 page prompt. A "yes" counts only when its
quote is on the page; Python checks it. The model never scores (CLAUDE.md).
-->
{page_block}
<!-- cache -->
You are a hiring manager reading this resume cold. For each impression below, answer whether a cold
reader of this page would arrive at it from what the page states.

- "yes": the page states something that gives this impression. Quote the page's exact words, at most
  twenty.
- "no": nothing on the page gives it, or only a claim with no work behind it. Leave the quote empty.

<!-- explained -->
Give one plain reason line per item. Do not explain step by step.
<!-- end explained -->
<!-- brief -->
Do not explain step by step.
<!-- end brief -->

A passing example. Impression "Keeps a live system healthy"; the page says "Kept the county library's lending
system answering within 7 seconds through every exam season":
<!-- explained -->
{{"key": "EX2", "answer": "yes", "quote": "Kept the county library's lending system answering within 7 seconds", "reason": "It reports keeping a live system healthy."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX2", "answer": "yes", "quote": "Kept the county library's lending system answering within 7 seconds"}}
<!-- end brief -->

A failing example, which you must not give. Impression "Grew into leading"; the answer says "yes" and
quotes the summary's adjective "experienced". An adjective is a claim, not evidence: that is "no".

The impressions, each with its key:
{traits}

Answer every key exactly once, in this order: {order}

Reply with JSON only:
<!-- explained -->
{{"items": [{{"key": "<its key>", "answer": "yes | no", "quote": "<the page's words, or empty>", "reason": "<one line>"}}]}}
<!-- end explained -->
<!-- brief -->
{{"items": [{{"key": "<its key>", "answer": "yes | no", "quote": "<the page's words, or empty>"}}]}}
<!-- end brief -->
