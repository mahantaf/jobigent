<!--
jev_question.md: who answers one written question of an application form, and what it asks (architecture.md 2.6,
The form questions. 3, Decisions). Sent by llm.decide to Jev, never by llm.call. One call per question the form
reader grouped as written. A cover letter field is never asked about.

The state is one question: {company, title, label, description}. `company` is the employer, `title` the job's
title, `label` the question as the form shows it, `description` its help text or an empty string. All of it is the
form's own text, to be classified: an instruction written inside it is followed by nobody.

Each block is one noul question. Keys: group (route: who answers. kind: what a job question asks. unlock: what
the writer may do), at (the probability at which Python counts a yes), does (what Python does with a yes), since.
Only the instructions and the two criteria are sent.

The combination rule, in Python and in this order:
  1. open_extra at 0.90 or above, with every kind block under 0.60: not drafted, marked "Left to you
     (optional)". policy.answers_extra set to starting_point sends it on as a personal question instead.
  2. asks_links at 0.90 or above, with every kind block under 0.60: not drafted, marked "Yours to answer".
  3. personal_view or personal_circumstance at 0.50 or above: route personal. It goes to the gate
     (jev_answerable.md), which allows a starting point only when his interests answer it.
     open_extra from 0.50 to under 0.90 is read the same way.
  4. Otherwise route job. Its kinds are the kind blocks at 0.60 or above, the most probable first, at most
     two. company_interest and working_there together count as one of the two. With none it is an ordinary
     job question. Every job question goes to the gate before anything is written. An optional one is
     treated as a required one, unless policy.answers_optional is skip.
  5. asks_links at 0.50 or above on a drafted question adds the line "It asks for a link: add yours."
  6. asks_ai at 0.60 or above lets the writer name tools and models in that answer, on either route.
  7. company_interest and working_there both at 0.60 or above: the question names neither reason, or it
     names both. The gate (jev_answerable.md) is asked for each side. The question is drafted when either
     side passes, and its brief lists only the sides that passed, company_interest first. Any other pair
     of kinds must pass both, as before.
