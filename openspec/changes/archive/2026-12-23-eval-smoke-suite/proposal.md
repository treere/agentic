## Why

Agent-quality changes (tools, history, prompts, routing) are currently
verified by unit tests with fakes and occasional manual smoke runs —
there is no reproducible end-to-end scenario suite that exercises the
full loop (read tools -> structured edits -> tests -> review ->
integrate) against a scripted model, nor a gated live-model variant.
Regressions in real model behavior are discovered by accident.

## What Changes

- Deterministic eval scenarios (`tests/test_eval_smoke.py`) driving the
  real pipeline with a scripted `FunctionModel`: (1) bugfix where the
  coder must read a file via native tools before patching correctly;
  (2) risk gate pause/resume ordering; (3) memory recall visible in
  the planner context. Each asserts final repo/pipeline state, not
  just mocks.
- Optional live scenario gated by `DEV_SWARM_EVAL_LIVE=1` (+ optional
  `DEV_SWARM_EVAL_ENV_FILE`): runs the same mul-bugfix pipeline against
  the configured custom model; skipped by default in every environment.
- StepPersistence from pydantic-ai-harness evaluated and **deferred**
  with rationale (see design): resume semantics for worktree/lock/gate
  state are a separate, larger change.

## Capabilities

### New Capabilities
- `eval-smoke-suite`: deterministic scripted-model end-to-end scenarios plus an opt-in live-model scenario.

## Impact

- Code: tests only (+ README note). No production code changes.
