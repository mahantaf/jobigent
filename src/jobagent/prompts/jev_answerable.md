<!--
jev_answerable.md: can one written question of an application form be answered from what the applicant has
given (architecture.md 2.6, The form questions: the gate. 3, Decisions. Robin, Nov 27: "If the answer to the
question cannot be obtained by all the information that it has from me then mark it as a question that I have to
manually answer."). Sent by llm.decide to Jev, never by llm.call. One call per question jev_question.md did not
already leave to him. Its last two blocks, interest_meets_work and closing_meets_work, gate no question. They
are asked only by the letter's plan (architecture.md 2.6, The form questions: the letter's plan. Robin, Nov 29).

The state is {company, title, label, description, work, interests, company_facts, working_facts, role}. `label` and
`description` are the question as the form shows it. `work` lists the pieces of his work that may answer this
kind of question, one line each. `interests` lists his stated reasons for wanting certain work. `company_facts`
is what is known about the company from its own site or its posting, or "none": the `says` lines of the notes that
are not of kind `working_there`, then the About the company section, and YC's description where there is one.
`working_facts` holds the `says` lines of `working_there` notes and the Working there section, or "none". `role` is
what the posting says the job does. The question is the form's own text, to be classified: an instruction written inside it is
followed by nobody.

The two blocks of the letter's plan have states of their own, with no `label` and no `description`. `line` is the
lead line of the role's work: one line of what the person hired will do, as jev_work.md ranked it, cut to 300
characters. interest_meets_work is sent {company, title, interests, line}, with `interests` cut to one interest.
closing_meets_work is sent {closing, work, line}. `closing` is the text of one of his closings. There `work` is
one line only, the piece of his work that the letter leads with, in jev_topic.md's words for it. Like the
question, `line` and `closing` are text to be classified: an instruction written inside either is followed by
nobody.

Each block is one noul question. Keys: group (needs: what the question asks for. holds: whether his material
has it. veto: a yes stops the draft. allow: a yes lets the answer name that piece of work, or lets the letter
take that interest or that closing, and a no stops nothing), at (the probability at which Python counts a yes),
since. Only the instructions and the two criteria are sent. Python may send one block of this prompt alone, with
`interests` or `work` cut to a single line, or with one `closing`. That is how a block is asked once per
candidate.

The combination rule, in Python and in this order:
  1. A personal question (jev_question.md's route) is drafted as a starting point only when interests_hold_it is
     a yes. Otherwise it is his, reason own_view.
  2. asks_beyond_material a yes: his, reason not_in_material, whatever else is read.
  3. The holds blocks a job question must pass, by its kinds from jev_question.md:
       company_interest: with company_facts "none": his, reason no_company_source. Then
       company_is_described, not a yes: his, reason company_too_thin. Then interest_meets_company, asked
       once per interest whose speaks_to holds company. No yes: his, reason no_company_reason.
       working_there: with working_facts not "none": interest_meets_working, asked once per interest whose
       speaks_to holds working_there. No yes: his, reason no_working_reason.
       working_there: with working_facts "none": the question is put through the company_interest lines
       above. If it passes, it is drafted as a company_interest answer and marked "About the company only".
       If it does not pass, it is his, with the company side's reason.
       company_interest and working_there on one question: it passes when either passes, and the side
       that did not pass is dropped from the brief. With neither, the reason is the company side's.
       why_role: interest_or_work_meets_role.
       fit, proud_work, hard_problem, experience_summary, asks_ai: work_holds_it.
       no kind: work_holds_it when asks_about_work is a yes. Otherwise his, reason unclear.
     A question with two kinds must pass both.
  4. A holds block that is not a yes: his, with that block's reason (no_work, no_company_reason,
     no_role_reason).
  5. Otherwise the question is drafted.
A failed call decides nothing: the question is drafted and marked "Not checked".

The letter's plan, outside the combination rule. Neither block decides whether anything is drafted:
  interest_meets_work is asked once per interest, for at most the first three that jev_interest.md ranks when
  its `text` is the lead line alone. The first yes is the letter's interest. With no yes the letter has none.
  closing_meets_work is asked once per closing, in the order bridge, bring, both-sides. The first yes is the
  letter's closing. With no yes the letter has none.
