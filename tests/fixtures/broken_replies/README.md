# Replies that break a paid run (issue 1300)

Each file is one reply a model or the gateway gave, or the failure that stood for one, as a recording holds it (§3):
`api` is `claude` (llm.call) or `gateway` (llm.outside); `got` the recording; `expect` what llm does with it, `parsed`
or the reason it fails (a NeedsInput's reason, a DecideError's `rate_limited`, else the exception's class). In `got`,
`{model}` is the test's model, `{reply}` a valid reply's JSON and `{cut}` its first 40 characters, so a template is put at
any step of a bench-whole item. `tests/test_llm_breaks.py` runs every file through llm.call or llm.outside, replayed and
live against a fake SDK or transport; `tests/test_bench_whole_breaks.py` puts every template at each step of an item.
`tools/reply_fixture.py` turns a reply a paid run kept in its `replies/` into a new file here.
