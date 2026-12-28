<!--
requirement_items.md: requirement extraction's item question (architecture.md 2.6, "Requirement extraction";
build 7.5). Each extracted item's type and whether it is core: Robin's test (Nov 8), whether someone would be unable
to do this job without it, read from the whole posting, never the list's order, which is shuffled per call. Build 7.6 adds the closed answers code needs for
years, education and knockouts, each checked in the item's own words. Core is asked once by default, three times
with policy.requirement_core_votes 3, a split escalated to requirement_core_check. The model never scores.
Every example company is invented. Issue 38 (Robin, Nov 12) adds the kind rule to "soft", in the terms triage.md
and posting_requirements.md use (architecture.md 2.4, 3).
Issue 2024 (Robin, Dec 28): no cache mark, since no call read what this one wrote; the text sent is unchanged.
-->
The posting:

{posting}
Below are the qualifications this posting asks for. For each, answer its type and whether it is core to this job.

Types:
- "technical": a skill, tool, language or technology.
- "years": a number of years of experience.
- "education": a degree, a field of study or a course.
- "soft": a way of working with people or with oneself, such as communication or ownership. The kind rule:
  communication and collaboration aside, an item is "soft" only when it names no skill, technology, kind of work or
  output; a disposition alone, such as "high agency" or "want to grow with a small team", is soft. Work wrapped in an
  attitude is not soft. An item naming technical work, such as evals, guardrails, reliability, correctness, agents,
  shipping code, or owning work from the backend to the interface, is "technical", whatever wraps it ("are excited
  to", "care about", "want to"): "Care deeply about test coverage and rollback plans" is technical.
- "mixed": soft and hard together, such as leading a team of engineers or explaining technical work to customers.
  A technical skill worded with a trait word is technical, not mixed: "Sharp instincts for tracing slow database
  queries" is technical.
- "domain": knowledge of an industry or a field.
- "scale": the size or kind of environment, such as high traffic, large data or a regulated setting.
- "track_record": publications, awards, open source work or certifications.
- "logistics": work authorization, a clearance, or a work condition such as joining an on-call rotation; never
  scored. "Comfortable taking a turn on the weekend pager rotation" is logistics.
- "mission": sharing the company's values or mission.

Core. First read the whole posting: its title, what the role is about, its responsibilities and its other
requirements, so you judge each item's weight against them, never from where the item sits in the list. Then ask:
"Would someone be unable to do this job without this qualification?" Yes means core, "true"; anything else means not
core, "false". Words like "strong", "deep", "hands-on" or "expert" in a requirement are a hint toward core; the
question decides. A specific programming language, framework or tool is core only when the job is built around it, such as a
systems role that says "we use Go"; one named among others, or one a team uses alongside others, is not core:
an experienced engineer picks up another language in weeks.
This rule holds even when the item says "strong", "deep", "hands-on" or "expert": a language, framework or tool is core only when the job is built around it. Only required items can be core: an item marked [preferred] is never core. Give the one-line reason
first and the core answer after it: the answer must agree with the reason.
[left out of the public code: the working candidate's own material]
Kubernetes, the item "Kubernetes and Go" is core for Go: the job is built around Go, and its core reason names Go.

Then, for every item, these closed answers, each read from the item's own words:
- "hard_minimum": true only when the posting states this item as a hard minimum a candidate must meet to be
  considered ("must have", "minimum", "required", "at least"); quote those words of the item in "minimum_quote", or
  leave it empty when false. A plain list line under a requirements heading is not a hard minimum by itself.
- "years_skill": for a years item, the item's own words naming the skill or field the years are in ("Python",
  "distributed systems"); empty when the years are general experience or the item is no years item.
- "experience_kind": for a years item, "industry" when its own words ask for industry, professional, commercial or
  production work experience, "research" when they ask for research experience, else "any". Quote those words in
  "experience_quote" for industry or research; leave it empty for "any".
- "preferred_years": for a years item that states a higher number as preferred beside its minimum ("3+ years, 5+
  preferred"), that higher number; else 0.
- "degree_floor": for an education item, the lowest degree it accepts: "bachelor", "master" or "phd"; else "none".
  Quote the item's words naming that degree in "degree_quote"; leave it empty for "none".
- "in_progress_ok": for an education item, true when the item accepts a degree still in progress; else false. Quote
  the item's words that accept it in "in_progress_quote"; leave it empty when false.
- "floor_kind": "clearance" for a security clearance the item requires; else "none". Quote the item's words naming
  the clearance in "clearance_quote"; leave it empty for "none".

Every quote is the item's own words, exactly as written. An answer whose words aren't in the item is dropped. The
floor is the lowest degree the item accepts, never a degree it only prefers, and its quote sits in the same clause as
the minimum's words; an in-progress quote is the words that accept a degree in progress, beyond the degree's name.

An example from an invented posting, Ferncliff Robotics: "Master's degree in robotics or a related field, or a PhD in
progress" gives:
{{"key": "EX1", "type": "education", "core_reason": "Someone could do this job without the degree.", "core": false, "hard_minimum": false, "minimum_quote": "", "years_skill": "", "preferred_years": 0, "degree_floor": "master", "degree_quote": "Master's degree", "in_progress_ok": true, "in_progress_quote": "a PhD in progress", "floor_kind": "none", "clearance_quote": ""}}

Another, Gullwing Analytics: "Bachelor's degree required; PhD preferred" gives the lowest degree it accepts, bachelor:
{{"key": "EX2", "type": "education", "core_reason": "Someone could do this job without a bachelor's degree.", "core": false, "hard_minimum": true, "minimum_quote": "Bachelor's degree required", "years_skill": "", "preferred_years": 0, "degree_floor": "bachelor", "degree_quote": "Bachelor's degree", "in_progress_ok": false, "in_progress_quote": "", "floor_kind": "none", "clearance_quote": ""}}

The qualifications:

{items}

Answer every key exactly once, in this order: {order}

Reply with JSON only:
{{"items": [{{"key": "<item key>", "type": "<one type>", "core_reason": "<one line>", "core": true | false, "hard_minimum": false, "minimum_quote": "", "years_skill": "", "preferred_years": 0, "experience_kind": "any", "experience_quote": "", "degree_floor": "none", "degree_quote": "", "in_progress_ok": false, "in_progress_quote": "", "floor_kind": "none", "clearance_quote": ""}}]}}
