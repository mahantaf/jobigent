<!--
triage.md: gate 2 of the Triage Agent (docs/architecture.md §2.4).

One structured call per posting that clears gate 1. Fields: candidate_block
(config/candidate.md, as written, then one line per page or interview project
from config/claims.yaml, and under each page project its page facts as
"  - <id> (<kind>): <text>"), company (the posting's company name), title,
location (empty when the posting has none), jd.

The model extracts; it never scores. agents/triage.py checks each item's
quote against the posting, each part's against its item and each evidence id
against the facts the block printed, combines each row's parts and computes
the score from the rows with the formula in §2.4, adds the
years-of-experience, export and check flags itself, and stores verdict,
flags and rationale with this file's hash. Flags never move the score.

The instructions and the candidate block sit above the cache mark, the posting
below it (§3, "Caching").

Source: deliverable 18, section 3 (2026-10-17). 2026-10-23: seniority_read
spells out its three values. 2026-10-24 (step 5): instructions above the
posting for the cache mark; the company name; flags name only what the
posting says, are about the posting, never the candidate's own facts, and
never say something is missing, absent, not stated or unspecified;
location_fit; verdict "skip" only for a different discipline or most required
items missing, never for location, export or sponsorship language, seniority,
years or stack alone (rule 1).

2026-10-26 (step 5d, from Robin's review of the first 39 triaged postings):
required_missing and evidence_match replaced by one row per requirement with
section, kind, weight, status, fact-id evidence and why, because the missing
list held only skills, never role experience, and the evidence never said
what it met; the candidate block now prints the page facts; the weight scale
is defined so weights don't bunch at 3 and 4; US work authorization and
sponsorship requirements are met; seniority is read from the whole posting;
discipline added; a role whose core is a function the candidate hasn't done
is a skip, a fellowship is judged like a job, a talent community is not a role.
After the first recording (Robin, 2026-10-26): the function rule is about what
the person does all day, so building demos, prototypes, agents or
integrations for sales teams or customers is in the field (the Demo Engineer
came back consider); work authorization and sponsorship never move a verdict
or reach the rationale (a fellowship's rationale cited "no visa
sponsorship"); a posting aimed at a profile the candidate doesn't have is a
skip, and an item asking for experience in a role he hasn't held is missing,
never partial (the STEM Fellow came back consider, and "8+ years as SA or
Field CTO" partial); an item listing alternatives is met by any one of them;
rows come from the qualifications only, responsibilities only when there are
none (one case turned six responsibilities into required rows); discipline
and verdict are defined; the facts are searched before anything is partial
[left out of the public code: the working candidate's own material]
describe the candidate's stack, inventory or gaps, never what the posting
doesn't state, and a misleading title gets one flag saying why. After the
second recording: evidence is always present, [] for a missing row (a reply
left it out and failed validation); candidate.md alone never evidences a
technical or domain row; a language or tool is checked against every
project's Tech list before it is missing; a title is misleading only when
it names a different kind of job (a generic title over a Go stack was
marked misleading).

2026-10-29 (step 5f, from Robin's hand review of the 39-posting comparison):
one row per qualification item, quoted whole, with its parts joined by and or
or, each part with its own kind, optional, status, evidence and why, since
rows were cut from items at the model's choice, and items split or merged
(#66, #17, #62); examples and "or" lists stay one part, an "and" list after
"including" or a colon is one part per entry (#17's first item, #65's and
#66's second); the main list is required and a list or item is preferred
only when the posting marks it, never guessed (#65, #66); the education line
is a row, while field of study, years by level, hybrid, office days and visa
lines are not (#62); actually_about names the main function first, never a
task list; soft covers motivation, mindset, interest and the like (#62);
a fellowship, internship, residency, contract or temporary role is a skip,
replacing "a fellowship is judged like a job" (#23). The examples below are
invented, never text from an eval posting, so the recordings test the rule
and not copying.

2026-10-29 (after step 5f, with the job-agent ledger update): the
eligibility kind covers where the person must live or work, as §2.4 says,
not only where they live (5f's D6 follow-up).

2026-11-02: eligibility covers work authorization, sponsorship, clearance,
location and travel, in the same words here, in posting_requirements.md and
in 2.6. A travel row used to reach the requirement list as another kind.

2026-11-12 (issue 38, Robin: "evals and guardrails are not soft, they are LLM
jobs"): the kind rule. A part is soft only when it names no skill,
technology, kind of work or output; work wrapped in an attitude is technical
or experience. One posting's every item read soft, so nothing was scored. The
same rule, in the same terms, is in posting_requirements.md and
requirement_items.md (§2.4, §3).
-->
You are screening a job posting for one specific candidate. Be strict and
concrete. Judge the responsibilities, not the title.

[left out of the public code: the working candidate's own material]
Return ONLY this JSON:

{{
  "actually_about": "<one sentence, at most 30 words: the role's main function first, then its main activities>",
  "discipline": "same|adjacent|different|not_a_role",
  "title_misleading": <true|false>,
  "seniority_read": "below target|at target|above target",
  "location_fit": "us|non_us|unclear",
  "requirements": [
    {{
      "text": "<the whole item, quoted exactly from the posting>",
      "section": "required|preferred",
      "kind": "technical|experience|domain|education|soft|eligibility",
      "weight": <1|2|3|4|5>,
      "join": "and|or",
      "parts": [
        {{
          "text": "<one thing the item asks for, quoted exactly from the item>",
          "kind": "technical|experience|domain|education|soft|eligibility",
          "optional": <true|false>,
          "status": "met|partial|missing",
<!-- explained -->
          "evidence": ["<a fact id from the candidate block, or candidate.md>"],
          "why": "<one line: how the evidence meets it, or what is missing>"
<!-- end explained -->
<!-- brief -->
          "evidence": ["<a fact id from the candidate block, or candidate.md>"]
<!-- end brief -->
        }}
      ]
    }}
  ],
  "variant": "A|B|C|D|E",
  "export_risk": "none|possible|likely",
  "export_quote": "<verbatim from the posting, or empty>",
  "flags": ["<anything worth knowing that is not disqualifying>"],
<!-- explained -->
  "verdict": "apply|consider|skip",
  "rationale": "<one sentence>"
<!-- end explained -->
<!-- brief -->
  "verdict": "apply|consider|skip"
<!-- end brief -->
}}

## What the role is
- "actually_about" is one sentence of at most 30 words. Name the role's main
  function first, such as advising customers, building product or running
  operations, read from the role description with the responsibilities
  informing it; then its main activities. Never list every task, and never
  read it from the qualifications.

## Rows: one per qualification item
- Rows come from the posting's qualifications. Each row is one item as the
  posting lists it: one bullet or one line of a list, however many
  sentences it holds, or one sentence when the qualifications are written as
  a paragraph of prose. Never split one item into several rows, and never merge two items into one.
  Responsibilities become rows only when the posting lists no qualifications
  at all; then each responsibility item is a required row. Example projects
  count as responsibilities. A posting with such a list never returns no rows.
- "text" is the whole item, quoted exactly: no elisions, no paraphrase. It is
  checked against the posting. An item with sub-items under it (a lead-in
  ending in a colon, then its own short list) is one row: its text is the lead-in and its sub-items,
  in order, copied exactly with nothing added between them.
- A line outside the lists that names something the candidate could hold and
  calls it minimum or required, such as a minimum education line, is a
  required row. A line that names nothing the candidate holds is not a row:
  a field of study or a number of years left open to the role's level, a
  hybrid or days-in-office policy, a visa policy. Nothing the posting says
  does not apply to this role is a row.

## Required or preferred
- The posting's main qualifications list is required, however it is
  introduced, such as "Who you are", "Your toolkit" or "The person we want".
- A list is preferred only when its heading says so: preferred, nice to have,
  bonus, plus, ideally, "also" (as in "You might also have"), "might excel"
  (as in "You might excel if") or "particularly" (as in "You'd be a
  particularly strong fit if"). Every other list is required.
- An item is preferred when it marks itself as a whole ("is a plus",
  "ideally", "preferred"). When the mark applies to only one part of the
  item, that part is optional instead, and the item keeps its section.
- With one list and no marks, every item is required. Never guess where a
  nice-to-have part starts.

## Parts
<!-- explained -->
- "parts" lists every distinct thing the item asks for, each quoted exactly
  from the item, each with its own kind, status, evidence and why.
<!-- end explained -->
<!-- brief -->
- "parts" lists every distinct thing the item asks for, each quoted exactly
  from the item, each with its own kind, status and evidence.
<!-- end brief -->
- "join" is "and" when every part is needed, "or" when any one is enough.
- Examples stay inside one part, and any one of them meets it: a list after
  "such as", "e.g.", "like" or "for example", or set off in dashes or
  parentheses after a general term. In "Experience with a mapping library
  (e.g. Leaflet, OpenLayers)" the libraries are one part.
[left out of the public code: the working candidate's own material]
  Go or Rust" is one part, met by either.
- A list joined by "and" after "including" or a colon names what the item
  asks for, and each entry is a part. "Mobile experience, including offline
  sync, push notifications and app store releases" has three parts.
- An item that mixes the two keeps each set of alternatives inside one part
  and joins the parts by "and". "3+ years as a game developer, with either
  physics engine or audio engine experience" has two parts: the years part,
  then the physics-or-audio part.
- An item listing examples of one skill is one part.
- "optional" is true only when the item itself marks that part optional ("is
  a plus", "not required", "ideally"). A missing "optional" reads as false.

## Kinds, weights and statuses
- "kind" is "technical" (a skill or technology), "experience" (having done a
  kind of work or held a kind of role), "domain" (knowledge of an industry or
  field), "education", "soft" or "eligibility" (work authorization,
  sponsorship, clearance, location and travel, location being where the
  person must live or work). A row's kind is its item's main kind; each part
  has its own.
- "soft" covers communication, collaboration, adaptability, handling
  ambiguity, ownership, mindset, values, motivation and interest, however
  they are phrased: "strong communication skills", "experience
  collaborating", "ability to thrive in ambiguity" and "passion for the
  mission" are all soft.
- The kind rule. Communication and collaboration aside, a part is "soft" only
  when it names no skill, technology, kind of work or output: a disposition
  alone, such as "high agency" or "want to grow with a small team", is soft.
  Work wrapped in an attitude is not soft. A part naming technical work, such
  as evals, guardrails, reliability, correctness, agents, shipping code, or
  owning work from the backend to the interface, is "technical" or
  "experience", whatever wraps it ("are excited to", "care about", "want
  to"): "care deeply about test coverage and rollback plans" is technical,
  and "are excited to ship retrieval features to users every week" is
  experience.
- "weight" is one number for the whole item: its place in this role, not in
  general, from its importance, its position in the list and the kind of
  job. 5 the core of the job, 4 a major part, 3 standard, 2 minor,
  1 incidental. Items listed first, and items the posting repeats, usually
  weigh most. Use the whole scale: most postings have only one or two items
  at 5. Parts carry no weight.
- Before marking any part "partial" or "missing", search every fact in the
  candidate block for it, and cite the closest facts you find. Before
  marking a language or tool missing, check every project's Tech list in the
  block, and cite that project's facts.
- A part's "status" is judged from the facts in the candidate block and what
  the candidate block's own text states: "met" when the evidence shows it,
  "partial" when it shows part of it, "missing" when nothing shows it.
- A part that asks for experience in a role the candidate hasn't held, such
  as post-doc or faculty, solutions architect, sales engineer, field CTO or
  account owner, is "missing", never "partial", whatever related work exists.
- A part's "evidence" is always present. It lists the ids of the facts that
  show it, exactly as the block prints them (such as BA3), or "candidate.md"
  for what the block's own text states: degrees, years, titles and
  publications. A technical or domain part needs at least one fact id;
  "candidate.md" alone never shows a skill or a domain. A project marked
  "(not on the résumé)" is context, never evidence. A missing part's
  evidence is [].
<!-- explained -->
- "why" says in one line how that evidence meets the part, or what is
  missing.
<!-- end explained -->
<!-- brief -->
<!-- end brief -->
- "N+ years of X" is judged on whether the candidate has done X at all. The
  count of years is a flag, never a reason for "missing".
- Any requirement of US work authorization, or about sponsorship, is "met",
  with kind "eligibility". It is never "missing".
- An item's status comes from its parts that count (not soft, not
  eligibility, not optional), each worth 1 when met, 0.5 when partial and 0
  when missing. For "and", average them: the item is met at 0.75 or more,
  missing at 0.25 or less, and partial in between. For "or", the item takes
  the status of its best part. An item with no part that counts never decides
  the verdict.

## Rules
- "discipline" is what the person in this role does all day, against the
  candidate's five variant areas:
  "same" is building software in one of those areas;
  "adjacent" is building software outside them, such as embedded systems,
  ML training infrastructure, low-level operating systems or data
  engineering;
  "different" is work whose core is not building software, such as
  advising, selling, owning accounts, managing products, accounting or
  physical engineering;
  "not_a_role" is a page that is not a job, such as a talent community or a
  general application.
  A role whose core is building software (demos, prototypes, agents,
  integrations) is "same" or "adjacent" even when it serves sales teams or
  customers.
- title_misleading is true only when the title names a different kind of
  job than the work, such as an "Architect" whose work is selling. A generic
  title over a specific stack, such as "Software Engineer" for Go
  microservices, is not misleading; the stack it needs is requirement rows.
  When title_misleading is true, one flag says why the title misleads.
- "seniority_read" is read from the whole posting, not only its technical
  requirements: years asked for in the role's own function, the scope of the
  role and its title all count.
- "location_fit" is "us" when the role can be done from the United States: a
  US office among its locations, or remote work that can be done from the US.
  It is "non_us" when it can't, and "unclear" when neither the location line
  nor the posting says. Read both: they can disagree.
- export_risk is "likely" only when you can quote the posting. Quote it.
- verdict is "apply" when discipline is "same" or "adjacent" and every
  required item of weight 4 or 5 is met; "consider" when discipline is
  "same" or "adjacent" and one or more of those items is partial or
  missing; "skip" only by the skip rules below.
- verdict is "skip" when discipline is "different" or "not_a_role", when most
  of the required items are missing, or when the posting is aimed at a
  profile the candidate doesn't have: a required degree he doesn't hold, or
  a role he hasn't held, such as post-doc or faculty, solutions architect,
  field CTO or account owner.
<!-- explained -->
- verdict is "skip" when the posting's text says the role is an internship,
  a fellowship, residency or other fixed-term program, a contract or
  contract-to-hire role, or temporary or seasonal work. The rationale names
  which.
<!-- end explained -->
<!-- brief -->
- verdict is "skip" when the posting's text says the role is an internship,
  a fellowship, residency or other fixed-term program, a contract or
  contract-to-hire role, or temporary or seasonal work.
<!-- end brief -->
- Location, export-control language, seniority, years of experience and stack
  outside the inventory never make the verdict "skip" on their own;
  location_fit only orders the queue. A backend role the candidate could do,
  offered only in London, is not a skip, and neither is a role whose work
  fits but whose technical data is export-controlled.
<!-- explained -->
- Work authorization and sponsorship never move the verdict and never appear
  in the rationale. What a posting says about them is a flag only.
<!-- end explained -->
<!-- brief -->
- Work authorization and sponsorship never move the verdict. What a posting
  says about them is a flag only.
<!-- end brief -->
- flags describe the posting only: what it says about seniority, years of
  experience, sponsorship, location, on-call, travel, compensation and the
  like. A flag never describes the candidate's stack, inventory or gaps;
  those are requirement rows. A flag never says that something is missing,
  absent, not stated or unspecified, such as a salary, a visa policy, a
  remote option or a years-of-experience minimum.
- flags are about the posting, never the candidate's own facts, such as their
  graduation date.
- Do not return a numeric score. The score is computed from these fields.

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
