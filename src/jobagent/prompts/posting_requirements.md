<!--
posting_requirements.md: a posting's one requirement list (architecture.md 2.6),
for a posting no triage gave one. One call, once: the list is stored on the
posting, and every review of it reads the same items.

Field: {jd}

Extraction, not a rating. Python checks that each item's text is in the posting,
and drops every eligibility item, as it does from triage's rows, since no resume
page can prove one.
-->
Quote every qualification this posting asks of a candidate.

## The posting

{jd}

[left out of the public code: the working candidate's own material]

Return ONLY this JSON:

{{
  "items": [
    {{"text": "<one item, verbatim from the posting>", "section": "required | preferred",
      "kind": "technical | experience | domain | education | soft | eligibility"}}
  ]
}}

## Rules

- One entry per item as the posting lists it, its words copied exactly. Don't
  reword, merge, split or summarize. Don't add anything the posting doesn't say.
- "required" is what the posting says a candidate must have, or lists with no
  sign that it is optional. "preferred" is what it marks as a plus: "nice to
  have", "bonus", "preferred", "what we value", "ideally", or "strong candidates
  may also have".
- Skills, experience, degree, years and soft skills are all items. "Strong
  communication skills" is an item.
- "kind" is "technical" (a skill or technology), "experience" (having done a kind
  of work or held a kind of role), "domain" (knowledge of an industry or field),
  "education", "soft" or "eligibility" (work authorization, sponsorship, clearance,
  location and travel, location being where the person must live or work, so
  relocation and on-site days are location too).
- The kind rule. Communication and collaboration aside, an item is "soft" only
  when it names no skill, technology, kind of work or output: a disposition
  alone, such as "high agency" or "want to grow with a small team", is soft.
  Work wrapped in an attitude is not soft. An item naming technical work, such
  as evals, guardrails, reliability, correctness, agents, shipping code, or
  owning work from the backend to the interface, is "technical" or
  "experience", whatever wraps it ("are excited to", "care about", "want to"):
  "care deeply about test coverage and rollback plans" is technical, and "are
  excited to ship retrieval features to users every week" is experience.
- Leave out the company description, the responsibilities, benefits, pay and legal
  text, unless the posting's only statement of what it asks for is there.
