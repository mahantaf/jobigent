<!--
jev_level.md: is one job posting for an engineer early in his career (architecture.md 2.6, The form questions,
[left out of the public code: the working candidate's own material]
Sent by llm.decide to Jev, never by llm.call. At most one call per posting, and only when triage read the level
as at target or did not read it.

The state is {title, requirements}. `title` is the job's title. `requirements` is the Qualifications section as
jev_sections.md labelled it, cut to 2,500 characters, or the posting's first 2,500 characters when it has no
sections.

One block. Python counts a yes at 0.60 or above. A failed call decides nothing.
-->
# early_career
- at: 0.60
[left out of the public code: the working candidate's own material]
## instructions
Is the job in `title` and `requirements` open to an engineer early in his career, meaning a new graduate or a junior engineer, or anyone with about two years of experience or fewer?
## true
The title names an early level, or the requirements ask for about two years or fewer. Requirements that welcome new graduates are a yes. A range that starts at two years or under is a yes. A title with no level is a yes when the years asked are that low.
For example "Software Engineer, New Grad", "Junior Backend Engineer", "Software Engineer (Junior/Intermediate)", "Software Engineer I", "Associate Software Engineer", and requirements that say "At least 2 years of experience" or "1 to 2 years of experience".
## false
The title names a senior level or above, or the requirements ask for three years or more. A title with no level is a no when the posting states no years and describes senior scope.
For example "Senior Software Engineer", "Staff Engineer", "Lead Backend Engineer", and requirements that say "3+ years of professional experience" or "4+ years shipping production systems".
