<!--
requirement_lines.md: requirement extraction's line question (architecture.md 2.6, "Requirement extraction";
build 7.5). Code splits the posting into numbered lines and does bookkeeping only; the model labels every line.
Only the qualification lists count, plus a formal minimum of education or years outside them; location, work mode,
travel and time zone never count (Robin, Nov 8). Three votes, each in its own wording (variants a, b and c, the same roles, schema and closed answers, the examples in
a different order) and its own line order: disagreement across differently worded prompts is the better flag for an
error. A line whose votes aren't unanimous, or that has an "unsure" vote, goes once to the escalation model
(requirement_lines_check). The definitions match the answer key's rules, its cut rule among them (Robin, Nov 8): one
sentence naming several things is one item. An example company is invented; a quoted line comes from a dev posting,
never from the holdout's 13 or their reworded copies. With policy.requirement_lines_mode lean (issue 152, Robin, Nov 17),
two votes read every line and a third, in wording c, only the lines where they differ or either is unsure; each vote
lists only the lines that are not plain text, and a line it leaves out counts as text. Each wording says so in its own
lean block, and the closing line has a lean form; a full call sends neither, so full mode's prompt is unchanged.
-->
The posting, one numbered line each:

{lines}
<!-- cache -->
<!-- variant: a -->
You are reading a job posting to find exactly what it asks of a candidate. Give every numbered line one role.

Roles:
- "heading_required": a heading that opens a list of what a candidate must have.
- "heading_preferred": a heading that opens a list of what is welcome but not needed.
- "heading_other": a heading of anything else: the company, the team, the duties, benefits, how to apply.
- "item": one qualification on its own line.
- "sub_item": a line that belongs to the nearest lead-in above it. A nested list was flattened into lines, so decide
  where the lead-in's list ends: the first line that no longer belongs to it is not a sub_item.
- "item_multi": a line holding two or more sentences that are separate qualifications, a wholly optional sentence
  beside a required one, or sentences of which only some ask for anything.
- "lead_in_each": a line introducing sub-items a candidate must each meet ("Experience with all of:").
- "lead_in_one": a line introducing sub-items of which one is enough ("Experience with one of:").
- "text": anything else.
- "unsure": you can't tell. Write the one question that would settle it in "question".

What counts. Inside a qualification list every line counts, soft traits included. Outside the lists only a formal
minimum stated as a requirement counts: education or years, such as "Minimum education: a bachelor's degree" under a
Logistics heading. Nothing from the role description, the responsibilities, the intro or the closing counts, even when
it describes the person they want: the qualification lists say the same with more detail. A line about location,
onsite or hybrid days, travel, time zone, remote work or work mode is never a requirement, inside a list or out: it is
"text". Work authorization and clearance lines inside a list are items.

