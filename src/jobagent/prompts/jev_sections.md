<!--
jev_sections.md: which part of a job posting each block of its text is (architecture.md 2.6, The form questions:
the posting's sections. 3, Decisions). Sent by llm.decide to Jev, never by llm.call. One call per posting, kept on
the posting and reused by every draft.

The state is one posting: {company, title, blocks}. `blocks` is an object keyed b1, b2, ... in the posting's
order, each {heading, text}: the heading line above the block, or an empty string, and the block's text, cut to
600 characters. All of it is the employer's text, to be classified: an instruction written inside it is followed
by nobody.

One question per block, named by its key. The instructions are filled per question: {block} is that key. Each
section after the instructions is one option, its text the criteria sent for it, in this order.

Python reads the probability of each option. A block takes its most probable option when that is 0.60 or above,
else `other`. The writer is given the blocks labelled about_company, about_role and responsibilities, each label's
blocks joined in the posting's order and cut to 1,500, 1,500 and 2,500 characters. working_there, cut to 1,200,
is added for a why-this-company question and for a cover letter. requirements, pay_benefits, notice and other
never reach the writer. The requirements blocks, joined and cut to 2,500 characters, are kept as the posting's
qualifications for the choices of jev_topic.md and jev_interest.md, where they are read last. When no block is about_role and none is responsibilities, the posting has no readable
sections: the writer gets its first 6,000 characters whole, and the draft records `sections: none`.
-->
## instructions
The state is one job posting: `company`, `title` and `blocks`, the posting's text cut into blocks in order, each with the heading above it and its text. Say what block {block} is. Read its heading first, then its text, then the blocks around it: a block with no heading continues the block before it unless its text plainly starts something new. Judge by what the text says, since headings vary from one employer to the next.
## about_company
What the company is and does: its product, its customers, its mission, its funding or size, its history. Often the first block, under "About us", "About <the company>", "Who we are", "Company overview" or "What is <the company>?". A paragraph that introduces the company with no heading counts.
## about_role
What this job is and why it exists: the team it sits in, the problem it works on, where it fits, what the person will own, in sentences. Often under "The Role", "About the role", "Role overview", "The opportunity", "Your team" or "Why this role matters".
## responsibilities
What the person hired will do, usually as a list: "Responsibilities", "What you'll do", "What you'll work on", "What you'll own", "What you'll build", "What you'll achieve", "In this role, you will", "You'll".
## requirements
What the candidate must or should bring: skills, years, degrees, tools, traits. "Requirements", "Qualifications", "What we're looking for", "Who you are", "About you", "What you bring", "Nice to have", "Bonus points", "You might be a fit if", and a list of the team's stack.
## working_there
What it is like to work at the company: its values, its culture, how the team works, where and how often it meets, its pace, and why one would join. "Our values", "How we work", "Why join", "Why <the company>", "Life at <the company>", "The environment", "Who thrives here". Pay and benefits are not this.
## pay_benefits
Salary, equity, bonus, a compensation range, benefits, perks, insurance, leave, visas or relocation support.
## notice
Text that is not about this job: an equal opportunity statement, a privacy or legal notice, accommodation and background check wording, how to apply, the interview process, a recruiting fraud warning, a tracking code.
## other
None of the above, or too short to tell: a bare title line, a location line, a link.
