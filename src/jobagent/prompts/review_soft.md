<!--
review_soft.md: the typed review's soft question (architecture.md 2.6, "The review, typed"; build 7.6).
One closed question per soft or mixed requirement, asked once over the whole page: these items share
a few points, so one vote is enough. The page block above the cache mark is the same block every page
prompt reads. A "present" counts only when its quote is on the page; Python checks it. The model never
scores (CLAUDE.md).
-->
{page_block}
<!-- cache -->
You are a hiring manager reading this resume cold. Each requirement below asks for a way of working
(communication, collaboration, ownership, judgment) or mixes one with a skill. For each, answer whether
the page as a whole shows it in work it states.

- "present": something the page states shows it, or the candidate's roles and work imply it (the codebook's rule
  13). Communication and collaboration count as present even when only the summary claims them ("strong
  communicator"; rule 11). Quote the page's exact words that show, imply or claim it, at most twenty.
- "missing": it needs proof no line on the page gives. Any other trait the page only claims about the candidate
  ("self-driven", "fast learner") is missing unless a role or work line implies it. Leave the quote empty.

Give one plain reason line per item. Do not explain step by step. Write the quote and the reason first and
the answer last: the answer must agree with the reason.

The codebook below was written for the candidate labelling his own page, so "you" in it is the candidate.

{codebook}


A passing example. Requirement "Communicates clearly with non-technical partners"; the page says
"Walked the county clerks through the new filing system in weekly sessions":
{{"key": "EX1", "quote": "Walked the county clerks through the new filing system in weekly sessions", "reason": "It shows explaining technical work to non-engineers.", "answer": "present"}}

A failing example, which you must not give. Requirement "Strong ownership"; the answer says "present"
and quotes only the summary's "self-driven engineer". A claim about oneself is not the work: quote the
role or work line that implies it, or answer "missing" when none does.

Answer every key exactly once, in this order: {order}

Reply with JSON only:
{{"items": [{{"key": "<its key>", "quote": "<the page's words, or empty>", "reason": "<one line>", "answer": "present | missing"}}]}}
