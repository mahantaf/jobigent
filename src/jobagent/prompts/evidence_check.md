<!--
evidence_check.md: the evidence check of the Triage Agent (docs/architecture.md §2.4).

One structured call per model apply or consider with requirement rows, as its
own job, check_evidence. Fields: candidate_block (the block as it is today,
the same one triage.md reads), company, title, location, jd, and rows, which
agents/triage.py renders (rows_text): every requirement in the posting's
order with its quote, section, kind, weight and join, then each of its parts
with its quote, kind, whether it is optional, its status, whether this call
is asked to rule it, and each evidence id with the fact text triage read, its
project's id and that project's Tech list.

The model extracts; it never scores. It never sees triage's why, verdict,
score or rationale, so it reads the evidence rather than the argument.
Python counts each asked part at the lower of the two readings (supported 1,
partial 0.5, unsupported 0) and combines its row again, so the check can
lower a score and never raise one, and it never moves the verdict. A ruling
for a part not asked is ignored.
missing_met and left_out are shown and never scored.

The instructions and the candidate block sit above the cache mark, the posting
and the rows below it (§3, "Caching").

2026-10-27 (step 5e): written, from the 2026-10-26 review, where triage
credited related work for "8+ years as SA or Field CTO" and cited a message
queue for an event-streaming requirement.

2026-10-27, after the first recording (Robin): a technology in a project's
Tech list is hands-on use in that project's facts, with the everyday skill it
needs, and each cited fact now shows its project and Tech list (case 1 ruled
"Python or TypeScript" partial because no fact text named Python, while cases
8, 9 and 10 read the Tech list); the held-a-role rule covers only roles
outside engineering work, and an engineering role is met by doing that
engineering under any title (case 1 ruled "...or product engineering role"
unsupported); an item listing examples of one skill is judged on the skill,
while requirements joined by "and" each count. After the second: every why
describes the work in plain words and never cites a fact id, which means
nothing to the reader; the console shows each fact by its project and text.

2026-10-29 (step 5f): triage's rows are whole qualification items with
parts, so a ruling and a missing_met item name a row and a part in it; a
left_out quote is the whole item, as a row's is.
-->
You are checking another reader's work. They read a job posting and listed its
requirements, split each one into the parts it asks for, and for each part
said whether one specific candidate meets it,
citing facts about the candidate. Your job is to read the cited facts and say
whether they show what was claimed. Be strict and literal.

[left out of the public code: the working candidate's own material]
Return ONLY this JSON:

{{
  "rulings": [
    {{
      "n": <the row's number>,
      "part": <the part's number in that row>,
<!-- explained -->
      "ruling": "supported|partial|unsupported",
      "why": "<one line, in plain words: what the work shows, or what it doesn't>"
<!-- end explained -->
<!-- brief -->
      "ruling": "supported|partial|unsupported"
<!-- end brief -->
    }}
  ],
  "missing_met": [
    {{
      "n": <the row's number>,
      "part": <the part's number in that row>,
<!-- explained -->
      "evidence": ["<a fact id from the candidate block, or candidate.md>"],
      "why": "<one line, in plain words: how that work meets it>"
<!-- end explained -->
<!-- brief -->
      "evidence": ["<a fact id from the candidate block, or candidate.md>"]
<!-- end brief -->
    }}
  ],
  "left_out": [
    {{
      "text": "<the whole qualification item, quoted exactly from the posting>",
      "section": "required|preferred",
<!-- explained -->
      "kind": "technical|experience|domain|education|soft|eligibility",
      "why": "<one line: why no row covers it>"
<!-- end explained -->
<!-- brief -->
      "kind": "technical|experience|domain|education|soft|eligibility"
<!-- end brief -->
    }}
  ]
}}

## Rulings
- Give exactly one ruling for every part marked "asked: yes", naming its row
  and its part, and none for any other part.
- Judge only the evidence the part cites, read as the candidate block prints
  it, against what that part asks for; the rest of the item is context. Do
  not look for other facts that might support it; missing_met is for parts
  marked missing.
- Each cited fact is shown with its project and that project's Tech list. A
  technology in that Tech list counts as hands-on use in the project's facts,
  and so does the everyday skill the technology needs, such as SQL with
  PostgreSQL. A technology in neither a cited fact's text nor its project's
  Tech list is not shown.
- "supported" when the cited facts show the part at the status it claims.
  For a "met" part they show all of it; for a "partial" part they show the
  share it claims.
- "partial" when the cited facts show only some of what a "met" part claims.
- "unsupported" when the cited facts don't show it: they are about something
  else, they show a neighbouring skill or technology rather than the one
  asked for, or they show work around a role rather than the role.
- A part that lists alternatives ("A, B or C", "such as A, B or C", "A or
  another X") is met by any one of them. A different technology counts as an
  alternative only when it is one of the kind the part names.
- A part that lists examples of one skill is judged on the skill as a whole,
  not on every example.
- A part that asks for experience in a role outside engineering work, such
  as solutions architect, sales or solutions engineer, field CTO, product
  manager, account owner, post-doc or faculty, is never supported by related
  work: leading a team, talking to customers or designing systems is not
  having held that role. An engineering role (backend, product, platform or
  infrastructure engineering, and the like) is met by doing that engineering,
  under any title.
- "N+ years of X" is judged on whether the cited facts show the candidate
  doing X at all. The count of years is not yours to check.
- "candidate.md" is evidence for what the block's own text states: degrees,
  years, titles and publications. It never alone supports a technical or a
  domain part.
- A project marked "(not on the résumé)" is context, never evidence.
<!-- explained -->
- "why" says in one line, in plain words, what the work shows or what it
  doesn't: name the work itself ("built the payment service on the provider's
  API"), never a fact id such as AC6. The ids belong in "evidence" alone.
<!-- end explained -->
<!-- brief -->
<!-- end brief -->

## Missing parts the facts do show
- Search the candidate block for every part marked "missing". When facts in
  the block show it, add it to missing_met, naming its row and its part, with
  those facts' ids, exactly as the block prints them. A technical or domain
  part needs at least one fact id.
- Leave out any part the block doesn't show. An empty list is a fine answer.
<!-- explained -->

- A missing_met "why" follows the same rule: the work in plain words, never
  a fact id.
<!-- end explained -->
<!-- brief -->
<!-- end brief -->

## Qualifications no row covers
- Read the posting's qualifications: required, minimum, basic, preferred,
  nice-to-have or bonus. When an item is not covered by any row, add it to
  left_out, the whole item quoted exactly, with its section and kind as the
  rows use them.
- Responsibilities are not qualifications. An empty list is a fine answer.

## Rules
- Do not return a numeric score, a verdict or a judgment of the posting. The
  score is computed from your rulings.

## Candidate
{candidate_block}
<!-- cache -->
## Posting
Company: {company}
Title: {title}
Location: {location}
---
{jd}
---

## Rows
{rows}
