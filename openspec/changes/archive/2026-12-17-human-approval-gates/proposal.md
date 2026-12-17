## Why

dev-swarm runs are fully autonomous from submit to commit: the operator
only learns the outcome afterwards. For trusted repos that is the point —
for everything else, a human wants to eyeball the plan before code is
written and/or the diff before it is committed, without babysitting a
terminal. Making approval gates opt-in and configurable per step lets
each project choose its own supervision level: fully autonomous for
trusted automation, gated at plan/integration points for reviewed work.

## What Changes

- Pipeline steps gain opt-in approval gates in TOML: `gate = true` on a
  step pauses the run *before that step executes* until a human approves
  or rejects. Optional per-step `gate_timeout` (seconds, 0 = wait
  forever) and `gate_on_timeout = "abort" | "approve"` (default abort).
- While paused, the run record shows `phase = "approval"` and an
  `awaiting_approval` field naming the gated step; SSE clients receive
  `approval_requested` / `approval_granted` / `approval_rejected` /
  `approval_timeout` events. Rejection fails the run with a clear error
  (no retry jump); cancel still wins over a pending gate.
- Approval surfaces: `POST /runs/{id}/approve` on the HTTP service
  (plus Approve/Reject buttons in the dashboard run view), an
  `run_approve` MCP tool, a `dev-swarm approve` CLI command against a
  running service, and stdin prompting for foreground CLI `run`.
- Per-submit override: `skip_approvals` (service field, MCP tool arg,
  `--skip-approvals` CLI flag) auto-approves gates for trusted
  automation; the auto-approval is recorded as an event.
- No DB schema change: pending approvals live in the Executor (one
  `threading.Event` per gated run); a service restart closes a waiting
  run as INTERRUPTED like any other in-flight run.

## Capabilities

### New Capabilities
- `human-approval-gates`: opt-in, per-step approval pauses with timeout policy, decision events, and skip override.

### Modified Capabilities
- `pipeline-config`: `StepDef` gains `gate`, `gate_timeout`, `gate_on_timeout` with validation.
- `service-api`: `POST /runs/{id}/approve` endpoint; run payload gains `awaiting_approval`; submit gains `skip_approvals`.
- `task-interface`: foreground `run` prompts on stdin at gates (unless `--skip-approvals`); `approve` subcommand for service runs.
- `control-mcp-server` (delta against the MCP change): `run_approve` tool.

## Impact

- Code: `config.py` (StepDef fields), `orchestrator.py` (gate check in the
  step loop, waiter injection), `executor.py` (pending-approval registry,
  approve/wait methods, cancel-aware polling), `service.py` (endpoint,
  status field, dashboard buttons), `mcp_server.py` (`run_approve`),
  `cli.py` (prompt + approve command + flags), `models.py`
  (`RunConfig.skip_approvals`).
- Behavior: pipelines without `gate = true` are byte-identical in behavior;
  a gate with no approver available (library use without a waiter) fails
  the run with an explicit error instead of hanging.
- Tests: gate pause/resume/reject/timeout/skip/cancel-wins in orchestrator
  tests with a fake waiter; service approve endpoint + 401/404/409 paths;
  MCP `run_approve` round-trip; stdin prompt path via monkeypatched input.