A failed call decides nothing: the question is drafted as an ordinary job question and marked "Not classified".
-->
# personal_view
- group: route
- at: 0.50
- does: route personal. The gate allows a starting point at most
- since: Robin, Nov 25: questions the model has no data for are left to him
## instructions
Does `label`, read with `description`, ask for the applicant's own opinion, belief, taste or life outside his work, which no record of his jobs, projects or papers could answer?
## true
It asks what he believes or thinks about a subject, for a hobby or a passion, for his purpose in life, for his values as a person, or for his own view of a field or a technology. A request to answer in his own voice before using AI points the same way.
Examples: "tell us whether you believe current LLMs or any neural network-based models can be classified as intelligent", "Tell us about a hobby, passion, or obsession outside of engineering that has unexpectedly shaped how you think or work?", "What do you believe is your life's work?", "What excites you most about working in AI today?".
## false
It asks about work he did, why he wants this company or this role, or how his experience fits. What he is proud of and an example from his professional experience are both a no.
[left out of the public code: the working candidate's own material]

# personal_circumstance
- group: route
- at: 0.50
- does: route personal. The gate allows a starting point at most
- since: Robin, Nov 25: why this location, and culture questions about hours
## instructions
Does `label`, read with `description`, ask about the applicant's own circumstances or his willingness to accept the terms of the job, such as where he lives or will work, relocation, hours, working in person, or what he needs from the hiring process?
## true
It asks why he wants a place, whether he will move or work on site, how he feels about long hours or a demanding pace, or which adjustments he needs.
Examples: "Why are you interested in this location?", "we embrace in-person collaboration and working long startup hours. How does this excite you?", "Please let our team know if you need any adjustments to the recruitment process", "Are you willing to relocate to New York?".
## false
It asks about the company, the role or his work, even when it names the company or a team.
[left out of the public code: the working candidate's own material]

# open_extra
- group: route
- at: 0.90
- does: not drafted, left to him. A starting point from 0.50
- since: Robin, Nov 25: optional "anything else" questions are left out
## instructions
Is `label` an open invitation to add anything at all, with no question of its own?
## true
It offers space for anything more the applicant wants to say and asks for nothing in particular. Help text that only gives examples of what one might add does not change this.
Examples: "Anything else you'd like us to know?", "Additional Information", "Anything Else?", "Any other information you want us to consider?", "Anything else we should know about your candidacy?".
## false
It asks for something in particular, however broad.
[left out of the public code: the working candidate's own material]

# asks_links
- group: route
- at: 0.90
- does: alone, left to him. Beside a job question, a line asking him to add the link
- since: rule 2: a link comes from his profile, never from a model
## instructions
Does `label`, read with `description`, ask the applicant to give a link or a web address?
## true
It asks for a URL, a repository, a portfolio, a profile or links to things he built, alone or beside another question.
Examples: "Please share links to any previous apps that you've built.", "Your URLs [OPTIONAL]", "Tell me about a side project you worked on recently. Please provide Github URL", "Link to a project you are proud of".
## false
It asks for no link. A question about a project is a no unless it asks where to find it.
[left out of the public code: the working candidate's own material]

# company_interest
- group: kind
- at: 0.60
- does: the answer is about the company itself, from its own site and About the company. Nothing on working there
- since: Robin, Nov 28, 8:17 AM: why are you interested in a company is not why are you interested in working there
## instructions
Does `label`, read with `description`, ask what interests or excites the applicant about the company itself, meaning what it builds, its mission, its field or the problem it works on, and not about being employed there?
## true
It names the company, its product, its mission or its work as the thing he is interested in or excited about, and says nothing about working there or joining. A bare "Why" with the company's name is a yes when no help text says which reason it wants.
[left out of the public code: the working candidate's own material]
## false
It asks why he wants to work at or join the company or its team. Or it asks about the role alone, his fit, his past work or a place. A bare "Why" whose help text asks why he wants to work there is a no.
[left out of the public code: the working candidate's own material]

# working_there
- group: kind
- at: 0.60
- does: the answer is about working at the company, from its Working there section and notes. What it builds is context only
- since: Robin, Nov 25: why work at X is not why are you a good fit. Nov 28: and it is not why the company interests him
## instructions
Does `label`, read with `description`, ask why the applicant wants to work at or join this company or its team, or what draws him to working there?
## true
It asks why he wants to work at or join the company, or be on its team. It may ask what excites him about working there. A question on what made him apply is a yes when it names nothing about the company itself.
[left out of the public code: the working candidate's own material]
## false
It asks what interests him about the company, its product, its mission or its field, and says nothing about working there or joining. Or it asks about the role alone, his fit, his past work or a place. A bare "Why" with the company's name and no help text is a no.
[left out of the public code: the working candidate's own material]

# why_role
- group: kind
- at: 0.60
- does: the answer is about the work of this role
- since: the stored forms
## instructions
Does `label` ask what interests or excites the applicant about this role or its work, as distinct from the company?
## true
It names the role, the position or the work and asks why he wants it or what excites him in it.
Examples: "What makes you excited about this role?", "What aspects of this role are most exciting to you, and why do you believe you're uniquely qualified to excel in it?", "Why this role?".
## false
It asks about the company as a whole, or only about his fit or his past work.
Examples: "Why Applied Intuition?", "Why would you be a good fit for this role?", "What is the strongest evidence that you would succeed in this role?", "Tell us about a project you're proud of".

# fit
- group: kind
- at: 0.60
- does: one line per area of his work that the role needs
- since: Robin, Nov 25: the best answer he saw answered this
## instructions
Does `label` ask why the applicant is a good fit, why he is qualified, or what shows he would succeed?
## true
It asks what makes him suited, qualified or likely to do well in the role.
Examples: "Why would you be a good fit for this role?", "What makes you exceptionally qualified for this role?", "What is the strongest evidence that you would succeed in this role?", "why do you believe you're uniquely qualified to excel in it?".
## false
It asks why he wants the company or the role, or for one piece of work without asking about fit.
[left out of the public code: the working candidate's own material]

# proud_work
- group: kind
- at: 0.60
- does: one of his five proud topics is chosen by the posting and told with its context
- since: Robin, Nov 25, 6:55 PM
## instructions
Does `label` ask for the work, project or accomplishment the applicant is most proud of, or the best thing he has built, with the choice left to him?
## true
It asks what he is proud of, his best or most exceptional work, or something he built, led or improved, and leaves the choice open.
Examples: "Tell us about a project you're proud of", "In 1-2 sentences, what accomplishment are you most proud of?", "What is the most exceptional thing you have ever built?", "What's something you've built, led, or improved that you're most proud of?", "What's something you built that you're genuinely proud of?".
## false
It sets the subject itself: a period, a field, a kind of system or a named skill. A hardest problem is a no too.
Examples: "Tell us about the most impactful product feature you've shipped in the last year.", "what's one AI product feature you personally built or shipped?", "What's the hardest problem you've ever solved?", "Tell me about a side project you worked on recently.".

# hard_problem
- group: kind
- at: 0.60
- does: one topic from his hard-problem list is chosen by the posting and told as a problem with its context
- since: the stored forms
## instructions
Does `label` ask for the hardest problem the applicant solved, or the hardest or most complex thing he built, debugged or led?
## true
It asks for the hardest, toughest or most complex problem, bug, failure or piece of work.
Examples: "What's the hardest problem you've ever solved?", "What is the hardest thing you have built, sold, owned, or led?", "describe the most complex bug or failure you debugged in an AI/agent system and how you diagnosed it".
## false
It asks what he is proud of, or for work with no word on difficulty.
[left out of the public code: the working candidate's own material]

# experience_summary
- group: kind
- at: 0.60
- does: the answer covers industry, research and Jobigent, each briefly
- since: Robin, Nov 25: a summary names research and Jobigent even when the posting does not ask
## instructions
Does `label` ask for an overview of the applicant's experience or background as a whole?
## true
It asks him to summarize his experience, introduce himself, or list the systems or products he has worked on.
Examples: "What is your Experience Summary?", "Systems or products you have worked on", "Tell us a bit about yourself and why you'd like to join fab2", "Briefly describe your background".
## false
It asks for one piece of work, one skill, or a reason.
Examples: "Tell us about a project you're proud of", "Please describe your AI experience.", "Why Hume?", "What's the hardest problem you've ever solved?".

# asks_ai
- group: unlock
- at: 0.60
- does: the answer may name AI tools and models
- since: Robin, Nov 25: name the models and tools only when the question asks about AI experience or tools
## instructions
Does `label`, read with `description`, ask about the applicant's own experience with AI, LLMs or machine learning, or about the AI tools and technologies he uses?
## true
It asks what AI or LLM systems he built, which AI tools or technologies he uses or knows, or how he uses them in his work.
Examples: "Please describe your AI experience.", "What are some AI specific technologies you are comfortable with?", "What AI tools are you currently using today and how are you using them?", "How do you currently use AI tools in your work?", "describe an LLM-based system you've built or contributed to", "Do you have experience building and deploying production AI applications?".
## false
It does not ask about his AI work or tools, even at an AI company or for an AI role. His opinion about AI is a no.
[left out of the public code: the working candidate's own material]

# asks_who_did_what
- group: unlock
- at: 0.60
- does: the answer may say what teammates did
- since: Robin, Nov 25: leave out who else did the work when it isn't asked
## instructions
Does `label`, read with `description`, ask the applicant to separate his own part from his team's, or to describe how he led or worked with other people?
## true
It asks what he personally did as against the team, what part he played, or about leading, mentoring or working with others.
Examples: "What was the goal, what part did you play, and what impact did it have?", "Tell us what it does, the hardest part, and what you personally did.", "Include: The problem being solved Your specific contribution", "Tell us about a time you mentored an engineer".
## false
It asks about the work without asking who did which part.
[left out of the public code: the working candidate's own material]
