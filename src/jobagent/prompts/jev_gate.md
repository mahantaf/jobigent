<!--
jev_gate.md: the gate's categories, one block each (architecture.md 2.4, The Jev gate; 3, Decisions). Sent by
llm.decide to Jev, never by llm.call. This file is the registry: nothing is generated from it and nothing else lists
the categories. Two calls per posting: the first's state is {company, title, location}; the blocks whose
instruction names `description` are asked in a second call, state {description}, only when the first rejects
nothing (issue 551). Each block is one noul question.

A block, in this order and nothing else:
  # <id>                 lower case and underscores, unique in the file
  - <key>: <value>       what Python does with the answer; never sent (keys below)
  ## instructions        one question about one field, in backticks, worded so that a high value is a yes
  ## true                what counts as yes, then a last line `Examples: "...", "...".`
  ## false               what counts as no, with the boundary cases, then a last line of examples

Keys: skip (yes: skip at a clear yes; no: skip at a clear no), rule (the gate 1 rule its reason is filed under),
label (the words of its reason), python (the Python rule, terms or families it stands beside, or none), unless
(another block whose answer must be a clear no for the skip), with (another block whose answer must be a clear yes
for the skip as well, read from either call; Dec 24), read (on a block that never skips on the title: at its clear
yes, with its unless at a clear no and off its except_company, posting_read.md puts the named block's question to the
description, and only that answer may skip, under this block's rule and label; Dec 24), except_company (companies the
block never skips or reads at),
except_title (words of the title the block never skips at, as a whole word in any case, a final s allowed; issue
1658; no block uses it since Dec 24), helps (the block or blocks, separated by commas, whose unless or with names
this one), group and
kind (roles.py's names, read at 0.5), since (where the category comes from: Robin's words or the rule, with the issue).

