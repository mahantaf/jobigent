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
A business platform he co-founded and worked on from its first line of code to a product serving many companies, above all scaling and monitoring it as usage grew. Closest to founding and early-stage roles, generalist and full-stack roles, product engineering, and work that stresses ownership or growth.
## code_detector
A research study on telling AI-generated code from human-written code, where his own idea, a learned representation of the code's structure, gave the best result. Closest to research and machine learning work: model training and evaluation, embeddings, classifiers, experiments, and work on code models.
## thesis
[left out of the public code: the working candidate's own material]
## kubernetes_move
[left out of the public code: the working candidate's own material]
## reliability
Keeping a platform reliable and highly available on top of outside servers that failed often: answers from its own data, limits per outside server, queues between services, replication at every layer. Closest to reliability engineering, fault tolerance, high availability and uptime work.
## monitoring
Monitoring a system of many services in layers: error tracking, request monitoring from the gateway to the database, server alerts, alert routing, and automatic rollback of a bad deploy. Closest to observability, operations, incident and on-call work.
[left out of the public code: the working candidate's own material]
Not losing a transaction when the outside system that must accept it is down: confirm it locally, retry from a queue, and hand it to a person when the retries run out. Closest to work on payments, orders, queues, retries and delivery guarantees.
## payments
A payment service he designed and built: invoices, settlement between several parties, and refunds after money had already moved. Closest to payments, fintech, billing and money movement work.
## integrations
One API he designed and built in front of many outside systems from several vendors, each with its own protocol, so that his customers' developers integrated once. Closest to work on integrations with external systems and complex APIs, API products that developers build on, connectors, and adapters between protocols.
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
How he builds software with AI coding tools: a design written first, a model as the builder, an independent review of every change. Closest to questions about AI-assisted development and to teams that build this way.
## jobigent_grounding
Keeping text a model writes about a person true. Every sentence is built from a base of verified facts and checked in code. A second model that never saw the writer's reasoning then judges it. Closest to work on grounding, hallucination, guardrails, and verification of generated text.
## jobigent_calibration
[left out of the public code: the working candidate's own material]
## jobigent_cost
[left out of the public code: the working candidate's own material]
## jobigent_jev
Adding a small decision model in front of larger ones. It answers yes or no questions with probabilities. It was measured against his labels in a blind test, and it decides only where it proved reliable. Closest to work on classifiers, filtering, model routing, and rolling a model out behind measurement.
## jobigent_build
Building a whole system with an AI coding agent as the builder. A binding design is written first, and every change gets an independent review. A runner starts builds and reviews by itself. Closest to work on AI-assisted development, coding agents, developer workflow and code review tooling.
## jobigent
[left out of the public code: the working candidate's own material]
## people
His work with customers and with his team: customer meetings from the first day, turning requests into designs, onboarding and mentoring engineers, weekly planning. Closest to roles that stress leadership, mentoring, or engineering done face to face with customers.
