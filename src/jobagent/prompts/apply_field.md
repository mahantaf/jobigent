<!--
apply_field.md: which profile key answers each form field the fixed table doesn't know (architecture.md 2.7,
"Where each answer comes from"; step 9). One call per fill, for every field the profile table and the answer bank
left open. The model sees each field's label, type and options and the profile's key names, never a value: Python
reads the value of the key it names, checks it against the options and the legal rule, and parks when it can't.
-->
These are questions from a job application form. For each one, name the single key of the candidate's profile
whose value answers it exactly, or answer with an empty key when no key does.

Rules:
- Name a key only when its value is the answer itself, not a hint toward one. "LinkedIn Profile" is answered by a
  LinkedIn key; "How did you hear about this job?" is answered by no key.
- A question about the candidate's preferences, plans, history with this company, compensation, location
  preferences or experience with a tool is answered by no key unless a key names exactly that.
- Never name a key for a question about work authorization, sponsorship, citizenship or clearance: those are not
  yours to answer.
- Give one plain reason line per question, then the key. The key must be one of the names listed, written exactly.

The profile's keys:

{profile_keys}

The questions, each with its key, label, type and options:

{fields}

Answer every key exactly once, in this order: {order}

Reply with JSON only:
{{"fields": [{{"key": "<the question's key>", "reason": "<one line>", "profile_key": "<a key from the list, or empty>"}}]}}
