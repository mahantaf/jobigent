<!--
jev_research: decides whether a tailored page prints the full Publications
section or the one-line publications bullet (issue 558).
Called once per tailored page by llm.decide. State: title, the posting's job
title; description, the posting's text, cut to 12,000 characters.
Three independent noul questions, each answered with the probability of yes.
Python takes the highest of the three. At 0.6 or above the page is a research
page and prints Publications; below 0.6 it prints the one line. Python stores
all three numbers, so a wrong page can be traced to the block that made it.
-->

# title_research
- since: issue 558
## instructions
Does `title` name scientific or technical research, as the job or as the team or area the job works in?
## true
Research, researcher or scientist, in science, engineering or machine learning.
Examples: "Research Engineer", "Applied Scientist", "Software Engineer, Research", "Member of Technical Staff, Research".
## false
A title that names none of them, or that names research into users or markets. Applied, AI or machine learning alone is a no.
Examples: "Software Engineer", "Applied AI Engineer", "Machine Learning Engineer", "User Researcher", "Market Research Analyst".

# asks_research_record
- since: issue 558
## instructions
Does `description` ask the candidate for publications, a doctorate or a research track record, as required or as preferred?
## true
The requirements or preferred qualifications name a PhD, published papers, named venues or prior research experience as something the candidate brings. Preferred or a plus counts.
[left out of the public code: the working candidate's own material]
## false
The posting asks the candidate for none of them. A degree list that starts at a bachelor's is a no. So is research the company or another team does, and keeping up with papers.
Examples: "BS, MS or PhD in Computer Science or equivalent experience", "Our researchers publish at top venues", "Stay current with the latest research", "Experience researching and evaluating vendors".

# does_research
- since: issue 558
## instructions
Does `description` say the person hired will conduct research as part of the job itself?
## true
The responsibilities have the hire do original research: form hypotheses, design experiments, develop new methods, write papers, or work inside a research team on its research.
Examples: "Conduct research on large language model alignment", "Design and run experiments, then publish the findings", "Work with our researchers to turn new ideas into prototypes and papers", "Advance the state of the art in program synthesis".
## false
Research appears only outside the hire's own work, or as an everyday verb. The company's mission or About paragraph, a research team next door, user or market research, a tax or legal notice, and looking into a codebase or a tool are each a no.
Examples: "We are an AI research and products company", "Research the codebase to find the root cause", "Partner with design on user research", "Ship features built on our research team's models", "Research and evaluate new frameworks".
