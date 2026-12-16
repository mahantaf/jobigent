<!--
requirement_core_check.md: requirement extraction's escalation for core (architecture.md 2.6, "Requirement
extraction"; build 7.5). One call per posting, on the escalation model, for every item whose three core votes split.
It sees each vote and its reason; its closed answer decides. One hop: it never asks back.
-->
The posting:

{posting}
<!-- cache -->
Three readers disagreed on whether each qualification below is core to this job. First read the whole posting: its
title, what the role is about, its responsibilities and its other requirements, so you judge each item's weight
against them, never from where the item sits in the list. Then ask: "Would someone be unable to do this job without
this qualification?" Yes means core; anything else means not core. Words like "strong", "deep", "hands-on" or "expert"
in a requirement are a hint toward core; the question decides. A specific programming language, framework or tool is core only when the job is built around it, such as a
systems role that says "we use Go"; one named among others, or one a team uses alongside others, is not core:
an experienced engineer picks up another language in weeks.
This rule holds even when the item says "strong", "deep", "hands-on" or "expert": a language, framework or tool is core only when the job is built around it. An item marked [preferred] is never core. Decide each
one. Your answer is final.

The qualifications, each with the three votes and reasons:

{cases}

Answer every key exactly once, in this order: {order}

Reply with JSON only:
{{"items": [{{"key": "<item key>", "core": true | false, "core_reason": "<one line>"}}]}}
