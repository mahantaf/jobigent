Gateway replies for `llm.decide` (issue 233), in the shape TypeSafe's API and Vercel's AI Gateway give them: `answers`
keyed by question name, each `{type, choice, confidence, probabilities}`; `usage` `{input_tokens, output_tokens}`;
`provider_metadata.gateway.cost` in dollars as a string. The tests place each under the replay key of the request they
send, `{model, status, body}`, so editing `jev_requirements.md` changes no file here. `rate_limited.json` and
`invalid.json` are a 429 and a 422 as the gateway answers them.
