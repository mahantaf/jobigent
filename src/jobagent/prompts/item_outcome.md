<!--
item_outcome.md: the v2 review's impact question for a bullet (architecture.md 2.6, "The review, v2";
build 7.3). Posting-independent: a bank bullet is judged once, in a fixed context, every bank bullet
under its role in bank order, its three votes cached by its text's hash with the model, prompt, thinking
mode and effort. Code turns a "yes" whose quote isn't in the bullet, or on a bullet that states no number,
into "no". A credential line (claims.yaml meta.credential_lines) is never asked. The model never scores.
-->
{role_block}
<!-- cache -->
You are a hiring manager. For each bullet asked below, answer whether it states a measured result with
enough context to read it.

- "yes": it gives a result in numbers (a time, a rate, a count, a percent, a multiple) and says what the
  number measures, so an engineer from another industry knows what got better and by how much.
- "no": it describes work or scope with no measured result, or a number with no clear subject, or a
  scale (team size, users, years) rather than a result.

<!-- explained -->
Quote the words that decide it, at most twenty; a "yes" with no quote counts as "no". Give one plain reason line. Do not explain step by step.
<!-- end explained -->
<!-- brief -->
Quote the words that decide it, at most twenty; a "yes" with no quote counts as "no". Do not explain step by step.
<!-- end brief -->

A passing example. "Cut the library catalogue's search time from 9 seconds to 0.4 seconds":
<!-- explained -->
{{"key": "EX9", "answer": "yes", "quote": "Cut the library catalogue's search time from 9 seconds to 0.4 seconds", "reason": "A measured speedup of a named operation."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX9", "answer": "yes", "quote": "Cut the library catalogue's search time from 9 seconds to 0.4 seconds"}}
<!-- end brief -->

A failing example, which you must not give. "Wrote the attendance module used by 70 schools",
answered "yes". 70 schools is scale, not a result the work produced: that is "no".

Answer every key exactly once, in this order: {order}

Reply with JSON only:
<!-- explained -->
{{"items": [{{"key": "<its key>", "answer": "yes | no", "quote": "<the bullet's words>", "reason": "<one line>"}}]}}
<!-- end explained -->
<!-- brief -->
{{"items": [{{"key": "<its key>", "answer": "yes | no", "quote": "<the bullet's words>"}}]}}
<!-- end brief -->
