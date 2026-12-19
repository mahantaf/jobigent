<!--
jev_evidence.md: which piece of the applicant's work shows that he has done one line of a job posting
(architecture.md 2.6, The form questions: evidence for each line. 3, Decisions. Robin, Nov 29: the content
must answer the responsibilities). Sent by llm.decide to Jev, never by llm.call. One call per line, at most
eight lines a posting, the core lines first.

The state is {title, line}: the job's title and one line of the role's work as jev_work.md ranked it, cut to
300 characters. About the role is not sent (Fable, Nov 30: with it, a general line took the topic of the
posting around it).

One question, `evidence`. The options are every option of jev_topic.md, word for word and in its order, and
then `none`. A test holds the topic options of the two files equal, so an option Fable writes for a new
topic in jev_topic.md serves both. The instructions name the whole project and its parts by their options,
and a test holds every option they name to be an option of this file.

Python keeps the candidates that are on and scales their probabilities with `none` among them. When the
first candidate is a whole project (`jobigent`), its parts' probabilities are added to it, and the first part
is the line's topic when it is at 0.20 or above. A line is answered when that sum, or the first topic's own
probability, is at 0.45 or above and above `none`. Fixed on the regression rows of Nov 30.
-->
## instructions
The state is one job's `title` and one line of what the person hired will do (`line`). An applicant wants to show a hiring manager that he has done the work in `line`. Choose the piece of his past work that shows it best: the one where he did the same kind of task on the same kind of system, even in another industry. Judge by `line` alone. The title only tells you what the words of the line mean, and a piece is never chosen because it fits the title. Six of the pieces are one project. `jobigent` is the whole system, and `jobigent_grounding`, `jobigent_calibration`, `jobigent_cost`, `jobigent_jev` and `jobigent_build` are its parts. When the line is about the kind of work one part names, choose that part: checking what a model writes, evaluation against labels or test sets, the cost of inference, a classifier or a router, or building software with coding agents. Choose `jobigent` when the line is about building agents, an agent platform or an LLM application as a whole. Choose `none` when no piece shows it. Do not stretch. A piece that shares only a word, a tool, a general skill or the word AI with the line does not show it.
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
A published LLM pipeline that turns transcripts of recorded test sessions into structured issue reports. It runs the model several times and merges the results to handle its changing answers, and it was measured against human annotators. Closest to work on LLM pipelines over transcripts or documents, structured output, prompt design, and measuring a model's output against people.
## prompting_in_the_wild
[left out of the public code: the working candidate's own material]
## Gannet
[left out of the public code: the working candidate's own material]
## accessible_codegen
A published study of whether LLMs write accessible web code, compared with human-written code from real web projects, for which he wrote all of the implementation. Whole generated files mostly failed to render, so he wrote a parser that splits each file into blocks and regenerated them block by block with several models. He compared prompting techniques, then helped build a loop in which a second model checks the generated code with an accessibility checker each round and the first rewrites only the parts that fail. Closest to work on code generation with LLMs: the quality of the code a model writes, comparing models and prompting techniques on one task, and agent loops where a tool checks a model's output and the model repairs it.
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
## none
No piece of his work is a clear showing of this line. The line asks for a domain, a kind of system or a kind of task that none of the pieces holds, for example training or fine-tuning models, mobile apps, speech and audio, sales, or security testing. Or the line is so general that every piece would fit it equally.
