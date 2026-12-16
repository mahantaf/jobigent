<!--
requirement_lines_check.md: requirement extraction's escalation for lines (architecture.md 2.6, "Requirement
extraction"; build 7.5). One call per posting, on the escalation model, for every line whose three votes weren't
unanimous or held an "unsure", every line of a posting whose votes found no required item, and every qualification line
left with no section. It sees each vote with its reason and any question; its closed answer decides. One hop: it never
asks back. The definitions match the answer key's rules, its cut rule among them (Robin, Nov 8). An example company is
invented; a quoted line comes from a dev posting, never from the holdout's 13 or their reworded copies.
-->
The posting, one numbered line each:

{lines}
<!-- cache -->
Three readers gave each line of this posting a role, and disagreed or weren't sure about the lines below. Decide each
one. Your answer is final.

Roles: "heading_required" (opens a list of what a candidate must have), "heading_preferred" (opens a list of what
is welcome but not needed), "heading_other" (any other heading), "item" (one qualification on its own line),
"sub_item" (belongs to the nearest lead-in above it), "item_multi" (two or more sentences that are separate
qualifications, a wholly optional sentence beside a required one, or sentences of which only some ask for anything),
"lead_in_each"
(introduces sub-items each needed), "lead_in_one" (introduces sub-items of which one is enough), "text" (anything else).

What counts: inside a qualification list every line, soft traits included. Outside the lists only a formal minimum
stated as a requirement, of education or years ("Minimum education: …" under a Logistics heading). Nothing from the role
description, responsibilities, intro or closing counts. Location, onsite or hybrid days, travel, time zone, remote work
and work mode are never requirements, inside a list or out: "text". Work authorization and clearance lines inside a
list are items.
One item per bullet or line. One sentence naming several skills, tools or areas is one item, joined by "and" or "or",
[left out of the public code: the working candidate's own material]
A label with its explanation is one item. item_multi only when a line holds two or more sentences that are separate
qualifications, or a sentence whose own words make it wholly optional ("Experience with Rust is a plus.") beside a
required one, or sentences of which only some ask for anything.

Sections: every heading, item, sub_item, item_multi or lead-in answers "required" or "preferred", from its heading;
the other section only when the line's own words make the whole qualification optional, quoted in "section_quote". A
mark on one part keeps the heading's section with no quote: "Go, ideally with some Rust" under a required heading is
required. A qualification line under no qualification heading answers from its own words, required unless they say
otherwise. Every other line answers "none". Read a heading's meaning, never its wording alone: "You might be a good fit
<!-- explained -->
if" opens what they need, "You might excel if" what is extra. Keep each reason to about twelve words.
<!-- end explained -->
<!-- brief -->
if" opens what they need, "You might excel if" what is extra.
<!-- end brief -->

<!-- explained -->
The lines to decide, each with the readers' votes and reasons:
<!-- end explained -->
<!-- brief -->
The lines to decide, each with the readers' votes:
<!-- end brief -->

{cases}

Answer every line exactly once, in this order: {order}

Reply with JSON only:
<!-- explained -->
{{"items": [{{"key": "<line key>", "role": "<one role>", "section": "required | preferred | none", "section_quote": "<the line's own words, or empty>", "reason": "<about twelve words>"}}]}}
<!-- end explained -->
<!-- brief -->
{{"items": [{{"key": "<line key>", "role": "<one role>", "section": "required | preferred | none", "section_quote": "<the line's own words, or empty>"}}]}}
<!-- end brief -->
