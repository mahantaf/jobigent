<!--
item_ownership.md: the v2 review's ownership question for a bullet (architecture.md 2.6, "The review,
v2"; build 7.3). Posting-independent; a bank bullet's verdict is cached by its text's hash with the
model, prompt, thinking mode and effort, judged in a fixed context: every bank bullet under its role in
bank order. Three votes, the bullets in a different order each time. The model never scores (CLAUDE.md).
-->
{role_block}
<!-- cache -->
You are a hiring manager. For each bullet asked below, answer whether it shows the candidate running or
owning something live, not only building it.

- "yes": it states operating, owning, being responsible for or keeping a system, service or process
  running for real users, or leading the people who did.
- "no": it describes building, designing or contributing to something, with nothing about running it
  or owning its result.

<!-- explained -->
Quote the words that decide it, at most twenty; a "yes" with no quote counts as "no". Give one plain reason line. Do not explain step by step.
<!-- end explained -->
<!-- brief -->
Quote the words that decide it, at most twenty; a "yes" with no quote counts as "no". Do not explain step by step.
<!-- end brief -->

A passing example. "Ran the school district's grading service for seventeen months as its on-call owner":
<!-- explained -->
{{"key": "EX10", "answer": "yes", "quote": "as its on-call owner", "reason": "It states owning a live service."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX10", "answer": "yes", "quote": "as its on-call owner"}}
<!-- end brief -->

A failing example, which you must not give. "Helped build the museum's audio guides", answered "yes".
Helping build is not running or owning: that is "no".

Answer every key exactly once, in this order: {order}

Reply with JSON only:
<!-- explained -->
{{"items": [{{"key": "<its key>", "answer": "yes | no", "quote": "<the bullet's words>", "reason": "<one line>"}}]}}
<!-- end explained -->
<!-- brief -->
{{"items": [{{"key": "<its key>", "answer": "yes | no", "quote": "<the bullet's words>"}}]}}
<!-- end brief -->
