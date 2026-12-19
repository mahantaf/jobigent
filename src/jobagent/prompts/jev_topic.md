<!--
jev_topic.md: which piece of the applicant's work is closest to one section of a job posting (architecture.md 2.6,
The form questions: the topic. 3, Decisions. Robin, Nov 25, 6:55 PM, and Nov 27 on the order of precedence). Sent
by llm.decide to Jev, never by llm.call. One call per section read, at most three per choice.

The state is {title, section, text, question}: the job's title, which section of the posting `text` is
(responsibilities, about_role or qualifications, as jev_sections.md labelled it, or posting when it has no
sections), that section's text cut to 2,500 characters, and the question's label with its help text ("Cover
letter" for a letter).

One question, `topic`. Each section after the instructions is one option, named as config/topics.yaml names its
topic with underscores, its text the criteria sent for it, in this order. The options are every topic of the
file. A test holds the two lists equal, and a new topic needs its option written here by Fable.

[left out of the public code: the working candidate's own material]
`integrations`, `jobigent_grounding` and `jobigent_build` are gone with their topics. `northwind` and `jobigent` are
context and say so. `thesis`, `payments`, `research` and `people` keep their options because their topics stay in the
file, off, and Python never keeps an option whose topic is off.

Python reads the probability of each option, keeps the candidates the question's kind allows, and applies the
order of precedence: responsibilities first, then about_role, then qualifications. A section decides when its
first candidate is at 0.50 or above and leads by 0.15. Otherwise the candidates within 0.15 of the first go on
to the next section. The full rule is in the design, section 3.3.
-->
## instructions
The state is one job: its `title`, one part of its posting (`text`, and `section` says which part it is), and a `question` its application form asks. An applicant will answer with one piece of his own past work. Choose the piece whose kind of work is closest to what `text` says. Judge only by `text`. Judge by the work it describes, not by the company's industry.
## availability_scheduler
A scheduler that kept data from many slow outside servers fresh in his company's own store, and how he redesigned it when the data outgrew it: he studied the usage data and split the scheduler into tiers. Closest to backend and data work: pipelines, caching, scheduling, synchronization, performance, and decisions made from data.
## poller
The first design of that scheduler: it fetched data from weak third-party servers and set its own pace from their response time, so it never overloaded them. Closest to work on integrations with outside services, rate limits, backpressure, and systems that must stay fast on top of slow ones.
## microservices
[left out of the public code: the working candidate's own material]
## northwind
[left out of the public code: the working candidate's own material]
## code_detector
A research study on telling AI-generated code from human-written code, where his own idea, a learned representation of the code's structure, gave the best result. Closest to research and machine learning work: model training and evaluation, embeddings, classifiers, experiments, and work on code models.
## thesis
[left out of the public code: the working candidate's own material]
## kubernetes_move
[left out of the public code: the working candidate's own material]
## monitoring
Monitoring a system of many services in layers: error tracking, request monitoring from the gateway to the database, and routing each alert to the right engineer. Closest to observability, operations, incident and on-call work.
## payments
A payment service he designed and built: invoices, settlement between several parties, and refunds after money had already moved. Closest to payments, fintech, billing and money movement work.
## panels
[left out of the public code: the working candidate's own material]
## research
His published research as a whole: five papers on software testing, accessibility and LLMs applied to software engineering. Closest to roles that ask for research experience or publications in general, with no one project fitting better.
## Marlpit
[left out of the public code: the working candidate's own material]
## prompting_in_the_wild
[left out of the public code: the working candidate's own material]
## Gannet
[left out of the public code: the working candidate's own material]
## accessible_codegen
[left out of the public code: the working candidate's own material]
## ai_tools
How he builds software with AI coding tools: a model as the builder, with the design and the review kept for himself. Closest only when `question` asks how he uses AI tools or builds with them. It is never the closest piece for a cover letter.
## jobigent_calibration
[left out of the public code: the working candidate's own material]
## jobigent_cost
[left out of the public code: the working candidate's own material]
## jobigent_jev
Adding a small decision model in front of larger ones. It answers yes or no questions with probabilities. It was measured against his labels in a blind test, and it decides only where it proved reliable. Closest to work on classifiers, filtering, model routing, and rolling a model out behind measurement.
## jobigent
What his own LLM system is: an end-to-end job application platform with a person in control of every step, which he designed and built with an AI coding agent. It is background and tells no single piece of work. Closest only when `text` asks for applied AI, agents or LLM applications in general, and none of the three pieces of that system above is closer.
## people
His work with customers and with his team: customer meetings from the first day, turning requests into designs, onboarding and mentoring engineers, weekly planning. Closest to roles that stress leadership, mentoring, or engineering done face to face with customers.
