<!--
requirement_split.md: requirement extraction's quoted split (architecture.md 2.6, "Requirement extraction";
build 7.5), for a line labelled item_multi, one line holding several qualifications, and for a sentence of one a
split left uncovered. Every piece is quoted word for word from the line, and code checks it; nothing is reworded.
The cut rule (Robin, Nov 8): a piece is a whole sentence, never part of one. The Nov 8 counting rules too: only
qualifications a candidate could hold are pieces. Each piece answers its own section; code verifies its quote in the
piece. Every example company is invented.
-->
Quote each separate qualification in this line of a job posting, word for word, one piece each. Don't reword,
merge, summarize or add anything. A piece is a whole sentence: one sentence naming several skills, tools or areas is
one piece, whether "and" or "or" joins them, and a years or degree minimum inside it stays in it; a label with its
explanation is one piece; a sentence whose own words make it wholly optional ("Experience with Rust is a plus.") is its
own piece. Leave out sentences that ask for nothing a candidate could hold: duties, descriptions of the work, the team
or the company, and any sentence about location, onsite or hybrid days, travel, time zone, remote work or work mode,
which is never a requirement. If the line asks for nothing a candidate could hold, return an empty list.

Each piece also answers "section": "preferred" when the piece's own words make it wholly optional, quoting those words
in "section_quote" ("is a plus"); otherwise "required" with an empty quote. A mark on one part of a piece ("AWS,
ideally EKS") keeps it required.

The line:

{line}

[left out of the public code: the working candidate's own material]
join our on-call rotation from our Denver office. Experience mentoring is a plus." gives two pieces, the duty and the
office left out:
[left out of the public code: the working candidate's own material]

Reply with JSON only:
{{"items": [{{"text": "<a piece, word for word from the line>", "section": "required | preferred", "section_quote": "<the piece's own words, or empty>"}}]}}
