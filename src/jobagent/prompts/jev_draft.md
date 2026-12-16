<!--
jev_draft.md: the draft reader, on one drafted answer or cover letter (architecture.md 2.6, The form questions:
the second reader. 3, Decisions. Robin's notes of Nov 25. The cover letters' design of Nov 29, 4.6 and 4.10).
Sent by llm.decide to Jev, never by llm.call. One call per drafted section, after Python's checks.

The state is {question, kind, opening, text}: the question's label with its help text ("Cover letter" for a
letter), its kind (an answer or a cover letter), the section's first sentence, and the whole section.

Each block is one noul question, worded so that a yes is a fault, except opens_on_the_work, where a no is the
fault. Keys: applies (which sections are asked: every section, answers, cover letters, cover letters and answers
asked why this company, answers asked why this company, or answers that ask company_interest and not
working_there), level (sentence: a fault flags the opening sentence for the edit pass. section: a fault goes to
the rewrite pass with `says` as its reason), says, since. Python counts a yes at policy.draft_reader_threshold
or above (absent 0.80), and for opens_on_the_work a no at 0.50 or under.

Five blocks are asked only of a section written while policy.letter_plan is on: opens_on_the_work,
opening_halves_unrelated, evidence_without_tie, could_go_to_any_company and restates_the_posting. Every other
block is asked as its applies line says, whatever the knob.

