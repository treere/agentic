## Context

Unit tests fake the model at various seams; smoke runs against the live
gateway are manual and unrecorded. An eval layer between them —
scripted model, real pipeline, real git/filesystem — gives repeatable
behavioral coverage, and an env-gated live twin gives periodic truth.

## Decisions

### 1. Scripted FunctionModel through the real coder path
- **Decision:** Eval coder uses `run_agent_llm`-equivalent plumbing via
  monkeypatched `coder.run_agent_llm` returning a scripted agent
  (PromptedOutput + read toolset, deps=Workspace) whose handler first
  calls `read_file` then emits the patch JSON as text.
- **Why:** Exercises tool calling, structured-output parsing, atomic
  patch application, tester, reviewer and integrator for real; only
  the model's judgment is scripted.

### 2. Live scenario is opt-in by environment, never in default runs
- **Decision:** `DEV_SWARM_EVAL_LIVE=1` required; credentials come from
  `DEV_SWARM_EVAL_ENV_FILE` or the ambient env. Default: skipped.
- **Why:** CI and contributor runs must stay offline/deterministic.

### 3. StepPersistence deferred (evaluated)
- **Decision:** Not adopted now. Resuming a run requires re-entry
  semantics for worktree creation, flock ownership, pending approval
  gates and per-agent histories — none of which a step snapshot alone
  restores. Current mitigation (startup sweep -> INTERRUPTED) is
  documented. Revisit when restart-survival becomes a requirement
  (multi-process service or long-running unattended runs).

## Risks / Trade-offs

- [Scripted handler brittleness vs SDK internals] -> Handler uses only
  public message/part types; scenario failures localize to the eval.

## Open Questions

- Real-model eval dataset (assertions over behavior quality scores)
  remains future work; this suite asserts outcomes, not style.
