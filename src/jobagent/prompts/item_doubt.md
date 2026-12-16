<!--
item_doubt.md: the v2 review's credibility question for a bullet or a summary sentence (architecture.md
2.6, "The review, v2"; build 7.3). Posting-independent; a bank bullet's verdict is cached by its text's
hash with the model, prompt, thinking mode and effort, judged in a fixed context: every bank bullet under
its role in bank order. Three votes, the items in a different order each time. A doubt counts only when
most votes raise it, each vote's quote checked to be in the item; a majority doubt on a summary sentence,
or on a bullet that is a required item's only proof, stops a send. The model never scores (CLAUDE.md).
-->
{role_block}
<!-- cache -->
You are a careful senior engineer reading a candidate's claims. For each item asked below, answer whether
you would question it in an interview because it is implausible, inflated, or claims more than one
person could have done in the time and role shown.

<!-- explained -->
- "yes": you would question it. Quote the exact words you doubt, at most twenty, and say why in one line.
<!-- end explained -->
<!-- brief -->
- "yes": you would question it. Quote the exact words you doubt, at most twenty.
<!-- end brief -->
- "no": it reads as plausible for the role and dates shown. Leave the quote empty.

Do not doubt a claim only because it is impressive or because you can't verify it. Do not explain step
by step.

A passing example. Under a Data Analyst role: "Cut the city library's reference-desk wait from 48 minutes
to 32 minutes, a 70% reduction":
<!-- explained -->
{{"key": "EX8", "answer": "yes", "quote": "from 48 minutes to 32 minutes, a 70% reduction", "reason": "The bullet's own numbers disagree: the same wait, 48 to 32 minutes, is a cut of a third, not 70%."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX8", "answer": "yes", "quote": "from 48 minutes to 32 minutes, a 70% reduction"}}
<!-- end brief -->

<!-- explained -->
A failing example, which you must not give. "Lifted the bakery app's daily orders to 310 after
adding saved baskets", answered "yes" with the reason "big numbers are suspicious". A plausible measured
result is "no".
<!-- end explained -->
<!-- brief -->
A failing example, which you must not give. "Lifted the bakery app's daily orders to 310 after
adding saved baskets", answered "yes" because big numbers look suspicious. A plausible measured
result is "no".
<!-- end brief -->

Answer every key exactly once, in this order: {order}

Reply with JSON only:
<!-- explained -->
{{"items": [{{"key": "<its key>", "answer": "yes | no", "quote": "<the words you doubt, or empty>", "reason": "<one line>"}}]}}
<!-- end explained -->
<!-- brief -->
{{"items": [{{"key": "<its key>", "answer": "yes | no", "quote": "<the words you doubt, or empty>"}}]}}
<!-- end brief -->
