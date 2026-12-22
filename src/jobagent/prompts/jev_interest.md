<!--
jev_interest.md: which of the applicant's stated interests is closest to one section of a job posting
(architecture.md 2.6, The form questions: the opening. 3, Decisions. Robin, Nov 27, on the order of precedence).
Sent by llm.decide to Jev, never by llm.call. One call per section read, at most three per choice.

The state is {title, section, text}: the job's title, which section of the posting `text` is (responsibilities,
about_role or qualifications, or posting when it has no sections), and that section's text cut to 2,500
characters.

One question, `interest`. Each section after the instructions is one option, named as config/topics.yaml names
its interest with underscores, its text the criteria sent for it, in this order. A test holds the two lists
equal, and a new interest needs its option written here by Fable.

Python applies the order of precedence of the design's section 3.3 to the probabilities.
-->
## instructions
The state is one job: its `title` and one part of its posting (`text`, and `section` says which part it is). An applicant has a few reasons, stated in his own words, for wanting certain kinds of work. Choose the reason that the work in `text` would satisfy best. Judge only by `text`, and by the work it describes, not by the company's industry.
## agent_trust
[left out of the public code: the working candidate's own material]
## ai_layer
[left out of the public code: the working candidate's own material]
## product
Since he started research he misses seeing what he builds used in production by real people. He also misses a collaborative team, with meetings and code reviews. Fits product engineering and startups, and teams that work closely together.
## reliable_software
He is interested in building software tools that make applications better and more reliable. Fits backend and platform work, developer tools, testing and quality, and reliability.
## backend_ownership
[left out of the public code: the working candidate's own material]
## team_practices
[left out of the public code: the working candidate's own material]
## model_cost_accuracy
[left out of the public code: the working candidate's own material]
## whole_system
He likes being handed a whole system and trusted with it, from its design to the day it runs for customers, as he was at the company he co-founded. Fits roles where one engineer owns the architecture of an area and ships it.
## planning
He enjoys the planning side of engineering as much as the coding. As a team lead he ran the weekly planning and mentored engineers. Fits roles that plan and scope work. It also fits roles that mentor engineers.
## platform_core
[left out of the public code: the working candidate's own material]
## hands_on_lead
[left out of the public code: the working candidate's own material]
## ai_tools_verified
He uses AI tools to build faster, and he reviews and tests everything they write. He wants a team that works the same way. Fits teams that say they build with AI tools and check the output.
## messy_integrations
He enjoys integrations with outside systems that are messy and different from each other, which is how his own company started. Fits work on integrations and external APIs.
## near_product
He misses working right next to the person who decides the product. At his own company he designed the big features together with the CEO. Fits roles that work directly with a founder or a head of product.
## research_and_engineering
[left out of the public code: the working candidate's own material]
## research_tooling
He likes building the tools that researchers use to evaluate models, as he had to in his own research. Fits work on evaluation tools and toolkits for researchers.
## model_serving
He is interested in what it takes to serve a model reliably at scale, and he comes to it from backend and infrastructure work. Fits roles on model deployment and inference infrastructure.
## human_in_the_loop
[left out of the public code: the working candidate's own material]
## team_again
[left out of the public code: the working candidate's own material]
## customer_and_build
He likes working directly with the customer and then building what they need himself, as he did from the first day of his own company. Fits roles where engineers work with customers and build for them.
## agent_harness
He is interested in designing the harness around an agent, with the checks and the context that make its work reviewable. He built one for his own project. Fits work on agent harnesses and agent tooling.
## scaling_problems
[left out of the public code: the working candidate's own material]
## data_first
He likes looking at the data before he changes a design. His proudest fix came from checking how customers really used the system. Fits roles that ask for decisions made from data and for performance work.
