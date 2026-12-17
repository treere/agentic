## Why

Every pipeline today is one linear road: a bugfix and a feature travel the
same steps, even though good pipelines for them differ (reproduce-first
for bugs, design/docs for features, lightweight for chores). Letting the
pipeline classify the task internally and route steps per kind makes one
project pipeline serve all task types instead of forcing one pipeline per
task type — or the wrong steps for half the work.

## What Changes

- Task taxonomy: `bugfix | feature | refactor | docs | chore`. The planner
  classifies every task into exactly one kind (new `kind` field on `Plan`);
  without a model, a deterministic keyword heuristic classifies from the
  task text. The classification is emitted as a `classified` event and
  stored on the run's plan.
- Per-submit override: `task_kind` (`auto` default) on submit — when set,
  it wins over planner/heuristic classification (recorded as an event);
  retry preserves it.
- Conditional routing: steps gain `when = "<condition>"`, a small safe
  expression over `kind` (e.g. `kind == "bugfix"`, `kind != "docs"`,
  `kind in ["feature", "refactor"]`, combined with `and`/`or`/`not`).
  Steps whose condition is false are skipped (recorded, no retry budget
  consumed); retry jumps landing on a skipped step flow forward to the
  next matching step. Invalid expressions and unknown kinds are rejected
  at config load.
- Classification is available from the first step: the run context starts
  from the override or the heuristic, and a planner step refines it.
- Dashboard run view shows the classified kind; stats can later group by
  it via the stored plan (no schema change in this change).

## Capabilities

### New Capabilities
- `task-classification`: kind taxonomy, planner/heuristic classification, per-submit override, safe `when` routing expressions, skip semantics.

### Modified Capabilities
- `pipeline-config`: `StepDef.when` field, validated at load against the kind taxonomy.
- `dev-agent-roles`: planner output (`Plan`) gains the `kind` field.
- `service-api`: submit accepts `task_kind` (`auto` default), stored for retry parity.
- `task-interface`: CLI `run`/`submit` gain `--task-kind`.
- `control-mcp-server`: `run_submit` gains a `task_kind` argument.

## Impact

- Code: `models.py` (`TASK_KINDS`, `Plan.kind`), `agents/planner.py`
  (LLM schema + heuristic classifier), `config.py` (`StepDef.when` +
  expression validation), `orchestrator.py` (`run_ctx.kind`, gate-order
  skip evaluation, `classified`/`step_skipped` events), `api.py`/
  `executor.py` (override plumbing), `service.py`/`mcp_server.py`/`cli.py`
  (submit fields), `ui/app.js` (kind badge on the run view).
- Behavior: pipelines without `when` are unchanged; `kind` defaults to a
  safe value for stored/legacy plans; gating still applies only to steps
  that actually run.
- Tests: classifier keywords, `when` parser/evaluator (valid + invalid
  expressions), routing skip semantics incl. retry-into-skipped-step,
  override precedence over planner, submit/retry parity via service + MCP.
