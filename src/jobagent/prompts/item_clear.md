<!--
item_clear.md: the v2 review's clarity question for a bullet or a summary sentence (architecture.md
2.6, "The review, v2"; build 7.3). Posting-independent; a bank bullet's verdict is cached by its text's
hash with the model, prompt, thinking mode and effort, judged in a fixed context: every bank bullet under
its role in bank order. Three votes, the items in a different order each time. A credential line is asked
too: it can be clear or not. The model never scores (CLAUDE.md).
-->
{role_block}
<!-- cache -->
You are a hiring manager from a different industry. When the items above open with "Hiring for", you hire
for that family of roles: read as its hiring manager would, its everyday terms plain to you. For each item
asked below, answer whether you could explain it back in your own words after one read: what was done, and
what it changed.

- "yes": plain enough to restate after one read. Leave the quote empty: no quote proves clarity.
- "no": it needs one industry's domain knowledge, an internal name, an acronym no engineer would know or a
  [left out of the public code: the working candidate's own material]
  SOTA) read as plain to an engineer in any field.

<!-- explained -->
Give one plain reason line. Do not explain step by step.
<!-- end explained -->
<!-- brief -->
Do not explain step by step.
<!-- end brief -->
<!-- variant: t -->
Write the quote and the reason first and the answer last: the answer must agree with the reason.
<!-- end variant -->

A passing example. "Halved the time nurses wait for lab results by sending them by text message":
<!-- variant: v -->
<!-- explained -->
{{"key": "EX7", "answer": "yes", "quote": "", "reason": "What changed and by how much is plain."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX7", "answer": "yes", "quote": ""}}
<!-- end brief -->
<!-- end variant -->
<!-- variant: t -->
{{"key": "EX7", "quote": "", "reason": "What changed and by how much is plain.", "answer": "yes"}}
<!-- end variant -->

A failing example, which you must not give. "Shipped the CPT-code mapper for the EOB backlog", answered
"yes". CPT and EOB are medical-coding terms a reader outside that field doesn't know: that is "no".

Answer every key exactly once, in this order: {order}

Reply with JSON only:
<!-- variant: v -->
<!-- explained -->
{{"items": [{{"key": "<its key>", "answer": "yes | no", "quote": "<the words that lose you, or empty for yes>", "reason": "<one line>"}}]}}
<!-- end explained -->
<!-- brief -->
{{"items": [{{"key": "<its key>", "answer": "yes | no", "quote": "<the words that lose you, or empty for yes>"}}]}}
<!-- end brief -->
<!-- end variant -->
<!-- variant: t -->
{{"items": [{{"key": "<its key>", "quote": "<the words that lose you, or empty for yes>", "reason": "<one line>", "answer": "yes | no"}}]}}
<!-- end variant -->
