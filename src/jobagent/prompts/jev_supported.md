<!--
jev_supported.md: does a claim say only what its sources state (architecture.md 2.6, The form questions: company
research, kept honest. 3, Decisions). Sent by llm.decide to Jev, never by llm.call.

The state is {claim, sources}: one sentence, and the texts it rests on, each under a key. One question, `claim`.
Each section after the instructions is one option, its text the criteria sent for it, in this order.

Python reads the probability of `supported`. Under policy.supported_threshold (absent 0.80): a company note is
dropped. A draft's company sentence is flagged for the edit pass with the reason "says more about the company
than its sources do". A sentence about the user's work is recorded only, until round 2's labels set its threshold.
-->
## instructions
The state holds a `claim`, one sentence, and its `sources`, the only texts it may rest on. Decide whether everything the claim states as fact is stated in the sources. Wording may differ. A fact may be left out. Nothing may be added: no product, customer, number, quality or purpose that the sources do not state. The author's own wishes and interests in the claim ("I want", "I am interested in") are not facts to check.
## supported
Every fact in the claim is stated in the sources, in the same or other words, or follows plainly from one of them.
## goes_beyond
The claim states something the sources do not: a product, a user, a figure, a result, praise, or a purpose the sources never give.
