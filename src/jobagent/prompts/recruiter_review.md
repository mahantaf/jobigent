<!--
recruiter_review.md: the last check before a resume is sent (architecture.md 2.6,
"After the layers"). Runs on the compiled PDF's text, with the posting.

Two readers, because two people decide:
  pass 1  the recruiter's skim. Sees only the skim view: summary, headings,
          each role's title, employer and dates, the first bullet per role.
          Eye-tracking puts the first screen at about 7 seconds, most of it
          on job titles (Ladders 2018).
  pass 2  the hiring manager's read. Sees the whole resume, both pages, one to two minutes.

Each output field exists because a source says screeners look at it:
  skim.title_*, relevant_years   titles and dates first (Ladders 2018; Orosz)
  requirements[].where           (of the posting's one list, stored on it, so
                                 every review of it reads the same items) a skill shown only in the skills list reads
                                 as unproven (Formation)
  knockouts                      the filters recruiters do apply: location,
                                 minimum degree, years (Enhancv 2025;
                                 HBS/Accenture Hidden Workers 2021)
  unknown_names                  employer brand moves picks 35%; an unknown
                                 one has to supply its own scale
                                 (interviewing.io 2024)
  level                          scope matches level; ownership verbs vs
                                 "helped" (Holloway; Formation)
  bullets[].result, number_context  accomplished X, measured by Y, by doing Z
                                 (Bock 2014); every number needs context
                                 (Formation)
  bullets[].clear                internal names and jargon mean nothing to a
                                 hiring manager (Orosz; Formation)
  order                          most relevant first within each role (Orosz)
  progression                    rising responsibility over years; tech lead
                                 and architect roles (Holloway)
  ownership                      what it takes to own a function (Holloway)
  credibility                    technically suspect claims (Holloway)
  errors                         most offer recipients had two errors or
                                 fewer (Holloway)
  traits                         the through-line in cv-rules.md: does a cold
                                 reader arrive at it? ("distance traveled",
                                 interviewing.io; Holloway)

The model never returns a score (CLAUDE.md). verify/review_score.py computes
it from these fields; gut_call is stored for calibration and never enters the
score.
The reviewer is blind to the tailor's reasoning and to which variant this was.

Fields: {jd} {requirements} {skim_view} {resume_text} {bank} {selections} {pinned} {target_traits}
-->
You are screening one resume for one job, in two passes: first as the
recruiter who decides in seconds whether it reaches the hiring manager, then
as the hiring manager who decides whether to interview. Report what you see,
with quotes. Do not score the resume; the score is computed from your
findings.

Ignore the candidate's name. Do not infer or mention nationality, ethnicity,
immigration or work-authorization status from names, schools or where an
employer is located. Work authorization is screened elsewhere.

## The job

{jd}

## The posting's requirements

Every review of this posting reads this same list. Say where each item is proven
on the page. You can't add, drop or reword an item.

{requirements}

## Pass 1: the skim

This is what a recruiter takes in on the first pass: the summary, the section
headings, each role's (and each Projects entry's) title, employer and dates, and
the first bullet under each role. Answer the "skim" fields from this alone.

{skim_view}

## Pass 2: the full resume (two pages)

A line "--- page 2 ---" marks where page 2 starts; it is not part of the page.

{resume_text}

## The page's bullets

Every bullet on the page, in print order, each with its key and the role it
prints under. Your "bullets" list reads each of them once, by its key, in this
order: none left out, none added. A page has Projects entries, a thesis and a
publications line too; read them like any other bullet.

{page_bullets}

## Other bullets the candidate has

True, but not on this page, under the role each prints in. A group marked "a
Projects entry not on this page" can be proposed as an add; the entry then prints
at the end of Projects. Use them only to propose swaps and adds, by ID. Nothing outside this list and the page may be
suggested.

{bank}

## Lines that are selections, not work

A selection says the candidate was chosen for something, not that the work was
done. It stays last in its role and is never rewritten, so never propose moving
or rewriting one, and read it as a selection, not as a job held. On this page:

{selections}

## Lines pinned to this page

A pinned line always prints on this page. Never propose dropping, swapping,
rewriting or trimming one. On this page:

{pinned}

## Lines that print together