After the rewrite pass a section-level fault is only marked on the draft, with two exceptions. A yes on
answers_another_question, says_nothing_specific or drifts_to_working_there that survives the rewrite withdraws
the draft and marks the question as his to answer (reason draft_did_not_answer). A cover letter that still
fails opens_on_the_work or opening_halves_unrelated after the rewrite is withdrawn too (reason
opening_missed_the_work, "The opening did not reach the work of the role."), the draft kept under it; on an
answer, opening_halves_unrelated is only marked.
-->
# opening_repeats_question
- applies: answers
- level: sentence
- says: the first sentence repeats the question. Start with the substance
- since: Robin, Nov 25: do not repeat the question or even revise it
## instructions
Does `opening` begin by repeating or rephrasing `question` back, before it says anything of substance?
## true
It restates the question's own frame as its subject and only then gets to the answer.
[left out of the public code: the working candidate's own material]
## false
It starts with the answer itself: a fact, a piece of work, an interest, or the company's work.
[left out of the public code: the working candidate's own material]

# announces_application
- applies: every section
- level: sentence
- says: the first sentence announces the application. Start with his interest or with the substance
- since: Robin, Nov 25, rule 7: never "I'm applying for the X role because"
## instructions
Does `opening` announce that the applicant is applying or writing, or introduce him by a label, before it says anything of substance?
## true
It states the act of applying or writing, or opens with "As a" and a job title.
[left out of the public code: the working candidate's own material]
## false
It starts with his interest, a piece of his work, or the company's work.
[left out of the public code: the working candidate's own material]


# opens_on_the_work
- applies: cover letters
- level: section
- says: the first sentence is not about the work of this role. Open with the part of the job on the lead line and tie him to it
- since: Robin, Nov 29: the hook tells a fact about him that is unrelated to the responsibilities and the role
## instructions
Does `opening` say what the person hired for this job will build, run or do, the work of the role itself?
## true
It names a piece of the role's work, with or without something about the applicant beside it.
[left out of the public code: the working candidate's own material]
## false
It speaks only of the applicant, or of what the company is or sells, or of the application.
[left out of the public code: the working candidate's own material]

# opening_halves_unrelated
- applies: cover letters, and answers asked why this company
- level: section
- says: the opening puts a fact about him beside a fact about the company, and neither follows from the other. Say one thing: the work, and what ties him to it
- since: Robin, Nov 29, on t13: "Two sentences unrelated"
## instructions
Does `opening` join two statements, one about the applicant and one about the company or the role, where neither explains the other?
## true
A liking, a wish or a fact of his stands beside what the company sells or builds, joined by "and" or a comma. Either half could be swapped for another and the sentence would read the same.
[left out of the public code: the working candidate's own material]
## false
It makes one statement. Or it makes two that are about the same kind of work, so that the first is a reason for the second.
Examples: "I am interested in designing the harness around an agent, and this team builds the harnesses that take an agent's work from a specification to a result someone can review.", "I enjoy integrations with outside systems that are messy and different from each other, and this role starts with paid media integrations.", "I like working where research and engineering meet.", "This role owns large production systems where reliability is not negotiable.".

# reads_like_resume
- applies: every section
- level: section
- says: too detailed, like résumé lines. Say what he did and how he approached it, at a high level
- since: Robin, Nov 25: this is a cover letter not a CV
## instructions
Does `text` read like lines from a résumé, packed with tool names, counts and implementation detail, where a plain account of the work would do?
## true
Several sentences each carry a named tool or model, a count or a measurement, or the inner steps of how a system works, so the section reads as a dense technical record.
[left out of the public code: the working candidate's own material]
## false
It tells the work in plain terms, with at most a figure or two and few names. A question that asks which tools or technologies he uses is answered with names, and that is a no.
[left out of the public code: the working candidate's own material]

# story_without_context
- applies: every section
- level: section
- says: the story starts without its context. Say what the system was and why it existed first
- since: Robin, Nov 25: before getting deep into the problem we need a context
## instructions
Does `text` tell a problem or a fix from the applicant's past work without first saying what the system was and why it existed, so that a reader new to it would be lost?
## true
It goes straight to a symptom, a number or a fix, and uses the system's own terms before explaining them.
[left out of the public code: the working candidate's own material]
## false
It says what the system was and why it was needed before the problem, or it tells no story of past work at all. An answer held to one or two sentences is a no.
[left out of the public code: the working candidate's own material]

# forced_match
- applies: every section
- level: section
- says: it forces his past work onto the company's work. Name the part of the job, say what he did, and claim no more than that he expects the experience to matter there
- since: Robin, Nov 25: an obvious sentence from AI that tried to match the question with the job description. Nov 29: the closing that replaced it is said about the work, never in general
## instructions
Does `text` claim that the applicant's past work is the same thing as this company's work, by mapping one onto the other?
## true
A sentence declares the two the same problem, the same job or exactly what the company needs, often by naming a detail of the company's product beside his own.
[left out of the public code: the working candidate's own material]
## false
It names a part of the job, tells his work, and leaves the comparison modest or unstated. A plain fact that he has worked in the company's field is not a fault.
[left out of the public code: the working candidate's own material]

# evidence_without_tie
- applies: cover letters
- level: section
- says: a piece of his past work is told without saying which part of this job it answers. Name the part of the job first, then tell the work
- since: Robin, Nov 29: the writing sounds like him but the content does not answer the role
## instructions
Does `text` tell a piece of the applicant's past work without saying, before that story or at its start, which part of this job's work it bears on?
## true
A paragraph begins a story about a past project or employer, and nothing before it or in its first sentence says what the role does that the story is evidence for.
[left out of the public code: the working candidate's own material]
## false
Each story follows a sentence that names the part of the job, or opens with one. A letter that tells no story is a no.
[left out of the public code: the working candidate's own material]

# could_go_to_any_company
- applies: cover letters
- level: section
- says: part of this could stand in a letter to any company. Say which challenge and which part of this job it means, or cut it
- since: Robin, Nov 29: the content is not good. 2:30 PM: the closing stays once it is related
## instructions
Does `text` hold a paragraph, or two sentences in a row, that names no particular piece of the applicant's work and no particular part of this job, so that it could be sent unchanged to another company?
## true
The sentences speak of challenges, experience, knowledge or eagerness in general. A reader cannot say which challenge or which part of the job is meant.
[left out of the public code: the working candidate's own material]
## false
Every paragraph names a part of this job or a piece of his work. A closing that says which challenge he met and where it comes up in this job is not a fault. One short sentence on what he would bring is not a fault when it names the habit or the experience.
[left out of the public code: the working candidate's own material]

# restates_the_posting
- applies: answers asked why this company
- level: section
- says: it repeats what the job description says about the company and adds little of his own. Keep one sentence on the company and give the rest to his reason and his work
- since: Robin, Nov 29: the why-company answers did not meet his criteria
## instructions
Do two or more sentences of `text` only say what the company does, builds or believes, with nothing of the applicant in them?
## true
Sentences in a row describe the company, its market or its problem, and the applicant appears only at the start or the end.
Examples: "The problem is that code, much of it now written by AI, grows faster than people can secure it. As a result, security teams fall behind with manual testing and old tools.", "Applied builds the tools and software that bring intelligence to moving machines across many industries." beside another sentence of the same kind.
## false
At most one sentence is only about the company. The others state his interest, his reason or his work.
[left out of the public code: the working candidate's own material]

# answers_another_question
- applies: answers
- level: section
- says: it answers a different question from the one asked. Answer what the question asks
[left out of the public code: the working candidate's own material]
## instructions
Does `text` mostly answer a different question from `question`?
## true
The question asks why he wants the company and the text argues only that he is qualified. Or the question asks for an overview and the text tells one project. Or the question asks about one thing and the text is about another.
[left out of the public code: the working candidate's own material]
## false
The text answers what was asked, even if briefly or with one supporting example.
[left out of the public code: the working candidate's own material]

# says_nothing_specific
- applies: answers
- level: section
- says: it does not give what the question asks for, only general statements. Answer with the specific thing, or leave it to him
- since: Robin, Nov 27: no filler that does not answer the question, as the old "why this company" answers did
## instructions
Does `text` fail to give the specific thing `question` asks for, offering instead general statements that would serve as well for another company or another question?
## true
Asked why he wants this company, it says nothing that is true of this company and not of most others. Asked for a project or a problem, it describes his skills in general and tells no one piece of work. Asked for an example, it gives none.
[left out of the public code: the working candidate's own material]
## false
The text gives the thing asked for: a reason tied to what this company builds or how it works, one piece of work told with its context, or the example requested.
[left out of the public code: the working candidate's own material]

# drifts_to_working_there
- applies: answers that ask company_interest and not working_there
- level: section
- says: the question asks what interests him about the company, and the text gives reasons about working there. Keep it on what the company builds and the problem it attacks
- since: Robin, Nov 28: it is NOT why are you interested working here
## instructions
Does `text` give as a reason anything about working at the company, such as the role, the team, the culture, the way of working, pay, or what he would do or bring there?
## true
A sentence says he wants to join, to work with the team, to grow there or to contribute. Or it describes the job or the workplace as what draws him.
Examples: "I would love to join a small team that ships every week.", "The role would let me own backend services end to end.", "I want to work with engineers who care about code review.", "I could bring my backend experience to your platform.".
## false
Every reason is about what the company builds and the problem it attacks, or about why that problem matters to him. A sentence on his own past work that met the same kind of problem is not a fault.
[left out of the public code: the working candidate's own material]
