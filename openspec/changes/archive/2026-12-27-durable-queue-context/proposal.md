## Why

Three operational gaps from real usage: (1) the run queue is
in-memory — a service restart interrupts QUEUED runs and they must be
resubmitted by hand; (2) planner/coder/reviewer each re-explore the
repo independently (separate histories/toolsets), repeating reads;
(3) during a long step the dashboard shows nothing between start and
end (no progress signal beyond tool events).

## What Changes

- **Persistent queue resume**: QUEUED rows survive restart by
  reconstructed re-enqueue at startup (params rebuilt from the stored
  request: pipeline re-resolved, env snapshot and memory digest
  rebuilt). RUNNING rows still become INTERRUPTED (mid-step resume
  remains out of scope — see StepPersistence deferral in eval design).
- **Shared context pack**: once per run, the orchestrator builds a
  bounded repo map (file tree + planner's files_to_touch contents
  where cheap) stored on the run context and made available to
  planner/coder/reviewer prompts, replacing each role's independent
  first-50-files listing.
- **Progress events**: the tool-event streaming handler emits a
  throttled `progress` event (step, tool count, elapsed) during long
  steps so dashboards show liveness and pace without token deltas.

## Capabilities

### Modified Capabilities
- `run-queue`: QUEUED rows from a dead process are re-enqueued at startup instead of interrupted.
- `run-context`: a shared per-run context pack is built once and consumed by planner/coder/reviewer.
- `run-observability`: throttled `progress` events during long steps.

## Impact

- Code: `executor.py` (startup re-enqueue of dead-owner QUEUED rows;
  params reconstruction), `orchestrator.py` (context pack build +
  injection points), `agents/base.py` (progress throttling in the
  streaming handler), `agents/planner.py` (use pack instead of own
  listing when present).
- Behavior: fresh runs unchanged except richer shared context;
  restart no longer loses queued work (running work still interrupts).