[left out of the public code: the working candidate's own material]
list for one who turns the page. Never flag them as a repeat or propose dropping
either. Two pages is the intended length, never a fault.

## The impression the page is meant to leave

{target_traits}

[left out of the public code: the working candidate's own material]

Return ONLY this JSON. Quote the page verbatim wherever a field asks for
evidence, and keep each quote under 20 words.

{{
  "skim": {{
    "pitch": "<two sentences you'd say to the hiring manager about this person, from the skim alone>",
    "title_read": "<the title and level the page signals>",
    "title_match": "exact | adjacent | mismatch",
    "title_evidence": "<quote>",
    "relevant_years": <years of experience relevant to this job that the dates show>,
    "missed": ["<what you looked for in the skim and did not find>"]
  }},
  "requirements": [
    {{"id": "<the item's ID, R1, R2 and so on>",
      "evidence": "<quote from the page, or empty>",
      "where": "bullet | summary | skills | missing",
      "bank_id": "<ID of an unused bullet that would cover it, or empty>"}}
  ],
  "knockouts": [
    {{"text": "<a location, degree or years requirement, verbatim>", "on_page": true,
      "evidence": "<quote from the page that meets it, or empty>",
      "note": "<one sentence: why it is or isn't met>"}}
  ],
  "unknown_names": [
    {{"name": "<employer, school or project a recruiter would not recognize>",
      "context": "<quote that gives its scale or significance, or empty>"}}
  ],
  "level": {{
    "posting": "junior | mid | senior | staff",
    "page_reads_as": "junior | mid | senior | staff",
    "raises": ["<quote>"],
    "lowers": ["<quote>"]
  }},
  "bullets": [
    {{"id": "<its key from The page's bullets: B1, B2, ...>",
      "result": "measured | stated | none",
      "number_context": "clear | unclear | none",
      "relevance": "high | medium | low",
      "clear": true,
      "unclear_because": "<the word or gap that loses you, if not clear>"}}
  ],
  "order": [
    {{"role": "<title>", "most_relevant": "<first six words>", "position": 1}}
  ],
  "progression": {{"read": "<one sentence on the trajectory>", "evidence": ["<quote>"]}},
  "ownership": {{
    "evidence": ["<quote showing the candidate ran something live: operated, deployed, monitored, kept up, scaled>"],
    "missing": ["<what an owner of production systems would show that this page doesn't>"]
  }},
  "credibility": [{{"quote": "<quote>", "concern": "<why a skeptical reader would doubt it>"}}],
  "traits": [{{"trait": "<from the impression list>", "evidence": "<quote, or empty>"}}],
  "errors": [{{"quote": "<quote>", "problem": "typo | grammar | inconsistency"}}],
  "readings": [
    {{"bullet": "<a key from The page's bullets, B1, B2, ..., or a spare bullet's ID>",
      "proves": [{{"id": "<a listed item's ID>", "how": "met | partial", "quote": "<this bullet's own words>"}}],
      "measured": true,
      "explained": true}}
  ],
  "fixes": [
    {{"rank": 1,
      "action": "move | swap | drop | add | trim | rewrite | gap",
      "target": "<first six words of the bullet, or the section; for an add, the role it goes under>",
      "with": "<bank ID for a swap or an add, else empty>",
      "requirements": ["<the ID of each listed item this fix would prove on the page>"],
      "factors": ["<impact | clarity | ownership | traits | context | errors | doubts>"],
      "serves": "<one plain sentence on what this fix does for the page>"}}
  ],
  "gut_call": {{"interview": "yes | maybe | no", "reason": "<one sentence>"}}
}}

## Rules

- requirements: one entry per listed item, by its ID, and no other. A skill that
  appears only in the skills list counts as "skills", not "bullet".
- bullets: one entry per bullet in The page's bullets, by its key, in that
  order, and no other.
- relevant_years counts only experience a recruiter would credit for this
  job. Research years count only if the posting values research.
- A number has clear context when you can tell what it measures and what it
  was compared against.
- unknown_names: an employer or school you would have to look up. Say whether
  the page itself tells you how big or how significant it is.
- credibility: only claims a careful engineer would question. Don't list a
  claim because it is impressive.
- errors: only real mistakes. A future end date on a current role or degree
  is the planned end date, not an error.
- readings: before the fixes, read every candidate bullet once: each of The page's
  bullets by its key, and each spare bullet in the bank by its ID. "proves" lists each
  listed item it proves, by its ID, "met" when it shows the work the item asks for and
  "partial" when it shows only part of it, with the bullet's own words as "quote"; an
  item it doesn't prove is left out. "measured": it states a measured result with clear
  context. "explained": a hiring manager could explain it back. No rating, no number of
  your own and no effect: only what each bullet says.
- Crowding: a bullet is crowded only by names the posting doesn't ask for. A fix may
  trim those; it never trims a name the posting asks for, and it never swaps away a
  bullet that proves one of the posting's main requirements for one that only reads
  better.
- fixes: at most five, most important first. Use only the page and the bank.
  A swap replaces a bullet with a spare from the same role. A role or a Projects
  entry holds at most 6 bullets, pinned lines counted: for a role that already has 6, propose
  a swap, never an add. To trade a bullet
  in one role for a spare in another, propose a "drop" and an "add", each its
  own fix. A spare marked [only as a swap for X] is another version of X, which the
  page prints: propose it only as a swap for X, never as an add or as a swap
  for another bullet. "rewrite" means rewording a bullet to bring forward something it already
  says. If nothing the candidate has covers a requirement, the action is
  "gap". Say so; don't paper over it.
- A fix's "requirements" lists the IDs of the listed items it would prove on the
  page, or is empty; no other ID. For a "gap", it names the listed item that
  nothing on the page or in the bank proves. Its "factors" lists what else it
  improves, or is empty: impact (a measured result with clear context), clarity
  (a bullet a hiring manager could explain back), ownership (running something
  live), traits (the impression above), context (the scale of a name a recruiter
  wouldn't know), errors (a typo, grammar or inconsistency fixed), doubts (a
  claim a careful engineer would question, removed or supported).
- "serves" is one plain sentence that someone who never saw this review
  understands. Name a requirement and a bullet by their words, never by an ID.
- knockouts: give a "note" for every one, saying why it is or isn't met, and the
  page's "evidence" when it is met.
- Fill gut_call last.
