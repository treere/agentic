## Why

Once runs are launched from the UI, the missing operation is *stop*: a run
heading the wrong way (wrong workspace, runaway retry loop, burning Codex
subscription quota) can only be watched until it finishes or the server is
killed — killing the server abandons every run at once. Cooperative
cancellation gives one button per run with defined semantics.

## What Changes

- A cancel token (`threading.Event`) carried in the agent context; the pipeline
  interpreter checks it before every step and long command executions abort
  promptly; in-flight runs transition to a new `CANCELLED` outcome with the
  partial history preserved.
- `DELETE /runs/{id}`: accepts cancellation for active runs (202), 404 for
  unknown ids, 409 for already-finished runs.
- A cancel button in the run detail (visible only while active) backed by the
  endpoint; cancelling leaves the task branch as-is and reports that fact.
- Cancellation is cooperative: a step in flight finishes its current tool call
  before the run stops (no killed-half-write inside a single tool call).

## Capabilities

### New Capabilities
- `run-cancellation`: Cooperative cancel of active runs (token, `CANCELLED` outcome, `DELETE /runs/{id}`, UI cancel button).

### Modified Capabilities
- `agent-orchestration`: The interpreter honors cancellation between steps and aborts long-running command steps; partial phase history and artifacts are preserved in the record.
- `service-api`: New `DELETE /runs/{id}` endpoint (202 accepted, 404 unknown, 409 already finished).

## Impact

- Core change: cancel token plumbing through orchestrator, agent context, and command runner; new terminal outcome surfaced in store, API, CLI watch exit codes, and UI.
- A cancelled run may leave a half-written workspace and an uncommitted task branch — reported in the record, cleanup stays manual.
- No change to the happy path when cancel is never used.
