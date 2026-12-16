<!--
jev_degree: decides whether a tailored page prints Education first, directly
[left out of the public code: the working candidate's own material]
page 1 either way; this read only moves it up.
Called once per tailored page by llm.decide. State: title, the posting's job
title; description, the posting's text, cut to 12,000 characters.
Four independent noul questions, each answered with the probability of yes.
Python takes the highest of the four. At 0.5 or above Education prints first;
below 0.5 it keeps its usual place. Python stores all four numbers, so a wrong
page can be traced to the block that made it, and the block at or above the
threshold names the reason: hires_graduates is "the posting hires recent or
upcoming graduates", the other three are the degree ask.

Why four blocks. The plain ask ("MS or PhD preferred") and the plain no ("BS,
MS or PhD in Computer Science") sit in asks_advanced_degree. The one case that
would have needed an exception inside it, a degree list that starts at a
bachelor's and still rewards the higher degree with fewer years, has its own
block, credits_advanced_degree, so neither question carries an "unless". The
title block catches a posting whose title names the degree level and whose
qualifications fall past the 12,000 characters or never repeat it.
hires_graduates is a different reason with the same result: the candidate's
M.S. is expected in December 2026, and a graduate screen checks that date
whatever the degree level, so "BS, MS or PhD" is a yes there and a no in
asks_advanced_degree, and the two never have to agree.

Which block reads a graduate title. hires_graduates reads the description and
the title both: "2027 University Graduate" or "Software Engineer, New Grad" is
its yes even when the description never says graduates again. The title block
reads only for a master's or a doctorate, and a graduate title that names
neither is its no, so the stored numbers give the right reason. A title with
both ("Machine Learning Engineer - PhD New Grad") is a yes in each.

The hard cases, decided, for the degree:
- "BS + 5 years, or MS + 3 years", "PhD and 0-2 years": asks. The posting
  prices the higher degree in years, so a reader of the page looks for it.
  credits_advanced_degree answers it; asks_advanced_degree may say either.
- "BS, MS or PhD in CS" with one number of years for all, "BS/MS in CS",
  "bachelor's or higher": no ask. The list starts at a bachelor's and gives
  the higher degree nothing.
- "Bachelor's required, master's preferred": asks. The higher degree is named
  apart from the bachelor's with a preference of its own.
- "Advanced degree", "graduate degree", "postgraduate degree": asks, the same
  as naming a master's or a doctorate.
- "MS/PhD" among the nice-to-haves, "a plus", "ideally": asks. Preferred
  counts as much as required.
- "PhD or equivalent experience", "MS or equivalent practical experience":
  asks. The degree named is the advanced one. "Bachelor's or equivalent
  experience" is no ask.
- A candidate still finishing the degree ("currently pursuing a PhD"): asks.
- Degrees the team holds, tuition benefits, the company's research, work
  beside researchers, a degree with no level stated: no ask.
- An MBA or another professional degree is left unnamed in the blocks: rare
  on these postings, and either answer costs little.

The hard cases, decided, for graduates:
- "New grad", "university graduate", "recent graduate", "graduating in 2027",
  a graduation date or window: yes, at any degree level, a bachelor's
  included. The screen checks the date, not the level.
- "Completing or recently completed a Bachelor's or Master's degree",
  "recent or upcoming BS, MS, or PhD": yes. "New grads welcome" in a posting
  that also takes experienced engineers: yes, the posting hires them.
- A window he may not fall in ("graduated between 2023 and 2025"): yes. Jev
  does not know his date, and a reader checking a window looks for the date
  first either way.
- "0-2 years of experience", "entry level", "junior", "Software Engineer I",
  each alone: no. Few years is a level, and says nothing of when the
  candidate graduated.
- "Early Career" alone, in the title or the description: no. "Early Career"
  with graduates or a graduation date named anywhere in the description: yes.
- "Bachelor's degree required" with no word on when it was earned, and
  "graduate degree preferred": no for this block (the second is
  asks_advanced_degree's yes).
- New graduates the hire mentors, a university recruiting team, "this is not
  a new grad role": no.
- Internships, co-ops and fellowships are out of scope: gate 1 skips them by
  title before any page is tailored, so the block names none of them. A
  full-time role that says its interns convert into it is read on its own
  words.
- Bootcamp or apprenticeship graduates are left unnamed: rare, and either
  answer costs little.

The threshold stays 0.5, not the gate's 0.90 or the research read's 0.6: a
wrong yes moves Education up one section and a wrong no leaves it lower on
page 1, so an even answer goes to yes. Taking the highest of four leans the
same way, a little more than three did.

Risks:
- A wrong yes puts Education above Experience for a posting that never asked;
  an engineering reader meets the degree before the work. Likeliest from
  "BS, MS or PhD" lists, which a small model may read as an ask, and from a
  team paragraph that names its PhDs.
- A wrong no leaves Education lower on page 1 for a posting that wanted the
  degree. Likeliest when the qualifications sit past 12,000 characters, or
  the ask is worded loosely ("strong academic background").
- The title block may read "Master" as a degree in a rank or a product name,
  or MS inside another abbreviation. Its examples name the common ones.
- "BS/MS" and "Bachelor's required, master's preferred" differ by a few
  words, and the answer near them will sit close to 0.5 and may move between
  model versions. The regression set holds both.
- hires_graduates may read "Early Career", "entry level" or "0-2 years" as
  graduates: the likeliest wrong yes of the block, and the cost is a junior
  posting with Education first, where it does the least harm. The regression
  set holds each beside its yes.
- hires_graduates may miss a startup's passing line ("new grads welcome",
  "open to exceptional recent graduates") deep in a long description, or past
  the 12,000 characters: a wrong no on the postings this block was added for.
- The word graduate has three senses on these pages: a new graduate, a
  graduate degree, and to graduate from a program. The first is this block's,
  the second asks_advanced_degree's; a model that mixes them still lands on
  Education first for the first two, with the wrong reason stored.
- A posting that both asks for a master's and hires graduates puts two blocks
  above the threshold; which reason Python names is Python's choice.
- A fourth block adds a fourth chance of a stray yes on every posting.
- The four numbers are a small model's and are not calibrated; 0.5 is a
  starting point to check against the regression set and the stored answers.
-->

# title_names_degree
- since: issue 627
## instructions
Does `title` name a master's degree or a doctorate as the level of candidate the job is for?
## true
The title carries PhD, doctorate, doctoral, postdoctoral, MS, MSc or master's as a degree the hire holds or is finishing.
Examples: "Software Engineer, PhD (Early Career)", "Machine Learning Engineer - PhD New Grad", "Postdoctoral Researcher", "Research Scientist (MS/PhD)", "Software Engineer, Master's Graduate".
## false
The title names no degree, or only a bachelor's. Master as a rank or a craft is a no, and so are MTS and letters that only resemble MS. Research or scientist alone is a no. So is graduate or new grad with no master's or doctorate named.
Examples: "Senior Software Engineer", "Scrum Master", "Master Data Engineer", "Member of Technical Staff", "Research Scientist", "Engineer, MS Office Integrations".

# asks_advanced_degree
- since: issue 627
## instructions
[left out of the public code: the working candidate's own material]
## true
The qualifications name a master's, a doctorate, an advanced degree or a graduate degree as something the candidate holds or is finishing. Preferred, a plus and nice to have count. So does a bachelor's required with the higher degree preferred above it.
Examples: "Master's degree in Computer Science required", "MS or PhD preferred", "PhD in CS a plus", "Advanced degree in a quantitative field", "Bachelor's required, master's preferred", "Nice to have: MS/PhD", "PhD or equivalent experience".
## false
The posting asks the candidate for neither. A list that starts at a bachelor's and only runs on through the higher degrees is a no. So is a bachelor's alone, a degree of no stated level, degrees the team holds, tuition benefits and the company's research.
Examples: "BS, MS or PhD in Computer Science or equivalent experience", "BS/MS in CS", "Bachelor's degree or equivalent experience", "Bachelor's or higher", "Our team includes PhDs from top labs", "Tuition assistance for master's programs".

# credits_advanced_degree
- since: issue 627
## instructions
Does `description` let a master's degree or a doctorate stand in for years of experience the candidate would otherwise need?
## true
The qualifications give each degree its own number of years and the higher degree needs fewer, or they say an advanced degree counts toward experience.
Examples: "BS with 5+ years of experience, or MS with 3+ years", "Bachelor's and 8 years, Master's and 6 years, or PhD and 3 years", "PhD with 0-2 years, or a bachelor's with 6+", "An advanced degree may substitute for two years of experience".
## false
Degrees and years are stated with no trade between them: one number of years for every degree, a degree list with no years, years with no degree, or experience standing in for a degree.
Examples: "BS, MS or PhD in Computer Science and 5+ years of experience", "5+ years of software engineering experience", "Bachelor's degree or equivalent experience", "4 years of experience in lieu of a degree".

# hires_graduates
- since: issue 627
## instructions
Does `description`, or `title`, say the job is for recent or upcoming graduates, or name a graduation date or window the candidate must fall in?
## true
A new graduate or university graduate role, one for students finishing a degree or people who just finished one, or a stated graduation date. Any degree level counts. Early career counts only with graduates or a graduation date named.
Examples: "2027 University Graduate - Software Engineer", "Expected graduation date of December 2026 to June 2027", "Completing or recently completed a Bachelor's or Master's degree", "Recent or upcoming BS, MS, or PhD graduates", "New grads welcome".
## false
No graduates named as the people hired, and no graduation date. Few years of experience, entry level, junior or early career alone is a no. So is a degree with no word on when it was earned, a graduate degree, and new graduates the hire mentors.
Examples: "0-2 years of experience", "Entry-level Software Engineer", "Engineer, Early Career", "Bachelor's degree required", "Graduate degree preferred", "Mentor interns and new graduates", "Not a new grad role".