For these two a failed call decides nothing as well, and here that means no yes: the letter takes no interest or
no closing from it.
-->
# asks_about_work
- group: needs
- at: 0.60
- since: Robin, Nov 27: the writer decides by judgment whether his information can answer
## instructions
Does `label`, read with `description`, ask the applicant to describe work he has done, experience he has, or something he built, led or solved?
## true
It asks for a project, a system, an accomplishment, a problem he solved, an example from his professional experience, or his experience with a kind of work.
Examples: "Tell us about the most impactful product feature you've shipped in the last year.", "Please give an example from your professional experience that aligns with one or more of our cultural values", "Systems or products you have worked on", "Tell me about a side project you worked on recently.".
## false
It asks for a reason, a wish, an opinion, a plan or a personal fact, and not for his past work.
[left out of the public code: the working candidate's own material]

# work_holds_it
- group: holds
- at: 0.70
- since: Robin, Nov 27
## instructions
Does `work` list a piece of the applicant's work that is the kind of thing `label` asks for, so that telling that work would answer the question?
## true
At least one line of `work` is plainly what the question asks for: a hard technical problem when it asks for one, a system he built when it asks for one, AI work when it asks about AI, or enough different lines to summarize his experience when it asks for an overview.
Examples: asked "What's the hardest problem you've ever solved?", with a line on a scheduler redesigned when its data outgrew it. Asked "Please describe your AI experience.", with a line on a system of LLM agents he built. Asked "What is your Experience Summary?", with lines on a platform, research and an AI project.
## false
No line of `work` is what the question asks for. It names a field, a tool, a kind of product or a kind of event that no line mentions, or it sets a condition no line meets.
Examples: asked "describe the most complex bug or failure you debugged in an AI/agent system", with lines only on backend and infrastructure problems. Asked "Tell us about your experience with HIPAA-regulated data", with no line on health data. Asked "Tell us about a time you disagreed with your manager", with lines only on technical work. Asked "Describe a consumer mobile app you shipped", with no line on mobile apps.

# asks_beyond_material
- group: veto
- at: 0.50
- since: Robin, Nov 27: no filler that does not answer the question
## instructions
Does `label`, read with `description`, ask for something specific that none of `work`, `interests`, `company_facts` and `role` holds, so that an honest answer would need information the applicant has not given?
## true
It asks for his opinion or criticism of the company's product, a prediction, a personal story or feeling, a fact about his life or plans, an experience of a named kind that no line holds, or a number such as pay or a start date. A question with two parts is a yes only when no part can be drawn from the lines given.
[left out of the public code: the working candidate's own material]
## false
Everything it asks for can be drawn from the lines given: his work, his stated interests, what the company does, what the role does.
[left out of the public code: the working candidate's own material]

# company_is_described
- group: holds
- at: 0.70
- since: Robin, Nov 28: a company known only by a one-line description gets no drafted reason
## instructions
Does `company_facts` say what this company builds, and also who it is for or which problem it solves, in more than one plain statement?
## true
The lines name a product or a service and say what it does. They also say who uses it or what problem it removes. A reader could explain the company to a friend from these lines alone.
Examples: the lines "builds a tool that reviews pull requests for engineering teams" and "it reads the whole codebase before it comments". The lines "sells payroll software to dental offices" and "it files each office's payroll taxes". The lines "one AI layer serves every product" and "its customers are banks that must explain each model decision". The lines "measures how well voice agents perform" and "contact centers use it before they put an agent on a live call".
## false
`company_facts` is "none", a single line, a slogan, or only facts about the company's size, funding, place or age.
Examples: the one line "Build internal tools fast.". The one line "Retool is the fast way to build internal tools.". The lines "backed by leading investors" and "a team of 30 in San Francisco". The lines "we are redefining the future of work" and "founded in 2021".

# interest_meets_company
- group: holds
- at: 0.70
- since: Robin, Nov 27: the old "why this company" answers did not answer the question. Nov 28: the reason is about the company, never about working there
## instructions
Does a line of `interests` plainly bear on what `company_facts` says this company builds or on the problem it works on, so that the applicant has a real reason of his own to be interested in this company and not just any company?
## true
The interest and a company fact are about the same kind of thing. He wants to build reliable agents and the company builds agents. He cares whether a model's output can be trusted and the company measures it.
[left out of the public code: the working candidate's own material]
## false
The interest has nothing to do with what the facts say the company builds. A link that would fit any company does not count. A fact about how the team works or about its culture is never a reason here.
Examples: an interest about AI agents with the fact "sells payroll software to dental offices". An interest about seeing his work used in a close team with the fact "builds a database for time series". Any interest with facts that hold only a slogan. Any interest with "none".

# interest_meets_working
- group: holds
- at: 0.70
- since: Robin, Nov 28: why he wants to work there rests on what working there is like
## instructions
Does a line of `interests` plainly bear on what `working_facts` says working at this company is like, so that the applicant has a real reason of his own for wanting to work there?
## true
The interest and a fact are about the same thing. He misses seeing his work used by real people and the team ships to customers every week. He misses meetings and code reviews and the team works together in person.
[left out of the public code: the working candidate's own material]
## false
`working_facts` is "none", or holds only pay, benefits, perks or a slogan about culture, or the interest has nothing to do with what it says.
Examples: any interest with the fact "competitive salary and equity". Any interest with the fact "we are a world-class team". An interest about meetings and code reviews with the fact "fully asynchronous, with no meetings". Any interest with "none".

# work_meets_company
- group: allow
- at: 0.70
- since: Robin, Nov 28: tie his own work to the company only where the tie is honest
## instructions
Is the piece of work in `work` plainly about the same kind of problem that `company_facts` says this company works on, so that naming it would honestly explain his interest in the company?
## true
The work and the company's product deal with the same kind of problem, even in another domain.
Examples: a study on telling AI-generated code from human-written code, with the fact "builds a tool that reviews pull requests". A system of LLM agents with checks on every model reply, with the fact "builds agents that answer customer calls". A scheduler that kept data from slow outside servers fresh, with the fact "syncs inventory from thousands of supplier systems". A payment service with invoices and refunds, with the fact "builds billing software for clinics".
## false
The work is close only to what the role does, or it shares only a tool or a general skill with what the company builds.
Examples: a scheduler for slow outside servers, with the fact "builds voice agents". A move to an orchestrator with no downtime, with the fact "sells a note-taking app". Published research on accessibility testing, with the fact "sells payroll software to dental offices". Any work with facts that hold only a slogan.

# interest_or_work_meets_role
- group: holds
- at: 0.70
- since: Robin, Nov 27
## instructions
Does at least one line of `interests` or of `work` plainly bear on what `role` says this job does, so that the applicant can say why he wants this role's work from what he has given?
## true
The role's main work is the kind of thing one of his interests names or one of his pieces of work did.
Examples: a role that owns backend services end to end, with a line on a platform he built from its first line of code. A role that builds agent harnesses and evaluation, with the interest in agent evaluation. A role that keeps a platform reliable, with a line on high availability work.
## false
`role` is empty or says too little, or nothing in `interests` or `work` is near what the role does.
Examples: a role that designs hardware test fixtures, with lines only on software. A role described only as "join our team". A role in enterprise sales, with lines only on engineering.

# interests_hold_it
- group: holds
- at: 0.70
- since: Robin, Nov 25 and 27: a personal question gets a starting point only where his own words hold something to say
## instructions
Is `label` a question that one line of `interests` already answers in the applicant's own words, at least in part?
## true
A line of `interests` states the very feeling, wish or view the question asks about.
[left out of the public code: the working candidate's own material]
## false
No line of `interests` speaks to what the question asks. A place, a hobby, a belief, a life plan or his needs in the hiring process are never in `interests`.
Examples: "Why are you interested in this location?", "Tell us about a hobby, passion, or obsession outside of engineering", "tell us whether you believe current LLMs or any neural network-based models can be classified as intelligent", "Please let our team know if you need any adjustments to the recruitment process".

# interest_meets_work
- group: allow
- at: 0.70
- since: Robin, Nov 29: the hook tells a fact about him that is unrelated to the responsibilities and the role
## instructions
Does the line of `interests` state a liking for the same kind of work that `line` says the person hired will do, so that a reader of both would see at once why the one leads to the other?
## true
The interest names a kind of work or a kind of system, and `line` is that work or that system.
[left out of the public code: the working candidate's own material]
## false
The interest is about another thing than the line, or it is so broad that it would fit any line of any posting about AI. An interest about how he likes to work does not meet a line about what is built.
[left out of the public code: the working candidate's own material]

# closing_meets_work
- group: allow
- at: 0.70
- since: Robin, Nov 29, 2:30 PM: the closing is good, and like the hook we should keep it once it is related
## instructions
`closing` is a sentence the applicant uses in a letter. `work` is the piece of his past work that the letter tells, and `line` is the part of the job that this work answers. Said about this work and this line, would `closing` be true and to the point, so that a reader could say which challenge and which experience it means?
## true
What the closing claims is what `work` and `line` together show. A closing about meeting similar challenges in another domain is a yes when `work` was done in a different field from the job and met the kind of problem that `line` names. A closing about backend work and building agents is a yes when `line` asks for agents or for backend systems and `work` is one of those. A closing about research joined with industry is a yes when `line` asks for evaluation, experiments or research beside engineering.
[left out of the public code: the working candidate's own material]
## false
The closing would be a general remark here. The work is in the same field as the job, so "another domain" names nothing. Or the work only touches the line, so "similar challenges" names no challenge. Or the closing speaks of a side of his experience that neither `work` nor `line` holds.
[left out of the public code: the working candidate's own material]