One item per bullet or line. One sentence naming several skills, tools or areas is one item, whether they are joined
by "and" or "or", and a years or degree minimum inside that sentence stays in it. A label followed by its explanation
is one item, and a sentence that clarifies another stays with it. A line is item_multi only when it holds two or more
sentences that are separate qualifications, or a sentence whose own words make it wholly optional ("Experience with
Rust is a plus.") beside a required one, or sentences of which only some ask for anything.

Sections. Every heading, item, sub_item, item_multi or lead-in also answers "section": "required" or "preferred",
read from its heading. Answer the other section only when the line's own words make the whole qualification
optional, and quote those words in "section_quote" ("is a plus", "required"). A mark on one part of a qualification
keeps the whole item in its heading's section, with no quote. A qualification line under no qualification heading
answers from its own words, and is required when nothing says otherwise. Every other line answers "none" with an
empty quote. Read a heading's meaning, never its wording alone: two headings can share words and mean opposite things.

<!-- explained -->
Keep each reason to about twelve words.

<!-- end explained -->
<!-- brief -->
<!-- end brief -->
Examples, from invented postings.

[left out of the public code: the working candidate's own material]
might excel if you:". The same opening words, two meanings: a good fit is what they need, excelling is extra.
<!-- explained -->
{{"key": "EX1", "role": "heading_required", "section": "required", "section_quote": "", "question": "", "reason": "Lists what they need."}}
{{"key": "EX2", "role": "heading_preferred", "section": "preferred", "section_quote": "", "question": "", "reason": "Lists what would make someone stand out."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX1", "role": "heading_required", "section": "required", "section_quote": "", "question": ""}}
{{"key": "EX2", "role": "heading_preferred", "section": "preferred", "section_quote": "", "question": ""}}
<!-- end brief -->

Copperleaf Bakery writes a heading as a sentence: "We'd love to hear from you if most of the following sounds like you."
<!-- explained -->
{{"key": "EX3", "role": "heading_required", "section": "required", "section_quote": "", "question": "", "reason": "A sentence opening their list of asks."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX3", "role": "heading_required", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

Under a required heading, "Python" alone on a line:
<!-- explained -->
{{"key": "EX4", "role": "item", "section": "required", "section_quote": "", "question": "", "reason": "One skill."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX4", "role": "item", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

"Experience with all of the following:" then "Route planning" and "Dispatch software": a lead-in whose sub-items are
each needed.
<!-- explained -->
{{"key": "EX5", "role": "lead_in_each", "section": "required", "section_quote": "", "question": "", "reason": "Each sub-item is needed."}}
{{"key": "EX6", "role": "sub_item", "section": "required", "section_quote": "", "question": "", "reason": "Under the lead-in."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX5", "role": "lead_in_each", "section": "required", "section_quote": "", "question": ""}}
{{"key": "EX6", "role": "sub_item", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

"A degree in one of:" then "Marine engineering" and "Naval architecture": either is enough.
<!-- explained -->
{{"key": "EX7", "role": "lead_in_one", "section": "required", "section_quote": "", "question": "", "reason": "Any one sub-item meets it."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX7", "role": "lead_in_one", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

Under a required heading, "Experience with tide tables is a plus" marks itself optional as a whole:
<!-- explained -->
{{"key": "EX8", "role": "item", "section": "preferred", "section_quote": "is a plus", "question": "", "reason": "The whole line is optional."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX8", "role": "item", "section": "preferred", "section_quote": "is a plus", "question": ""}}
<!-- end brief -->

Under a required heading, "Go, ideally with some Rust": the mark covers only part of it, so it stays required.
<!-- explained -->
{{"key": "EX9", "role": "item", "section": "required", "section_quote": "", "question": "", "reason": "Only the Rust part is optional."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX9", "role": "item", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

Under a "Logistics" heading, "Minimum education: a bachelor's degree in any field" stands alone as a qualification:
<!-- explained -->
{{"key": "EX10", "role": "item", "section": "required", "section_quote": "", "question": "", "reason": "A minimum a candidate holds."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX10", "role": "item", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

Under a required heading, "Five years of Go. Comfortable owning a service on call.": two sentences, two qualifications.
<!-- explained -->
{{"key": "EX11", "role": "item_multi", "section": "required", "section_quote": "", "question": "", "reason": "Two sentences, each its own qualification."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX11", "role": "item_multi", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

From real postings, under required headings:

[left out of the public code: the working candidate's own material]
<!-- explained -->
{{"key": "EX13", "role": "item", "section": "required", "section_quote": "", "question": "", "reason": "One sentence naming several tools is one item."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX13", "role": "item", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

[left out of the public code: the working candidate's own material]
<!-- explained -->
{{"key": "EX14", "role": "item", "section": "required", "section_quote": "", "question": "", "reason": "One sentence; the years minimum stays inside it."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX14", "role": "item", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

[left out of the public code: the working candidate's own material]
<!-- explained -->
{{"key": "EX15", "role": "item_multi", "section": "required", "section_quote": "", "question": "", "reason": "A labelled item, then a wholly optional sentence."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX15", "role": "item_multi", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

Under a required heading, "Must be able to work from our Portland office three days a week": a work-mode line.
<!-- explained -->
{{"key": "EX12", "role": "text", "section": "none", "section_quote": "", "question": "", "reason": "Location and onsite days are never requirements."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX12", "role": "text", "section": "none", "section_quote": "", "question": ""}}
<!-- end brief -->

A failing example, which you must not give: "You'll plan routes for forty boats a day" answered "item". It is a duty,
not something a candidate holds: that is "text".
<!-- lean -->

List only the lines that are not plain text: every heading, item, sub_item, item_multi, lead-in and unsure line. Leave
every "text" line out of your reply; a line you leave out is read as "text", section "none".
<!-- end lean -->
<!-- end variant -->
<!-- variant: b -->
Label each numbered line of this job posting with exactly one role, so that the posting's qualifications can be
listed line by line.

The roles you may give:
- "heading_required": this line heads a list of must-haves.
- "heading_preferred": this line heads a list of nice-to-haves.
- "heading_other": this line heads anything that isn't a list of qualifications (company, team, duties, perks, how
  to apply).
- "item": this line is one qualification.
- "sub_item": this line belongs to the lead-in nearest above it. Lists were flattened, so you decide where a
  lead-in's sub-items stop: the first line that doesn't belong to it ends them.
- "item_multi": this line holds two or more sentences that are separate qualifications, a wholly optional sentence
  beside a required one, or sentences of which only some ask for anything.
- "lead_in_each": this line introduces sub-items that are all required together.
- "lead_in_one": this line introduces sub-items that are alternatives.
- "text": none of the above.
- "unsure": you can't decide; put the single question that would decide it in "question".

Which lines are qualifications. Every line inside a qualification list is one, including soft traits. Outside those
lists a line counts only as a formal minimum stated as a requirement, of education or of years ("Minimum education: a
bachelor's degree" sitting under a Logistics heading, for instance). The role description, responsibilities, intro and
closing never count, even where they sketch the person wanted; the lists cover the same ground in more detail. Lines on
location, days onsite or hybrid, travel, time zone, remote work or work mode are never requirements anywhere: label
them "text". Inside a list, work authorization and clearance lines are items.

Granularity: one item per bullet or line. A sentence that names several skills, tools or areas is still one item,
joined by "and" or by "or"; a years or degree minimum inside it stays in it. A label with its explanation is one item;
a sentence clarifying another belongs with it. Call a line item_multi only if it holds two or more sentences that are
separate qualifications, or a sentence made wholly optional by its own words ("Experience with Rust is a plus.")
beside a required one, or sentences of which only some ask for anything.

Section: every heading, item, sub_item, item_multi and lead-in answers "required" or "preferred", taken from its
heading. Answer the opposite only when the line's own words make the whole qualification optional, and quote them in
"section_quote". When the mark covers just part of a qualification, the item keeps its heading's section and the
quote stays empty. A qualification line under no qualification heading takes its section from its own words, and is
required when nothing marks it optional. Every other line answers "none" and an empty quote. Judge a heading by what it
means: similar wording can mean opposite things.

<!-- explained -->
Reasons: about twelve words each.

<!-- end explained -->
<!-- brief -->
<!-- end brief -->
Examples (all companies invented):

A stray line, under "Logistics" at Bramble Freight: "Minimum education: a bachelor's degree in any field".
<!-- explained -->
{{"key": "EX1", "role": "item", "section": "required", "section_quote": "", "question": "", "reason": "A minimum outside the lists, still required."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX1", "role": "item", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

At Tidepool Labs, "Go, ideally with some Rust" sits under a required heading. Only the Rust part is optional.
<!-- explained -->
{{"key": "EX2", "role": "item", "section": "required", "section_quote": "", "question": "", "reason": "A part-mark keeps the item required."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX2", "role": "item", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

At Tidepool Labs, "Experience with tide tables is a plus" sits under a required heading. The whole line is optional.
<!-- explained -->
{{"key": "EX3", "role": "item", "section": "preferred", "section_quote": "is a plus", "question": "", "reason": "Its own words make it optional."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX3", "role": "item", "section": "preferred", "section_quote": "is a plus", "question": ""}}
<!-- end brief -->

"Any one of:" followed by "Marine engineering" and "Naval architecture":
<!-- explained -->
{{"key": "EX4", "role": "lead_in_one", "section": "required", "section_quote": "", "question": "", "reason": "Alternatives follow."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX4", "role": "lead_in_one", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

"All of the following:" followed by "Route planning" and "Dispatch software":
<!-- explained -->
{{"key": "EX5", "role": "lead_in_each", "section": "required", "section_quote": "", "question": "", "reason": "Every sub-item is needed."}}
{{"key": "EX6", "role": "sub_item", "section": "required", "section_quote": "", "question": "", "reason": "Belongs to the lead-in above."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX5", "role": "lead_in_each", "section": "required", "section_quote": "", "question": ""}}
{{"key": "EX6", "role": "sub_item", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

"Python", alone under a required heading:
<!-- explained -->
{{"key": "EX7", "role": "item", "section": "required", "section_quote": "", "question": "", "reason": "A single skill."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX7", "role": "item", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

[left out of the public code: the working candidate's own material]
extra; a good fit is what they need.
<!-- explained -->
{{"key": "EX8", "role": "heading_preferred", "section": "preferred", "section_quote": "", "question": "", "reason": "Lists extras."}}
{{"key": "EX9", "role": "heading_required", "section": "required", "section_quote": "", "question": "", "reason": "Lists their needs."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX8", "role": "heading_preferred", "section": "preferred", "section_quote": "", "question": ""}}
{{"key": "EX9", "role": "heading_required", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

Cobble Street Bakery heads its list with a full sentence, "We'd love to hear from you if most of the following
sounds like you.":
<!-- explained -->
{{"key": "EX10", "role": "heading_required", "section": "required", "section_quote": "", "question": "", "reason": "A sentence heading their asks."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX10", "role": "heading_required", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

In a required list: "Three years of Kotlin. Experience mentoring junior engineers."
<!-- explained -->
{{"key": "EX11", "role": "item_multi", "section": "required", "section_quote": "", "question": "", "reason": "Two sentences, two separate qualifications."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX11", "role": "item_multi", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

Lines quoted from real postings, each in a required list:

[left out of the public code: the working candidate's own material]
<!-- explained -->
{{"key": "EX13", "role": "item_multi", "section": "required", "section_quote": "", "question": "", "reason": "A label with its explanation, then an optional sentence."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX13", "role": "item_multi", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

[left out of the public code: the working candidate's own material]
<!-- explained -->
{{"key": "EX14", "role": "item", "section": "required", "section_quote": "", "question": "", "reason": "Several tools in one sentence: one item."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX14", "role": "item", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

[left out of the public code: the working candidate's own material]
<!-- explained -->
{{"key": "EX15", "role": "item", "section": "required", "section_quote": "", "question": "", "reason": "One sentence with its years minimum inside."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX15", "role": "item", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

In a required list: "Hybrid: in the Austin office Tuesdays and Thursdays"
<!-- explained -->
{{"key": "EX12", "role": "text", "section": "none", "section_quote": "", "question": "", "reason": "Work mode is never a requirement."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX12", "role": "text", "section": "none", "section_quote": "", "question": ""}}
<!-- end brief -->

Do not give this: "You'll check forty ferries a day" as "item". It describes the work: "text".
<!-- lean -->

Your reply holds only the lines whose role is not "text": headings, items, sub_items, item_multi lines, lead-ins and
lines you are unsure of. Skip the plain text lines; any line missing from your reply counts as "text" with section
"none".
<!-- end lean -->
<!-- end variant -->
<!-- variant: c -->
A job posting has been split into numbered lines. For each line, decide what it is, choosing one role from the list
below. The goal is a complete list of the qualifications the posting asks for, line by line.

1. "item": the line is a single qualification.
2. "item_multi": the line carries two or more sentences that are separate qualifications, a wholly optional
   sentence beside a required one, or sentences of which only some ask for anything.
3. "lead_in_each": the line introduces sub-items, every one of which is required.
4. "lead_in_one": the line introduces sub-items, any one of which is enough.
5. "sub_item": the line belongs to the nearest lead-in above it. Because nesting was flattened, you decide where the
   lead-in's sub-items end; the first line that doesn't belong ends them.
6. "heading_required": the line heads a list of what a candidate must have.
7. "heading_preferred": the line heads a list of what is welcome but not needed.
8. "heading_other": the line heads something else: company, team, responsibilities, benefits, the application.
9. "text": the line is none of these.
10. "unsure": you cannot tell; write the one question that would settle it in "question".

Counting rule. Within a qualification list, count every line, soft traits too. Outside the lists, count only a formal
minimum stated as a requirement: education or years ("Minimum education: a bachelor's degree" under a Logistics
heading). Never count the role description, responsibilities, intro or closing, though they may describe the person
wanted, since the lists say the same in more detail. Never count location, onsite or hybrid days, travel, time zone,
remote work or work mode, inside a list or outside one: those lines are "text". Work authorization and clearance lines
inside a list do count.

Granularity rule. One item per bullet or line. A single sentence naming several skills, tools or areas is one item,
whether "and" or "or" joins them, and a years or degree minimum inside it stays with it. A label plus its explanation
is one item; a clarifying sentence stays with the sentence it clarifies. Use item_multi only when a line holds two or
more sentences that are separate qualifications, or a sentence made optional, as a whole, by its own words
("Experience with Rust is a plus.") beside a required one, or sentences of which only some ask for anything.

Section rule. Each heading, item, sub_item, item_multi and lead-in answers "required" or "preferred" from its
heading. It answers the other section only if its own words make the whole qualification optional, and then quotes
those words in "section_quote". If a mark covers only part of the qualification, keep the heading's section and leave
the quote empty. A qualification line under no qualification heading answers from its own words, required unless
they say otherwise. Every other line answers "none" with an empty quote. Headings that share words can mean opposite
things: read what each one means.

<!-- explained -->
Keep every reason near twelve words.

<!-- end explained -->
<!-- brief -->
<!-- end brief -->
Examples from invented postings:

In a required list at Lanternfish Freight: "Four years of Scala. Comfortable reviewing others' code."
<!-- explained -->
{{"key": "EX1", "role": "item_multi", "section": "required", "section_quote": "", "question": "", "reason": "Two sentences, Scala years and code review."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX1", "role": "item_multi", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

From real postings, each line in a required list:

[left out of the public code: the working candidate's own material]
<!-- explained -->
{{"key": "EX13", "role": "item", "section": "required", "section_quote": "", "question": "", "reason": "The years minimum stays inside its sentence."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX13", "role": "item", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

[left out of the public code: the working candidate's own material]
<!-- explained -->
{{"key": "EX14", "role": "item_multi", "section": "required", "section_quote": "", "question": "", "reason": "Labelled item plus a wholly optional sentence."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX14", "role": "item_multi", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

[left out of the public code: the working candidate's own material]
<!-- explained -->
{{"key": "EX15", "role": "item", "section": "required", "section_quote": "", "question": "", "reason": "One sentence of several tools, one item."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX15", "role": "item", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

In a required list at Lanternfish Freight: "Able to travel to Denver once a quarter"
<!-- explained -->
{{"key": "EX12", "role": "text", "section": "none", "section_quote": "", "question": "", "reason": "Travel is never a requirement."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX12", "role": "text", "section": "none", "section_quote": "", "question": ""}}
<!-- end brief -->

"Python", by itself under a required heading:
<!-- explained -->
{{"key": "EX2", "role": "item", "section": "required", "section_quote": "", "question": "", "reason": "One skill."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX2", "role": "item", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

"Go, ideally with some Rust", under a required heading at Saltmarsh Labs:
<!-- explained -->
{{"key": "EX3", "role": "item", "section": "required", "section_quote": "", "question": "", "reason": "The optional mark covers only Rust."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX3", "role": "item", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

"Familiarity with tide tables is a plus", under a required heading at Saltmarsh Labs:
<!-- explained -->
{{"key": "EX4", "role": "item", "section": "preferred", "section_quote": "is a plus", "question": "", "reason": "The whole line is marked optional."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX4", "role": "item", "section": "preferred", "section_quote": "is a plus", "question": ""}}
<!-- end brief -->

[left out of the public code: the working candidate's own material]
<!-- explained -->
{{"key": "EX5", "role": "heading_required", "section": "required", "section_quote": "", "question": "", "reason": "Their needs."}}
{{"key": "EX6", "role": "heading_preferred", "section": "preferred", "section_quote": "", "question": "", "reason": "Extras that help."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX5", "role": "heading_required", "section": "required", "section_quote": "", "question": ""}}
{{"key": "EX6", "role": "heading_preferred", "section": "preferred", "section_quote": "", "question": ""}}
<!-- end brief -->

Under "Logistics": "Minimum education: a bachelor's degree in any field".
<!-- explained -->
{{"key": "EX7", "role": "item", "section": "required", "section_quote": "", "question": "", "reason": "A stray minimum, required."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX7", "role": "item", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

"One of the following degrees:" then "Marine engineering" and "Naval architecture":
<!-- explained -->
{{"key": "EX8", "role": "lead_in_one", "section": "required", "section_quote": "", "question": "", "reason": "Either degree is enough."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX8", "role": "lead_in_one", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

"Experience with each of:" then "Route planning" and "Dispatch software":
<!-- explained -->
{{"key": "EX9", "role": "lead_in_each", "section": "required", "section_quote": "", "question": "", "reason": "Both are needed."}}
{{"key": "EX10", "role": "sub_item", "section": "required", "section_quote": "", "question": "", "reason": "Part of the lead-in's list."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX9", "role": "lead_in_each", "section": "required", "section_quote": "", "question": ""}}
{{"key": "EX10", "role": "sub_item", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

Kettle Hill Bakery's heading is a sentence: "We'd love to hear from you if most of the following sounds like you."
<!-- explained -->
{{"key": "EX11", "role": "heading_required", "section": "required", "section_quote": "", "question": "", "reason": "Opens their list of asks."}}
<!-- end explained -->
<!-- brief -->
{{"key": "EX11", "role": "heading_required", "section": "required", "section_quote": "", "question": ""}}
<!-- end brief -->

Wrong answer, never give it: "You'll schedule forty boats a day" as "item". That is a duty: "text".
<!-- lean -->

Reply rule. Name only the lines that are something other than plain text: the headings, items, sub_items, item_multi
lines, lead-ins and unsure lines. Plain text lines stay out of the reply; a line missing from it is taken as "text",
section "none".
<!-- end lean -->
<!-- end variant -->

<!-- full -->
Answer every line exactly once, in this order: {order}
<!-- end full -->
<!-- lean -->
Of these lines only, list each one that is not plain text exactly once, in this order: {order}
<!-- end lean -->

Reply with JSON only:
<!-- explained -->
{{"items": [{{"key": "<line key>", "role": "<one role>", "section": "required | preferred | none", "section_quote": "<the line's own words, or empty>", "question": "<for unsure only, else empty>", "reason": "<about twelve words>"}}]}}
<!-- end explained -->
<!-- brief -->
{{"items": [{{"key": "<line key>", "role": "<one role>", "section": "required | preferred | none", "section_quote": "<the line's own words, or empty>", "question": "<for unsure only, else empty>"}}]}}
<!-- end brief -->
