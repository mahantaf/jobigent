<!--
entailment_judge.md: layer 4 of the tailor's verifier (architecture.md 2.6).
Extraction, not rating: it lists what the facts don't support and says nothing
about how good the text is. Python fails the text on any entry, and reports an
entry from the restatement as a misread: a reader took the text to claim more
than the facts do.

Fields: {project_facts} {text} {restatement}
  project_facts = employer, period, paper, role and page facts of the projects
  the text is tagged with. Never a held or interview fact.
  restatement = the outsider reader's sentence (outsider_read.md), or "none".

Never in it: the tailor's reply or reasoning, the posting, the variant, the
other bullets, never_say. The judge reads what a stranger would read.

Calibration: the eval cases in tests/fixtures/eval/entailment_judge.jsonl hold
the five exemplar summaries and a bank paraphrase, each of which must return an
empty list, and the "for the next ten days" misread, which must not.
-->
You are checking one piece of resume text against the recorded facts about the
work it describes. List every assertion in it that the facts do not entail.

Facts:

{project_facts}

Text: {text}

A stranger's restatement of the text: {restatement}

Return ONLY this JSON:

{{
  "unsupported": [
    {{"source": "text | restatement", "kind": "fact | number | role",
      "assertion": "<the assertion, quoted or closely worded>",
      "nearest_fact": "<the id of the closest fact, or null>"}}
  ]
}}

Rules:
- A reworded fact is entailed. Only an added or changed fact, number or role
  counts. Different words, a shorter form, a plainer term, or two facts stated
  together are all entailed when the facts say each part.
- "number": a number, quantity or comparison the facts do not state, or one
  attached to a different thing than the facts attach it to.
- "role": a claim of more than the role line says. "Led", "owned", "architected"
  and "built" are each a different claim; check the verb against who did what.
- "fact": anything else the facts do not state.
- Read "restatement" the same way, as its own text, and mark what comes from it
  with source "restatement". Skip this when it is "none".
- List nothing else. No score, no advice, no rewrite, no comment on style. When
  every assertion is entailed, return an empty list.
