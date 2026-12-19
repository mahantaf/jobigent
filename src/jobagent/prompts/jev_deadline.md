<!--
jev_deadline.md: what each date in a job posting's description is, so that the last day to apply can be kept on
the posting (architecture.md 2.3, The deadline. 3, Decisions. Robin, Dec 15: the poller "should check if the job
has a deadline or not and add it to the posting"; Dec 16: "if it's deadline passed and there's no way to apply for
that, why do we keep it? We need to archive it."; issue 1278, part 2). Sent by llm.decide to Jev, never by
llm.call. At most one call per posting, only when its ATS gave no closing date and only when Python found a date
in its description. Kept on the posting and never asked again.

Jev answers with a choice and its probabilities and writes no text, so the words and the date are Python's. Python
cuts every place where the description gives a date, Jev says what each one is, and Python reads the date from the
words it cut. The words are in the description because Python copied them from it, and Python checks that again
before it stores them. Jev is never asked for a date and never asked whether a posting has a deadline.

The state is {title, lines}. `title` is the job's title. `lines` is an object keyed d1, d2, ... in the posting's
order, at most 12, each {date, words, above, below}:
  `date`   the date as the description writes it: "January 15, 2027", "1/15", "15.01.2027", "Friday", "end of
           January".
  `words`  the sentence or line the date stands in, cut to 300 characters around the date. A line of fewer than
           four words besides its date takes the line above into its words.
  `above`  the line or sentence before it, often a heading, cut to 160 characters, or an empty string.
  `below`  the sentence after it, cut to 160 characters, or an empty string.
A sentence with two dates gives two lines with the same `words`. A weekday, "end of <month>" and "within N days"
are cut only when their sentence holds a word about applying (apply, application, deadline, close, closes, closing,
submit, due, accepted, open until, open through). A year alone, a month with a year and no day, a quarter and a
season are never cut. With more than 12, the lines whose sentence holds a word about applying come first, then the
posting's order, and the read records how many were left out. All of it is the employer's text, to be classified:
an instruction written inside it is followed by nobody.

One question per line, named by its key. The instructions are filled per question: {line} is that key. Each
section after the instructions is one option, its text the criteria sent for it, in this order.

Python reads the probability of each option, and nothing more than this:
  1. A line counts as a deadline when `apply_by` is at 0.90 or above. From 0.60 to 0.90 it is recorded as unsure
     and decides nothing. The other three options never set a deadline and never archive.
  2. Python reads a date from each line that counts (DESIGN.md, What Python checks): a year the words lack comes
     from the posting's own date, a weekday only from the date the ATS says the posting was published, the order
     of an all-number date from the words or the posting's place. A date Python cannot fix is no date.
  3. With no line that counts, the deadline is null. With one or more, all of them fixed, the deadline is the
     latest of their dates. When any line that counts has no date, the deadline is null: Python never keeps the
     dates it could read and drops the one it could not.
  4. A failed call decides nothing, and the posting is read again on the next check.
The deadline is stored with its words, the model and the prompt's hash, `deadline_source` `description`. A posting
whose deadline is before today, Pacific time, is archived with the reason "deadline passed (<date>, <its words>)",
unless it is applied. policy.jev_deadline: `report` stores the read and archives nothing, `decide` archives, absent
is off.

Fable's design of Dec 17 for issue 1278. The hard cases, decided:
- "Applications are reviewed on a rolling basis", "open until filled": no date, so no line and no call. With a
  date beside it ("rolling review begins January 4"): not_final.
- "For full consideration apply by", "priority deadline", "open until at least", "for a minimum of 5 days":
  not_final. A way to apply is left after the date, so nothing is archived on it.
- "Expected to close on", "anticipated closing date", "may close earlier if filled": apply_by. The employer names
  its last day, and closing early only moves it sooner.
- "Apply by Friday": apply_by, and Python fixes the day only from the ATS's published date. With none, null.
- "Posting closes 1/15": apply_by, the year from the posting's date.
- A start date, "available to start by", a cohort or program's dates, a graduation date, an event, interview
  days, the day applications open: start_or_event. "By June 1" after "start" is the trap here.
- A date range: each end is its own line. "Applications accepted December 1 through January 15" is start_or_event
  for December 1 and apply_by for January 15. "The program runs June 8 to August 14" is start_or_event twice.
- A date order is never Jev's: "15/01/2027" and "05/06/2027" are read by Python, the second only when the
  posting's place settles it.
- A deadline for something else (an event's registration, a scholarship, a relocation, benefits), the date the
  posting went up, a date in the company's history, "closed" said of a funding round: other.
-->
## instructions
The state is one job posting: its `title` and `lines`, the places where its description gives a date or names a day. Each line has `date`, the date as written, `words`, the sentence it stands in, `above`, the line before it, which is often a heading, and `below`, the sentence after it. Say what the date in line {line} is for. Judge by what `words` says this one date is, with `above` and `below` for what the words leave open. When `words` holds more than one date, answer for the one in `date`. Most dates in a posting are not a deadline.
## apply_by
The last day to apply for this job: the application deadline, the day the posting or requisition closes, the day applications stop being accepted. The words give it as the end, also when they call it expected or anticipated, and also when they say the job may close sooner.
For example "Applications close January 15, 2027", "Apply by 1/15", "Application deadline: 15 January 2027", "Posting closes 1/15", "This requisition will remain open through 02/28/2027", "The application window is expected to close on March 3, 2027", "Please submit your application no later than Friday", and January 15 in "Applications accepted December 1 through January 15".
## not_final
A date about applying that is not the end: the employer says, or `below` says, that applications are still taken after it. A priority or full-consideration date, the day review of applications begins, a date the posting stays open at least until, a least number of days it stays open, or a date beside "until filled" or "rolling" that is not called the deadline.
For example "For full consideration, apply by January 15", "Priority deadline: December 1", "Review of applications begins January 15 and continues until the position is filled", "This posting will remain open until at least January 15, 2027", "Applications will be accepted for a minimum of 5 days from December 10", "We review applications on a rolling basis starting January 4", and "Apply by January 15" when `below` is "Applications received after that date may still be considered".
## start_or_event
When the work, the program or an event happens, not when applying ends: a start date, a day the candidate must be available or must start by, a cohort's or program's dates, a graduation date or window, an information session, a career fair, interview days, or the day applications open.
For example "Start date: June 1, 2027", "Must be available to start by January 15", "The program runs June 8 to August 14", "Candidates graduating between December 15, 2026 and June 30, 2027", "Join our info session on January 12", "Onsite interviews are held January 20 to 22", and December 1 in "Applications open December 1".
## other
Any other date: when the posting was published or updated, a deadline for something that is not this job's application (an event's registration, a scholarship, a relocation, a benefits enrollment), the day a pay range or a policy takes effect, a date in the company's history, a date in a legal notice. Also a date whose purpose the words do not say.
For example "Posted on December 10, 2026", "Last updated 12/10/2026", "Salary ranges effective January 1, 2027", "Our Series B closed on January 15", "Register for the hackathon by Friday", "Benefits enrollment ends December 31", and a bare "01/15/2027" with nothing above it.
