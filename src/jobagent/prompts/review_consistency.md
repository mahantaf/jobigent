<!--
review_consistency.md: the v2 review's whole-page question (architecture.md 2.6, "The review, v2";
build 7.3). Do any two printed items contradict or repeat each other? Asked three times, the items to
check in a different order each time; a pair counts only when most votes list it and its quote,
both places, is on the page. The checks in code already catch repeated numbers, dates and durations,
so this asks for what code can't read. A summary sentence repeats a bullet only by restating its numbers or
wording, never by naming its theme (Robin, Nov 7). The model never scores (CLAUDE.md).
-->
{page_block}
<!-- cache -->
You are a careful hiring manager reading this whole page. List every pair of printed items, by their
keys in "The page's items, keyed", that either:

- "contradict": the two can't both be true as written (a team size, a role, a scope or a claim of who
  did the work that disagrees), or
- "repeat": the two claim the same achievement in other words, so the page counts one thing twice.

A summary sentence (key S1, S2 and so on) and a bullet are a "repeat" only when the summary restates the
bullet's numbers or its wording. A summary sentence that only names a theme a bullet expands is not a
repeat: that is what a summary is for. Leave the tools a summary names alone; they are not judged here.

Do not list two items that only share a technology, an employer or a theme. Quote the words of both
<!-- explained -->
items, separated by ";", at most twenty per item. Give one plain reason line. An empty list is a fine
answer. Do not explain step by step.
<!-- end explained -->
<!-- brief -->
items, separated by ";", at most twenty per item. An empty list is a fine answer. Do not explain step
by step.
<!-- end brief -->
<!-- variant: t -->
Write the quote and the reason first and the kind last: the kind must agree with the reason.
<!-- end variant -->

A passing example. EX3 says "Directed nine volunteers building the choir's rehearsal schedule site" and EX4,
under the same role, says "as the only volunteer on the choir's rehearsal schedule site":
<!-- variant: v -->
<!-- explained -->
{{"keys": ["EX3", "EX4"], "kind": "contradict", "quote": "Directed nine volunteers building the choir's rehearsal schedule site; as the only volunteer on the choir's rehearsal schedule site", "reason": "One project can't have nine volunteers and one."}}
<!-- end explained -->
<!-- brief -->
{{"keys": ["EX3", "EX4"], "kind": "contradict", "quote": "Directed nine volunteers building the choir's rehearsal schedule site; as the only volunteer on the choir's rehearsal schedule site"}}
<!-- end brief -->
<!-- end variant -->
<!-- variant: t -->
{{"keys": ["EX3", "EX4"], "quote": "Directed nine volunteers building the choir's rehearsal schedule site; as the only volunteer on the choir's rehearsal schedule site", "reason": "One project can't have nine volunteers and one.", "kind": "contradict"}}
<!-- end variant -->

A failing example, which you must not give. EX5 says "Planted the orchard's north rows" and EX6 says
"Pruned the orchard's apple trees every spring", listed as "repeat". Sharing an orchard is not repeating an
achievement: different tasks in one place are different items.

A passing summary example. S1 says "Cut the choir's rehearsal sign-in from 20 minutes to 5" and EX7 says
"Cut rehearsal sign-in from 20 minutes to 5 with a shared sheet": the summary restates the bullet's numbers.
<!-- variant: v -->
<!-- explained -->
{{"keys": ["S1", "EX7"], "kind": "repeat", "quote": "Cut the choir's rehearsal sign-in from 20 minutes to 5; Cut rehearsal sign-in from 20 minutes to 5", "reason": "The summary repeats the bullet's result."}}
<!-- end explained -->
<!-- brief -->
{{"keys": ["S1", "EX7"], "kind": "repeat", "quote": "Cut the choir's rehearsal sign-in from 20 minutes to 5; Cut rehearsal sign-in from 20 minutes to 5"}}
<!-- end brief -->
<!-- end variant -->
<!-- variant: t -->
{{"keys": ["S1", "EX7"], "quote": "Cut the choir's rehearsal sign-in from 20 minutes to 5; Cut rehearsal sign-in from 20 minutes to 5", "reason": "The summary repeats the bullet's result.", "kind": "repeat"}}
<!-- end variant -->

A failing summary example, which you must not give. S2 says "Volunteer organizer for community music
groups" and EX7 is the bullet above, listed as "repeat". The summary names the theme the bullet expands;
it restates none of its numbers or words.

Read the items in this order: {order}

Reply with JSON only:
<!-- variant: v -->
<!-- explained -->
{{"pairs": [{{"keys": ["<one key>", "<the other key>"], "kind": "contradict | repeat", "quote": "<first item's words>; <second item's words>", "reason": "<one line>"}}]}}
<!-- end explained -->
<!-- brief -->
{{"pairs": [{{"keys": ["<one key>", "<the other key>"], "kind": "contradict | repeat", "quote": "<first item's words>; <second item's words>"}}]}}
<!-- end brief -->
<!-- end variant -->
<!-- variant: t -->
{{"pairs": [{{"keys": ["<one key>", "<the other key>"], "quote": "<first item's words>; <second item's words>", "reason": "<one line>", "kind": "contradict | repeat"}}]}}
<!-- end variant -->
