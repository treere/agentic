## Context

Executor pending state (deque, params incl. env snapshot and resolved
pipeline) is process-local. The stored request JSON already contains
the durable submit parameters. Startup sweep currently marks dead
RUNNING/QUEUED rows INTERRUPTED. Context pack: planner lists ≤50 files
alphabetically; coder has read tools; reviewer gets diff only.

## Goals / Non-Goals

**Goals:** queued work survives restart; one shared repo orientation
per run; visible progress inside long steps.

**Non-Goals:** resuming RUNNING steps mid-flight (StepPersistence-scale
feature, deferred with rationale in eval-smoke-suite design);
cross-process queue coordination.

## Decisions

### 1. Re-enqueue QUEUED rows at startup from stored requests
- **Decision:** Startup sweep splits by state: dead-owner RUNNING ->
  INTERRUPTED (as today); dead-owner QUEUED -> rebuild params via the
  normal submit preparation (env snapshot, digest, pipeline resolve
  from stored pipeline_name/request) and enqueue in created_at order.
  Rows whose stored request is missing/corrupt -> INTERRUPTED with a
  clear error.
- **Why:** QUEUED runs by definition have executed nothing, so
  reconstruction is exact and safe — unlike mid-step resume.

### 2. Context pack built once, injected where roles already look
- **Decision:** After the planner step (or at run start when no planner
  step exists, from the heuristic listing), build a bounded pack:
  file tree (pruned listing, cap) + contents of planner-declared
  `files_to_touch` (each capped, total capped). Stored on run context;
  planner prompt uses it instead of its own listing; coder brief and
  reviewer prompt include it under a size cap.
- **Why:** One exploration cost per run instead of per role; planner's
  declared files are the highest-signal contents available early.

### 3. Progress = throttled counter in the streaming handler
- **Decision:** The tool-event handler counts events per run and emits
  `progress {tool_calls, elapsed_ms}` at most every ~10 tool events
  (and only when a sink is bound, like other streaming).
- **Why:** Reuses the existing stream; avoids token-delta plumbing and
  store flooding while answering "still alive? how far?".

## Risks / Trade-offs

- [Re-enqueued run's env/digest differ from submit time] -> Acceptable:
  they reflect restart-time reality; recorded via fresh events.
- [Context pack bloat] -> Hard caps (total chars) and redaction reuse.
- [Progress events add store writes] -> Throttled by count, same sink.

## Open Questions

- Resume of RUNNING steps (StepPersistence/SQLite snapshots of
  histories + step index): revisit when restart losses hurt in
  practice; the queue persistence here is the prerequisite layer.
