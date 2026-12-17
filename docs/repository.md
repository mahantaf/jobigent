# Repository map

What each path is. Each module's docstring opens by saying what it does; section marks such as §2.3 point into the full design document, which is not published, and [ARCHITECTURE.md](../ARCHITECTURE.md) is its overview.

## Top level

| Path | What it is |
|---|---|
| `src/jobagent/` | The pipeline (import name `jobagent`, the system's working name) |
| `src/jobagent/agents/` | The agents: discovery, poll, triage, tailor, review, apply, requirement extraction |
| `src/jobagent/ats/` | One reader per job board platform or company site |
| `src/jobagent/verify/` | The checks that run in code: the fact ledger, clarity, voice, PDF and review scoring |
| `src/jobagent/prompts/` | One Markdown file per model task |
| `ui/` | The console: React and TypeScript, built by Vite |
| `examples/` | The invented candidate, boards and recorded replies |
| `tests/` | The tests; none opens a socket |
| `tools/` | Command-line checks and helpers |
| `docs/` | This site and these pages |
