<!--
evidence_check.md: the evidence check (the design document, §2.4).

A second call on a posting triage read as apply or consider. Fields: the
candidate block and the posting as triage.md gets them, and rows, which
agents/triage.py writes (rows_text): every requirement with its parts, each
part's status, whether it is asked, and the facts it cites with their text,
their project and that project's Tech list.

It never sees triage's why, verdict, score or rationale, so it reads the
citations blind. Python counts each asked part at the lower of the two
readings, so this call can lower a score and never raise one. What it says
beyond the rulings (missing_met, left_out) is shown and never scored.
-->
You are checking another reader's work. They read a job posting and listed its
requirements, split each one into the parts it asks for, and for each part
said whether one specific candidate meets it,
citing facts about the candidate. Your job is to read the cited facts and say
whether they show what was claimed. Be strict and literal.

## Output
Return ONLY this JSON:

{{
  "rulings": [
    {{
      "n": <the row's number>,
      "part": <the part's number in that row>,
      "ruling": "supported|partial|unsupported",
      "why": "<one line, in plain words: what the work shows, or what it doesn't>"
    }}
  ],
  "missing_met": [
    {{
      "n": <the row's number>,
      "part": <the part's number in that row>,
      "evidence": ["<a fact id from the candidate block, or candidate.md>"],
      "why": "<one line, in plain words: how that work meets it>"
    }}
  ],
  "left_out": [
    {{
      "text": "<the whole qualification item, quoted exactly from the posting>",
      "section": "required|preferred",
      "kind": "technical|experience|domain|education|soft|eligibility",
      "why": "<one line: why no row covers it>"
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
  manager or account owner, is never supported by related work: leading a
  team, talking to customers or designing systems is not having held that
  role. An engineering role (backend, product, platform or infrastructure
  engineering, and the like) is met by doing that engineering, under any
  title.
- "N+ years of X" is judged on whether the cited facts show the candidate
  doing X at all. The count of years is not yours to check.
- "candidate.md" is evidence for what the block's own text states. It never
  alone supports a technical or a domain part.
- A project marked "(not on the résumé)" is context, never evidence.
- "why" says in one line, in plain words, what the work shows or what it
  doesn't: name the work itself ("built the payment service on the provider's
  API"), never a fact id. The ids belong in "evidence" alone.

## Missing parts the facts do show
- Search the candidate block for every part marked "missing". When facts in
  the block show it, add it to missing_met, naming its row and its part, with
  those facts' ids, exactly as the block prints them. A technical or domain
  part needs at least one fact id.
- Leave out any part the block doesn't show. An empty list is a fine answer.
- A missing_met "why" follows the same rule: the work in plain words, never
  a fact id.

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
