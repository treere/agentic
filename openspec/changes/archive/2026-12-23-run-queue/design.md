## Context

Today `Executor.submit` registers the workspace key in `_active` and
raises `WorkspaceBusyError` on collision; otherwise it submits straight
to a `ThreadPoolExecutor`. Consequences: same-workspace bursts are
rejected, cross-workspace overflow queues invisibly inside the pool,
and a blocked head entry would waste workers if we simply made pool
threads wait on per-workspace locks.

## Goals / Non-Goals

**Goals:** every valid submit is accepted and eventually runs in
per-workspace FIFO order; queue state is observable and cancellable
from every surface; no worker idles behind a blocked workspace.

**Non-Goals:** priorities/reordering (FIFO only), persisted queue
survival across restarts (sweep marks orphans INTERRUPTED), changing
pool size semantics (`--workers` still bounds concurrency).

## Decisions

### 1. Explicit QUEUED outcome state
- **Decision:** New runs are created with outcome `QUEUED`; the worker
  that starts them flips to `RUNNING` before executing. Terminality
  checks (`!= RUNNING`) become `not in (RUNNING, QUEUED)` in stats,
  memory digest, prune (SQL + preview), event-stream termination and
  cancel paths. The startup sweep covers both states.
- **Why:** Clients must distinguish "waiting" from "executing" — the
  whole point of queue visibility. One extra state, updated everywhere
  (enumerated consumers make this grep-able and testable).

### 2. Scheduler with per-key eligibility, not blocking workers
- **Decision:** Replace direct pool submission with N worker threads +
  a `Condition`: pending deque of submissions; a worker picks the
  first pending entry whose lock key (workspace, or unique worktree
  key) is not currently running; keys held only while executing.
- **Why:** FIFO per workspace with no head-of-line blocking across
  workspaces, and pool bound still exact. Blocking-on-lock workers
  would silently shrink effective concurrency under same-repo bursts.

### 3. Queued cancel is removal, reported distinctly
- **Decision:** `Executor.cancel` returns a status: `queued-cancelled`
  (removed from pending, row CANCELLED with `cancelled while queued`),
  `cancelling` (running token set), or not-found handled by callers.
  Transports map queued-cancelled to the same 202 with distinct status
  strings the dashboard already renders.
- **Why:** Operators must be able to withdraw queued work; distinct
  status avoids pretending a worker was signalled.

### 4. Queue introspection is read-only and ordered
- **Decision:** `queue_snapshot()` returns pending entries in global
  FIFO order with per-workspace position (1-based among same-key
  pending) and enqueue timestamp; exposed via `GET /queue`, MCP
  `queue_list`, CLI `queue`, and `queue_position` on run payloads.
- **Why:** One ordering definition everywhere; position answers
  "when will mine start" per workspace, which is the operator question.

## Risks / Trade-offs

- [QUEUED rows from a dead process linger until next startup sweep]
  -> Sweep extended to QUEUED; documented.
- [Snapshot/multi-process: another process's queue is invisible]
  -> In-memory scheduler is per-process like cancel tokens today;
  DB rows still show QUEUED state cross-process, positions are local.
- [Unbounded queue growth] -> Same acceptance surface as today's pool
  queue; daily budget gate still applies at submit.

## Open Questions

- Priority/preemption for urgent tasks: deferred; FIFO is the contract.

## UI treatment

- Runs list / project view: QUEUED pill (distinct style) with
  `#<position>` suffix from the payload's `queue_position`.
- Runs view queue panel: ordered pending entries (task, workspace,
  waited-since, position) with Cancel buttons, fed by the existing
  `/runs/events` snapshot (QUEUED rows are part of it) — no extra polling.
- Run detail: queued banner ("Queued — position N for this workspace")
  with Cancel; approve/reject controls remain exclusive to gate waits.

### 5. Editing queued runs mutates pending params + stored request together
- **Decision:** `update_queued` validates like submit, then rewrites both
  the in-memory pending params and the stored `request` JSON (retry
  parity), under the scheduler lock. Workspace is immutable (that is a
  cancel + resubmit). Promote moves the entry to just behind the last
  running/started same-key entry — head of its pending segment.
- **Why:** Execution reads pending params at start time, so editing the
  pending record is sufficient and atomic; stored-request sync keeps
  retry semantics honest.
