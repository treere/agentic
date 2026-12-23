## Why

Submitting a second task to a busy workspace is rejected outright
(409 `workspace busy`) even when the operator simply wants it to run
next. There is also no way to see what is waiting, in what order, or
to withdraw a queued run — the queue is an invisible ThreadPoolExecutor
internal for cross-workspace overflow, and a hard wall for same-repo work.

## What Changes

- **Always queue**: every accepted submit enters a per-workspace FIFO
  queue instead of being rejected when the workspace is busy. Worktree
  runs keep their unique keys and never block each other. Global pool
  size (`--workers`) still bounds total concurrent execution, with
  head-of-line avoidance: a worker never idles behind a workspace-blocked
  head entry while other workspaces have runnable runs.
- **Explicit QUEUED state**: queued rows carry outcome `QUEUED` (with
  enqueue position exposed), transitioning to `RUNNING` only when a
  worker actually starts them. All existing `outcome != RUNNING`
  terminality checks are updated to treat QUEUED as non-terminal.
- **Queue visibility & control**: `GET /queue` on the service, a
  `queue_list` MCP tool, a `dev-swarm queue` CLI listing, cancel of a
  queued run (removed from queue, marked CANCELLED), and dashboard
  QUEUED badges with per-workspace position in the runs list.
- **Restart semantics**: queued rows owned by a dead process are swept
  to INTERRUPTED at startup like running ones; graceful shutdown
  interrupts pending entries instead of silently dropping them.

## Capabilities

### New Capabilities
- `run-queue`: FIFO queueing per workspace key, QUEUED lifecycle state, queue introspection and cancellation.

### Modified Capabilities
- `service-api`: submit no longer 409s on busy workspace; `/queue` endpoint; run payloads expose `queue_position`.
- `task-interface`: `dev-swarm queue` listing command.
- `control-mcp-server`: `queue_list` tool; cancel distinguishes queued vs running.

## Impact

- Code: `executor.py` (pending deque + condition scheduler replacing
  direct pool submission, QUEUED transitions, queued cancel,
  `queue_snapshot()`), `store.py` (sweep/prune/stats handle QUEUED),
  `service.py` (endpoint, payload field, cancel status), `mcp_server.py`,
  `cli.py`/`cli_history.py` (queue command), `ui/app.js` (QUEUED pill + position, queue panel with cancel,
  queued banner on run detail).
- Behavior: busy-workspace submits now succeed with a queued run id;
  `is_active`/`active` means actually executing (queued is not active).
- Tests: same-workspace FIFO order, cross-workspace parallelism not
  blocked by a busy head, queued cancel, pool bound respected, restart
  sweep of queued rows, endpoint/tool/CLI listings.
