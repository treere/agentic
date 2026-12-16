## Why

Every run starts with amnesia: the planner and coder see only the current task,
even though the same project failed three runs in a row on the same step last
week. That history already exists (store, events, verdicts) but is never fed
back. A bounded project memory — recent outcomes distilled into the brief —
lets agents stop repeating known mistakes without anyone hand-writing notes.

## What Changes

- At submit, the executor builds a bounded digest of the workspace's most
  recent terminal runs (date, task, outcome, failing step, one-line error/verdict).
- The digest is injected where it helps: planner input ("recent project history")
  and the coder brief (as a compact section after the latest-failure block).
- Digest is derived from the store at submit time — no new files, no MEMORY.md
  to maintain; CLI runs can opt in with `--db` pointing at a service store.
- Hard budget (chars, newest-first, redacted); empty history = empty digest, zero behavior change.

## Capabilities

### New Capabilities
- `run-memory`: History-derived per-project digest built at submit and injected into planner/coder context.

### Modified Capabilities
- `dev-agent-roles`: Planner and coder receive the project memory digest when available.
- `agent-orchestration`: The orchestrator carries the digest in run context across retries (built once per run, not per attempt).

## Impact

- Core: digest builder over existing store queries; context field plumbed to brief builders. No schema/config changes; no new dependencies.
- Cost: a few hundred tokens per run when history exists — bounded and visible in usage accounting.