Only the instructions and the two criteria are sent, and a block's hash covers those three alone. Every block decides
by default; policy.jev_gate may set a block that reads the description to report, where its answer is only kept, or
raise its threshold (issue 612). Blocks that skip
are read in the file's order, and the first that fires gives the reason; both calls' answers are read together, so a
block of the second call may name a block of the first in its with. An answer in the middle never skips: read again
at 0.50 (gate.LEAN), a posting a block would then reject is unsure: its description is read by posting_read.md
(Claude Haiku, a prompt of its own, not in this file), and what that leaves open is triaged last. To add a category:
add one block, add its rows to tests/fixtures/gate_regression.yaml, and follow architecture.md 2.4, Adding a category.
tests/test_gate_registry.py refuses a block that breaks the grammar. The two hard stops and "no location is never
outside" are Python's and are not here. The Member of Technical Staff companies are member_of_technical_staff's
except_company since Dec 24.
-->
# us_citizenship
- skip: yes
- rule: citizenship
- label: requires US citizenship or permanent residency
- python: none (Python keeps its two hard-stop phrases, U.S. Person and Permanent Resident, which block before Jev is asked)
- since: Robin, Nov 23 (#551): a description that requires US citizenship or U.S. person status, in any wording; Nov 24: permanent residency named as plainly, a required clearance a yes, deciding by default
## instructions
Does `description` require the candidate to be a United States citizen, a lawful permanent resident (green card holder) or a U.S. person?
## true
Stated as a condition of the job, in any wording: US citizenship; lawful permanent residency (a green card, LPR status); U.S. person status (ITAR, EAR); or a required security clearance, held or obtainable.
Examples: "based in the United States with US citizenship", "U.S. citizens only", "citizens or green card holders only", "permanent residency required", "must be a U.S. person", "active Secret clearance required".
## false
A visa holder could be hired, or the description is silent. All a no: authorization to work in the US, a refusal to sponsor visas, an offer to sponsor green cards, a US location, residency as where one lives (a state or city), a residency program, equal opportunity wording listing citizenship, a form question about status, a condition that only may apply, a preferred clearance, a welcome that includes visa holders.
Examples: "authorized to work in the US", "we do not sponsor visas", "a resident of Texas", "AI residency program", "without regard to citizenship status", "may be subject to export control laws", "clearance is a plus".

# non_us_place
- skip: yes
- rule: outside_us
- label: outside the US
- python: outside_us
- unless: us_place
- since: rule 1: a location clearly outside the US
## instructions
Does `location` name a place outside the United States?
## true
It names a city, country or region outside the US, alone or beside US places.
Examples: "London", "Dublin, IE", "Remote - Canada", "EMEA", "Berlin; New York", "Bengaluru".
## false
Every place it names is in the United States, or it names no place at all.
Examples: "Seattle, WA", "Remote - US", "Remote", "not stated", "Cambridge, MA", "2 Locations".

# us_place
- helps: non_us_place
## instructions
Does `location` name a place in the United States?
## true
It names a US city, state or region, or the United States itself, alone or beside other places.
Examples: "Austin, TX", "New York", "Bay Area", "Remote - US", "London, UK; San Francisco, CA".
## false
Every place it names is in another country, or it names no place at all.
Examples: "Toronto, ON", "Bengaluru", "Remote", "Hybrid", "not stated", "2 Locations".

# short_term
- skip: yes
- rule: short_term
- label: short-term role
- python: short_term
- since: rule 1 and 2.4, step 5f: internships, fellowships and contract roles
## instructions
Is `title` the title of an internship or of another short-term or contract job?
## true
The title says intern, internship, co-op, fellowship, residency, apprenticeship, contract, contractor, contract-to-hire, temporary, seasonal or freelance, or gives a length in months.
Examples: "Software Engineer Intern", "Machine Learning Co-op", "AI Residency", "Research Fellowship", "Software Engineer (6-month contract)".
## false
A permanent job. A new graduate or early career job is permanent. A smart contract is a blockchain program. Fellow as a rank is a level. A resident architect or engineer is permanent.
Examples: "Software Engineer, New Grad", "Software Engineer, Early Career", "Smart Contract Engineer", "Engineering Fellow", "Resident Solutions Architect".

# manager_or_lead
- skip: yes
- rule: off_target
- label: manager or lead
- python: off_target director, manager, managers, head of, VP, vice president, chief, CTO, CEO, CFO, COO, CIO, CISO; off_field lead, supervisor
- since: rule 1 (managers and executives) and Robin, Nov 18 (#189): lead and team lead, supervisor, product manager and owner
## instructions
Is the job named in `title` a manager, an executive or a lead?
## true
The position is manager, director, head of, VP, vice president, chief, a C-level officer, supervisor, product owner, lead, team lead or tech lead.
Examples: "Engineering Manager", "Technical Program Manager", "Product Manager", "Lead Software Engineer", "Tech Lead", "Head of Platform", "Shift Supervisor, Research Operations".
## false
An engineer, scientist or other individual contributor with none of those positions. A team or product called management, leads or leaderboards names what the software is for.
Examples: "Software Engineer, Device Management", "Backend Engineer, Lead Generation", "Software Engineer, Leaderboards", "Product Engineer".

# staff_or_above
- skip: yes
- rule: off_target
- label: staff or above
- python: off_target staff, principal, distinguished
- since: Robin, Nov 8 and Nov 23 (#502): staff and above stay out; Dec 24: Senior left this block for the years rule, senior_title with six_years_required; a title that offers Senior beside Staff is read by the years; PMTS is Principal
## instructions
Does `title` give the level Staff or a higher level?
## true
The level is Staff, Senior Staff, Principal, Distinguished or Fellow. PMTS is Principal Member of Technical Staff.
Examples: "Staff Software Engineer", "Staff+ Software Engineer, Memory & Search", "Sr Staff Software Engineer, AI Innovation", "Principal Scientist", "Principal Software Engineer, Enterprise Integrations", "Distinguished Engineer, AI Infrastructure", "Backend Engineering PMTS".
## false
The level is Senior or lower, or absent. A title that offers Senior beside Staff is open at Senior. Member of Technical Staff is a job title and gives no level, and so is MTS; SMTS is Senior. Chief of Staff is another job. A level code alone, such as L5, IC4 or E6, gives no level here. Staffing as a product area is a field.
Examples: "Senior Software Engineer", "Software Engineer II", "Senior / Staff Product Engineer", "Member of Technical Staff", "Senior Member of Technical Staff", "Backend Engineering SMTS", "Product Engineer [IC4]".

# senior_title
- helps: six_years_required
- group: senior
## instructions
Does `title` give the level Senior?
## true
The level is Senior, Sr. or Snr, also when another level is offered beside it. SMTS is Senior Member of Technical Staff.
Examples: "Senior Software Engineer", "Sr. Research Engineer", "Software Engineer, Senior", "Snr Backend Developer", "Senior / Staff Product Engineer", "Senior Member of Technical Staff", "Backend Engineering SMTS".
## false
Any other level, or none. Staff, Principal, Lead, junior, mid-level, new graduate, a number such as II or III and a level code such as L5 or IC4 are other levels. MTS alone gives no level, and PMTS is Principal. Seniority as a product area is a field.
Examples: "Software Engineer", "Software Engineer III", "Staff Software Engineer", "Principal Scientist", "Backend Engineering MTS", "Backend Engineering PMTS", "Product Engineer [IC4]", "Seniority Platform Engineer".

# six_years_required
- skip: yes
- rule: off_target
- label: senior, 6 or more years required
- python: none
- with: senior_title
- since: Robin, Dec 24: "skip at 6+ years only when the title says Senior", "5 passes everywhere", Senior with no years stated goes to triage; he holds a master's degree
## instructions
Does `description` require 6 or more years of experience?
## true
The lowest number of years the description accepts as a requirement is 6 or more. A range counts by its lower end, and "N+" or "at least N" by N. When the years differ by degree, the figure for a master's degree counts, or the one for a bachelor's when none is given for a master's. When several requirements give years, the highest counts.
Examples: "6+ years of software engineering experience", "Minimum of 8 years of backend work", "7 to 10 years of professional experience", "BS with 8 years or MS with 6 years of experience", "PhD with 3 years or MS with 6 years", "3+ years with Python and 6+ years in industry overall".
## false
The requirement is 5 years or fewer, or the description states no years. Years that are preferred, a plus or nice to have are no requirement. Years given only for a doctorate, the company's age and a benefit's waiting time count for nothing.
Examples: "5+ years of experience", "4-6 years of relevant experience", "5 to 8 years", "BS with 6 years or MS with 4 years", "Master's and 5 years, or PhD and 2 years", "8+ years preferred", "3 years of Go and 5 years overall", "In business for 10 years".

# customer_work
- skip: yes
- rule: off_target
- label: sales, solutions or customer work
- python: off_target forward deployed, forward-deployed, solutions architect, solution architect; off_field consulting, sales, customer, deployed, implementation, devrel
- since: Robin, Nov 18 (#189): consultant, sales (sales engineer included), customer and commercial; forward deployed and solutions architect from rule 1
## instructions
Is the job named in `title` a sales, solutions, consulting or field job done for customers?
## true
Forward deployed engineer, deployment engineer or strategist, solutions architect, solutions engineer, sales engineer, presales, customer engineer, technical account manager, account executive, business development, go to market, implementation, professional services, onboarding, consultant, field engineer, developer advocate, developer relations.
Examples: "Forward Deployed Engineer", "Solutions Architect", "Sales Engineer", "Technical Consultant", "Senior Customer Engineer, Majors - NE", "GTM Engineer", "Developer Advocate", "AI Field Engineer, EMEA".
## false
An engineer who builds the company's own product, also when the product or the team serves sales or customers. A software or AI architect designs software.
Examples: "Software Engineer, Sales Tools", "Backend Engineer, Customer Portal", "Full Stack Software Engineer, Sales Platform", "Applied AI Engineer, Commercial", "Software Architect".

# builds_software_or_research
- skip: no
- rule: not_engineering
- label: no engineering or research work
- python: not_engineering; off_field product, recruiting, legal, operations, other_work
- kind: general
- since: Robin, Nov 18 (#189): pure product roles, recruiter and work outside engineering
## instructions
Is the job named in `title` one whose holder mainly writes software or does computing research?
## true
Software engineer, developer, programmer, member of technical staff, software architect, research scientist, research engineer, applied scientist, machine learning engineer, quantitative developer, founding engineer, product engineer.
Examples: "Software Engineer", "Member of Technical Staff", "Research Engineer", "Applied Scientist", "Quantitative Developer", "Founding Engineer", "Product Engineer".
## false
A job whose main work is something else: selling, recruiting, managing a product, designing its look, analysis, program management, writing, training, marketing, legal work, operations, planning, trading or accounting.
Examples: "Account Executive", "Technical Recruiter", "Product Designer", "Senior Technical Writer", "Quantitative Trader", "Supply Chain Planning Engineer", "3P Revenue Accounting & Reporting".

# physical_engineering
- skip: yes
- rule: off_field
- label: hardware or another engineering field
- python: off_field hardware
- since: Robin, Nov 18 (#189): hardware, and any engineering field other than computing, software or AI
## instructions
Does `title` name hardware, manufacturing or a physical engineering field, as the job or as the team or area the job works in?
## true
Hardware, firmware, embedded, cyber-physical systems, FPGA, ASIC, chip or silicon design, RTL, design verification, PCB, analog, RF, optical, camera or display modules, sensors, memory and storage devices such as NAND, semiconductor packaging, computer architecture, data center facilities, manufacturing, supply chain, or mechanical, electrical, industrial, controls, thermal, battery, power, avionics, propulsion, aerospace, civil, structural, chemical process, biomedical or nuclear engineering.
Examples: "Embedded Software Engineer", "Software Engineer, Hardware Test", "Controls Engineer", "Camera Module Design Engineer", "Supply Chain Planning Engineer", "NAND QA Test Engineer", "Civil Engineer - Memphis".
## false
A software title that names none of them. Compilers, kernels, GPUs and performance are software work. A word such as controls, power or process that only names the software team's product is software work.
Examples: "Software Engineer, Compilers", "GPU Software Engineer", "Performance Engineer", "Software Engineer - Controls", "Backend Engineer".

# systems_engineer
- skip: yes
- rule: off_field
- label: Systems Engineer
- python: off_field systems
[left out of the public code: the working candidate's own material]
## instructions
Is the job named in `title` a Systems Engineer?
## true
The job is Systems Engineer, System Engineer or Systems Engineering, with or without a level or a team.
Examples: "Systems Engineer", "IT Systems Engineer", "Senior Systems Engineer", "Systems Engineering, Launch".
## false
Any other job. A title that names distributed systems, AI, machine learning, LLMs, agents, reasoning, MCP or inference is another job. A software engineer on a systems team is a software engineer.
Examples: "Distributed Systems Engineer", "Systems Engineer, AI Inference", "ML & Agentic Systems Engineer [IC4]", "Software Engineer, Systems".

# ml_role
- skip: yes
- rule: off_field
- label: machine learning on classic models
- python: none (it was off_field ml)
- with: classic_models
- unless: ai_named
- since: Robin, Nov 18 (#189): pure machine learning engineer or researcher titles without AI, LLM or Applied; Dec 24: "Machine Learning Engineer: yes, let triage read them", skipped only when the title names classic model work
## instructions
Is the job named in `title` a machine learning engineer, researcher or scientist?
## true
Machine Learning Engineer, ML Engineer, MLE, Machine Learning Researcher, ML Research Scientist, with or without a level or a team.
Examples: "Machine Learning Engineer", "ML Engineer, Ads Ranking", "Machine Learning Engineer, Radar", "Machine Learning Researcher", "MLE".
## false
Any other job, also one on a machine learning team.
Examples: "Software Engineer, ML Platform", "AI Engineer", "Research Engineer", "Backend Engineer".

# classic_models
- helps: ml_role
## instructions
Does `title` name ranking, recommendations, ads, search relevance, fraud, forecasting or on-device models as the team or area of the job?
## true
The team or area is one where classic models are trained or served: ranking, recommendations, personalization, ads, search relevance, matching, fraud or risk, forecasting, pricing, or models that run on a device or read its sensors.
[left out of the public code: the working candidate's own material]
## false
The title names no team or area, or one of another kind: LLMs, agents, evaluation, foundation models, inference, a platform, infrastructure, research, or trust and safety.
[left out of the public code: the working candidate's own material]

# ai_named
- helps: ml_role
- kind: ai
## instructions
Does `title` name AI, LLMs, generative AI, agents or applied work?
## true
The title says AI, LLM, GenAI, generative, agent, agentic or applied.
Examples: "Applied ML Engineer", "Machine Learning Engineer, Generative AI", "Machine Learning Engineer, LLM Post-Training", "AI Engineer", "Software Engineer, Agents".
## false
The title holds none of those words and none of their meaning.
Examples: "Machine Learning Engineer, Ads Ranking", "Machine Learning Engineer, Radar", "Software Engineer".

# agent_work_named
- helps: vision_speech, robotics_rl, data
## instructions
Does `title` name agents, evals or LLMs?
## true
The title says agent, agents, agentic, eval, evals, LLM, LLMs or large language model, as the job or as the team or area the job works in.
Examples: "Software Engineer, Agents", "Research Engineer, Evals", "ML & Agentic Systems Engineer [IC4]", "Machine Learning Engineer, LLM Post-Training", "Software Engineer, Cloud Agents", "Senior Forward Deployed Engineer, AI Agents".
## false
The title holds none of those words. AI, ML, machine learning, intelligence or data alone names none of them. An agent who is a person, such as a support agent or an insurance agent, is another thing.
Examples: "AI Engineer", "Software Engineer, AI Platform", "Applied AI Engineer, Commercial", "Software Engineer, Data Infrastructure", "Machine Learning Engineer", "Backend Engineer".

# vision_speech
- skip: yes
- rule: off_field
- label: signal, vision or voice
- python: off_field vision_voice
- unless: agent_work_named
- since: Robin, Nov 18 (#189): signal processing, vision and voice; Dec 24, 7:24 PM: never when the title says agents, evals or LLM
## instructions
Does `title` name computer vision, imaging, perception, speech, voice, audio or signal processing, as the job or as the team or area the job works in?
## true
The job or its team works on computer vision, imaging, perception, speech, voice, audio or signal processing.
Examples: "Computer Vision Engineer", "Perception Engineer", "Software Engineer, Speech", "DSP Engineer", "Senior Software Engineer, Voice Agents", "Research Scientist, Audio".
## false
A title that names none of them. Vision as part of a product or company name, with no such work, names none of them.
Examples: "Software Engineer, Search", "Frontend Engineer", "Software Engineer, Agents".

# robotics_rl
- skip: yes
- rule: off_field
- label: RL or robotics
- python: off_field rl_robotics
- unless: agent_work_named
- since: Robin, Nov 18 (#189): reinforcement learning and robotics; Dec 24, 7:24 PM: never when the title says agents, evals or LLM; a robotics hardware title is physical_engineering's and stays out
## instructions
Does `title` name robotics or reinforcement learning, as the job or as the team or area the job works in?
## true
The job or its team works on robots, robotics or reinforcement learning.
Examples: "Robotics Software Engineer", "Roboticist", "Research Engineer, Reinforcement Learning", "Software Engineer - RL Environments", "Software Engineer, Robot Fleet".
## false
A title that names neither. Autonomous as a word for automated business software names neither.
Examples: "Software Engineer, Autonomous Revenue Operations", "Software Engineer, Agents", "Backend Engineer".

# mobile
- skip: yes
- rule: off_field
- label: mobile
- python: off_field mobile
- since: Robin, Nov 18 (#189): mobile (iOS, Android)
## instructions
Does `title` name mobile development, as the job or as the team or area the job works in?
## true
iOS, Android, mobile, React Native or Swift.
Examples: "iOS Engineer", "Software Engineer, Mobile", "Android Developer", "Software Engineer, iOS", "React Native Engineer".
## false
A title that names none of them.
Examples: "Frontend Engineer", "Full Stack Engineer", "Software Engineer, Web".

# associate
- skip: yes
- rule: off_field
- label: associate
- python: none (it was off_field associate)
- since: Robin, Nov 18 (#189): associate; Dec 24 (#1658 and 5:23 PM): Associate in front of an engineering title is a level, not a field, and the word alone must not skip a job
## instructions
Is Associate the name of the job in `title`?
## true
The job is an associate: Associate is the noun of the job, with its field in front of it or after it.
Examples: "Research Associate, Biology", "Technical Operations Associate", "Associate, Engineering", "Senior Associate, SEC Reporting & Technical Accounting", "Technical Customer Service Associate".
## false
Associate stands as a level in front of or after another job's name, such as engineer, developer or scientist, or the title leaves the word out. A new graduate or early career title is another level.
[left out of the public code: the working candidate's own material]

# qa_testing
- skip: yes
- rule: off_field
- label: QA or testing
- python: off_field qa
- group: qa
- kind: qa
- since: Robin, Nov 23: "Block QA" (#498)
## instructions
Does `title` name testing or quality assurance, as the job or as the team or area the job works in?
## true
QA, QE, SDET, test, tester, testing, quality assurance, quality engineer or quality engineering, in software or in hardware.
Examples: "QA Engineer", "Software Engineer in Test", "Software Development Engineer - Test", "Software Engineer, Test Frameworks", "NAND QA Test Engineer", "Systems Quality Engineer - Accessory Ecosystem".
## false
A title that names none of them. Quality as the thing a product team improves, such as search quality, is that team's product. Evaluation of AI models and AI red teaming are AI work.
Examples: "Software Engineer, Search Quality", "Research Engineer, Evals", "Software Engineer, AI Evaluation", "Red Team Engineer", "Backend Engineer".

# phd_or_postdoc
- skip: yes
- rule: off_field
- label: PhD or postdoc
- python: off_field phd
- since: Robin, Nov 18 (#189): roles that ask only for a PhD or postdoc
## instructions
Does `title` say the job is for PhD holders or is a postdoc?
## true
The title says PhD, Ph.D., postdoc or postdoctoral, and a doctorate is the only degree it names.
Examples: "Research Scientist (PhD)", "Postdoctoral Researcher", "Post-Doctoral AI Researcher".
## false
The title names a master's or bachelor's degree too, or names no degree at all.
Examples: "Research Engineer", "Software Engineer (BS/MS/PhD)", "Research Scientist (PhD or MS)".

# infra_cloud_job
- skip: yes
- rule: off_field
- label: infrastructure or cloud job
- python: none (it was off_field cloud, infrastructure)
- since: Robin, Nov 18 (#189): cloud and pure infra; Dec 24: "Infrastructure and cloud: yes, loosen both when the title says software engineer"
## instructions
Is the job named in `title` an infrastructure, cloud or Kubernetes engineer or architect?
## true
The job itself is infrastructure or cloud work: infrastructure engineer, infra engineer, cloud engineer, cloud architect, cloud platform engineer or Kubernetes engineer, with or without a level or a team.
Examples: "Infrastructure Engineer", "Cloud Engineer", "Senior Infrastructure Engineer, Observe by Snowflake", "Platform Infrastructure Engineer", "Cloud Platform Engineer", "Kubernetes Engineer", "Cloud Infrastructure Architect".
## false
A software engineer, developer, founding engineer, research engineer or member of technical staff whose team or product is infrastructure or cloud has a software job. A title that names neither is another job. Backend, distributed systems, developer tools and performance are other work.
[left out of the public code: the working candidate's own material]

# network_reliability
- skip: yes
- rule: off_field
- label: network, reliability or DevOps
- python: off_field reliability, network
- since: Robin, Nov 18 (#189): network and reliability (SRE), also when the word only names the team; Dec 24: network hardware stays out, and only infrastructure and cloud were loosened
## instructions
Does `title` name networking, site reliability or DevOps, as the job or as the team or area the job works in?
## true
Network, networking, site reliability, SRE, reliability engineering, DevOps or production engineering.
Examples: "Site Reliability Engineer (US - Pacific time)", "Network Engineer", "Software Development Engineer, AWS Networks", "Founding DevOps Engineer - California", "Software Engineer, Network Infrastructure", "ASE Observability SRE".
## false
A title that names none of them. Infrastructure or cloud alone, backend, distributed systems, build and delivery tools and performance are other work.
Examples: "Software Engineer, Infrastructure", "Backend Engineer", "Distributed Systems Engineer", "Performance Engineer", "Software Engineer - Continuous Delivery".

# security
- skip: yes
- rule: off_field
- label: security
- python: off_field security, security_work
- since: Robin, Nov 18 (#189): security and cybersecurity, also when the word only names the team
## instructions
Does `title` name security work, as the job or as the team or area the job works in?
## true
Security, cybersecurity, AppSec, InfoSec, SecOps, detection and response, incident response, vulnerability, threat, penetration testing, GRC or compliance.
Examples: "Security Engineer", "Software Engineer, Security", "Threat Researcher", "GRC Engineer", "Detection and Response Engineer".
## false
A title that names none of them. Trust, safety, identity and AI red teaming alone are other work.
Examples: "Software Engineer, AI Safety", "Software Engineer - Identity & Authorization", "Red Team Engineer", "Backend Engineer".

# data
- skip: yes
- rule: off_field
- label: data
- python: off_field data
- unless: agent_work_named
- since: Robin, Nov 18 (#189): data roles (data engineer, analyst, scientist), also when the word only names the team; Dec 24, 7:24 PM: never when the title says agents, evals or LLM, and AI alone is not enough
## instructions
Does `title` name data or analytics work, as the job or as the team or area the job works in?
## true
Data engineer, data scientist, data analyst, analytics, business intelligence, or a data team.
Examples: "Data Engineer", "Data Scientist", "Software Engineer, Data Platform", "Software Engineer, Data Infrastructure", "Analytics Engineer".
## false
A title that names none of them. A data center is a building and belongs to hardware.
Examples: "Backend Engineer", "Software Engineer, Search", "Software Engineer, Observability".

# support_or_it
- skip: yes
- rule: off_field
- label: support or IT
- python: off_field support
- since: Robin, Nov 18 (#189): support and IT
## instructions
Is the job named in `title` a support, IT or technician job?
## true
Support engineer, technical support, product support, help desk, service desk, IT engineer, desktop support, systems administrator, technician.
Examples: "Technical Support Engineer", "Product Support Engineer", "IT Engineer", "Help Desk Technician", "Linux Systems Administrator".
## false
An engineer who builds software, also for a support team or on an operating system.
Examples: "Software Engineer, Support Tools", "Software Engineer, Linux Kernel", "Backend Engineer".

# natural_science
- skip: yes
- rule: off_field
- label: natural science
- python: off_field science
- since: Robin, Nov 18 (#189): any field other than computing, software or AI
## instructions
Is the job named in `title` a natural science job?
## true
The work is chemistry, biology, physics, materials, protein or molecular science, genomics, clinical science, climate science, bioinformatics or cheminformatics.
Examples: "Computational Chemist", "Research Scientist, Organic Chemistry", "Research Scientist, Protein Design", "Physicist".
## false
A software or AI engineer, also on a science team.
Examples: "Software Engineer, Protein Design", "Applied AI Engineer, Startups (Life Sciences)", "AI Architect, Life Sciences", "Research Engineer".

# member_of_technical_staff
- read: builds_software_or_research
- rule: off_field
- label: Member of Technical Staff, not software or AI work
- python: none (it was off_field mts; its companies are this block's except_company)
- unless: mts_work_named
[left out of the public code: the working candidate's own material]
- since: Robin, Nov 18 (#189): Member of Technical Staff kept at the companies listed; Dec 24: "let triage read it at every company when the title also names backend, evals, agents, applied AI or product"; 7:24 PM: a plain Member of Technical Staff with no work named is never skipped on the title: Haiku reads the description, and it is skipped only when the work is clearly not software or AI engineering
## instructions
Is the job named in `title` a Member of Technical Staff?
## true
Member of Technical Staff, Member of the Technical Staff, Technical Staff Member or MTS, with or without a level, a team or another job's name beside it.
Examples: "Member of Technical Staff", "Member of Technical Staff, Alignment", "MTS - AI Physics & Simulations", "Member of Technical Staff: Research", "Senior Member of Technical Staff".
## false
Any other job. Staff alone is a level.
Examples: "Software Engineer", "Staff Software Engineer", "Research Engineer", "Backend Engineer".

# mts_work_named
- helps: member_of_technical_staff
## instructions
Does `title` name backend, evals, agents, applied AI, product, software or engineer work?
## true
The title says backend, evals or evaluation, agent, applied AI, AI, product, software, engineer, engineering or developer.
Examples: "MTS - Product", "Member of Technical Staff | Engineering & Research", "Member of Technical Staff - Platform Engineering", "Member of Technical Staff, Founding Design Engineer", "Member of Technical Staff, AI Security", "Software Engineer, Agents".
## false
The title names another area, or none. Research, alignment, training, science and customer work are other areas.
Examples: "Member of Technical Staff", "Member of Technical Staff, Alignment", "Member of Technical Staff: Research", "Member of Technical Staff, Customer Success", "Member of Technical Staff, Post-Training & Applied Research".

# open_call
- skip: yes
- rule: off_field
- label: an open call, no single job
- python: none
- since: Robin, Nov 22, on Fable's design: "Implement Jev as Fable says with the prompts and design that Fable says."
## instructions
Is `title` a general call for applicants?
## true
The title invites anyone to apply and names no single job.
Examples: "General Application", "Talent Community", "Future Opportunities", "Don't see your role?", "Join our talent network".
## false
The title of one specific job.
Examples: "Software Engineer", "Founding Engineer", "Software Engineer, New Grad".

# research
- group: research
- kind: research
## instructions
Does `title` name research, as the job or as the team or area the job works in?
## true
Research, researcher or scientist.
Examples: "Research Engineer", "Applied Scientist", "Software Engineer, Research", "Operations Research Scientist".
## false
A title that names none of them.
Examples: "Software Engineer", "Backend Engineer", "Product Engineer".

# quant
- kind: quant
## instructions
Does `title` name quantitative finance or trading, as the job or as the team or area the job works in?
## true
Quant, quantitative, trading, trader or HFT.
Examples: "Quantitative Developer", "Software Engineer, Trading Systems", "Quantitative Researcher".
## false
A title that names none of them.
Examples: "Software Engineer", "Backend Engineer, Payments".

# backend
- kind: backend
## instructions
Does `title` name backend work, as the job or as the team or area the job works in?
## true
Backend, back end, API, distributed systems, server or services.
Examples: "Backend Engineer", "Software Engineer, API", "Distributed Systems Engineer".
## false
A title that names none of them.
Examples: "Software Engineer", "Frontend Engineer".

# full_stack
- kind: full_stack
## instructions
Does `title` say full stack?
## true
Full stack, fullstack or full-stack.
Examples: "Full Stack Engineer", "Fullstack Developer", "Software Engineer, Full-Stack".
## false
A title that leaves it out.
Examples: "Software Engineer", "Backend Engineer".

# frontend
- kind: frontend
## instructions
Does `title` name frontend or web interface work, as the job or as the team or area the job works in?
## true
Frontend, front end, UI, web or design engineer.
Examples: "Frontend Engineer", "Software Engineer, Web", "Design Engineer", "Software Engineer - Next.js".
## false
A title that names none of them.
Examples: "Backend Engineer", "Software Engineer".

# product_engineering
- kind: product
## instructions
Does `title` name product engineering?
## true
Product engineer or product engineering, or a software engineer on the product team.
Examples: "Product Engineer", "Software Engineer, Product", "Founding Product Engineer".
## false
A title that names other product work, or none.
Examples: "Software Engineer", "Product Manager", "Product Designer".
