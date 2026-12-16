## Why

Today dev-swarm only runs in the foreground via CLI: you launch it, wait, and read the final outcome. For an autonomous agent team you need to fire off work, do something else, and watch progress live — which requires a service with a queryable run history plus a minimal UI to see what's happening.

## What Changes

- A long-running HTTP service wrapping the existing `run_task()` core: submit a task, get a run id immediately, execution continues in the background.
- A persistent, queryable run store (records + phase history + structured events), replacing today's write-only JSON files.
- A server-sent events (SSE) stream per run so clients/UIs receive phase transitions and progress live.
- A minimal single-page web UI served by the service: runs list, run detail with phase timeline, verdicts, and branch/commit outcome.
- A thin service client mode in the CLI (`submit` + `watch`) reusing the same API.

## Capabilities

### New Capabilities
- `service-api`: HTTP endpoints to submit tasks, list/get runs, and stream run events live (SSE).
- `web-ui`: Minimal dashboard (no build step) served by the service to observe runs: list, detail, phase timeline, outcome.

### Modified Capabilities
- `task-interface`: Submission becomes asynchronous via the service (returns a run id immediately; execution in background) while the CLI keeps its blocking mode; run records become listable/queryable, not just single-file JSON.
- `run-observability`: Structured run events are persisted to the run store and exposed for streaming/querying, in addition to Logfire/OTel traces.

## Impact

- New code: HTTP service layer, background run executor, run store, SSE streaming, static UI page, CLI service-client commands.
- Dependencies: a Python HTTP framework (proposed: FastAPI + uvicorn) and its SSE support; UI is dependency-free (vanilla JS, no build).
- Existing code: `run_task()` core and orchestrator reused unchanged; CLI gains new subcommands, existing ones keep working.
- Operations: the service is a new long-running process; workspaces it operates on must be reachable from it; same workspace lock/branch/push policies apply.
