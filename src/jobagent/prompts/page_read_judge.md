<!--
page_read_judge.md: holds the page reader's takeaways against the facts (architecture.md
2.6, layer 3). One call per page. It sees only the takeaways and the facts of every
project on the page, never the page or the posting: a takeaway those facts don't
support is a misread, however faithful it is to the words. A reader combines lines,
so a takeaway is held to all of them, not to the line it points to. Extraction, not
rating. What a misread means is Python's, by that line (verify/page_read.py).

Fields: {facts} {takeaways}

The set in tests/fixtures/eval/page_read.jsonl plants what it must catch: "for the
next ten days" read as a duration, a plural the facts record one of, an inflated
[left out of the public code: the working candidate's own material]
-->
A reader wrote these takeaways after reading a resume once. List every takeaway
the facts don't support. A reader combines what several lines say, so hold each
takeaway to all the facts below and the employment dates together: it is supported
when facts of any project, or several taken together, say what it says.

## The facts

{facts}

## The takeaways

{takeaways}

## What counts

A takeaway is a misread when it says something those facts don't, such as:
- a number that measures something other than what the facts say it measures, or a
  number the facts don't hold;
- a plural where the facts record one thing, or one where they record several;
- a duration the facts don't state, or a date read as a duration;
- more scope, ownership or seniority than any `Role` line of the projects it draws on records;
- a technology, employer or result the facts don't name.

A takeaway is fine when it is plainer, shorter or less specific than the facts, or
draws a conclusion any engineer would draw from them. Don't list a takeaway for
leaving something out.

Return ONLY this JSON, with an empty list when every takeaway is supported:

{{
  "misreads": [
    {{"takeaway": "<T1>", "claim": "<what it says that the facts don't>", "nearest_fact": "<the closest fact's ID, or null>"}}
  ]
}}
