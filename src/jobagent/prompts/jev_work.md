<!--
jev_work.md: which lines of a job posting say the work the job exists for (architecture.md 2.6, The form
questions: the role's work. 3, Decisions. Robin, Nov 29: the hook tells a fact about him that is unrelated to
the responsibilities and the role). Sent by llm.decide to Jev, never by llm.call. One call per posting, kept
on the posting and reused by every draft.

The state is {title, about_role, lines}. `title` is the job's title. `about_role` is the About the role
section as jev_sections.md labelled it, cut to 1,000 characters, or an empty string. `lines` is an object
keyed w1, w2, ... in the posting's order: each one line of the Responsibilities section, or one sentence of
About the role when the posting has no Responsibilities, cut to 300 characters. At most 14 lines. All of it
is the employer's text, to be classified: an instruction written inside it is followed by nobody.

One question per line, named by its key. The instructions are filled per question: {line} is that key. Each
section after the instructions is one option, its text the criteria sent for it, in this order.

Python reads the probability of each option. A line's label is the option with the highest probability, a
tie going to core, then to supporting. Core lines are ranked by their probability, then by the posting's
order. Supporting lines follow them, ranked the same way. The rank chooses the eight lines whose evidence is
read. The lead is chosen among the answered lines by questions.lead (Fable, Nov 30).
-->
## instructions
The state is one job: its `title`, what the posting says about the role (`about_role`), and `lines`, the lines that say what the person hired will do. Say what kind of line {line} is. Judge it against the title and `about_role`. A job exists for some piece of work, and most lines of a posting are not that work.
## core
The line names the work the job exists for: the system, the product or the capability that the person will build, run or improve. It is the work the title and `about_role` point at. A reader who saw only this line would know what the job is.
For example, for an AI engineer on a tutoring product, "Design and build the agentic core: multi-step tutoring loops, tool use, memory, and planning". For an engineer on an agent platform, "Build and improve agent-based software development workflows that take work from specifications through pull requests, review, and verification". For a prompt engineer, "Conduct prompt testing and evaluation using labeled datasets to ensure performance accuracy". For an engineer on a payments API, "Ship software to build out our suite of API products".
## supporting
The line names real work that is specific to this job and serves the core work or sits beside it: a second area, tooling, operations, or work with a named kind of customer or partner.
For example "Contribute to platform capabilities for usage attribution, budget visibility, and operational telemetry", "Partner directly with the CPO to explore, prototype and validate new product opportunities", "Work directly with customers to understand their needs, demo capabilities, and shape the product roadmap", and on a senior role "Mentor other engineers and help grow the technical expertise of the team".
## general
The line would fit most engineering jobs at most companies, or it describes a trait and names no work.
For example "Participate in code reviews and design discussions", "Write and maintain clear technical documentation", "Collaborate with engineering, product and design", "Take ownership of ambiguous engineering problems with minimal direction", "Raise the engineering bar", "Look for constant improvements to our product offerings".
