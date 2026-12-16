## 1. Digest builder

- [x] 1.1 Implement store query + template digest (last 5 terminal runs for exact workspace: date/task/outcome/failing-step/error snippet, redacted, ≤2k chars, newest-first)
- [x] 1.2 Carry an immutable `memory_digest` in run context (built once at submit by executor; core accepts it explicitly, CLI via optional `--db`)

## 2. Injection

- [x] 2.1 Add digest section to planner prompt; add "Project history" section to the coder brief after latest-failure
- [x] 2.2 Keep reviewer/integrator inputs unchanged (no digest)

## 3. Verification

- [x] 3.1 Add automated tests: digest content/budget/redaction from fixture history, empty history = unchanged prompts, planner and coder receive it, reviewer does not, digest stable across retries
- [x] 3.2 Update README (memory digest: source, budget, CLI `--db` opt-in)
