## Context

`run_task()` runs to a terminal state (DONE/FAILED) with no interruption
points; the executor tracks futures but cannot stop them. `DELETE` semantics
must be defined: kill mid-tool-call (risk of half-written files) vs stop
between steps (prompt enough, safe enough). The workspace lock, branch, and
partial history must survive cancellation in a queryable state.

## Goals / Non-Goals

**Goals:**
- Cancel any active run from UI/API/CLI with one call; run ends as `CANCELLED`
  promptly (seconds, not minutes) with partial history preserved.
- No corruption: never interrupt inside a single tool call; command steps abort
  between process polls.
- Cancelled runs release the workspace lock so a corrected retry can start.

**Non-Goals:**
- Pausing/resuming runs (cancel + resubmit covers it).
- Automatic cleanup of half-written workspaces or uncommitted branches (reported, manual).
- Cancelling finished runs (409) or unknown ids (404).

## Decisions

### 1. Cooperative cancellation via threading.Event in the agent context
- **Decision:** `AgentContext.cancel: threading.Event`; interpreter checks before each step; `tools_cmd.run_command` accepts the event and kills the child process when set, returning a cancelled marker the step maps to run termination.
- **Why:** Threads can't be killed safely; cooperative checks at step boundaries + process kill in the one long-blocking call (subprocess) give prompt stops without corrupting in-tool-call invariants.
- **Alternatives:** `future.cancel()` — only works if never started; OS signals — process-wide, not per-run.

### 2. CANCELLED is a terminal outcome like DONE/FAILED
- **Decision:** `RunResult.outcome` gains `CANCELLED`; store/API/UI/CLI-watch handle it (watch exits non-zero; list shows it distinctly).
- **Why:** A third state keeps "failed on its own" distinguishable from "stopped by operator" in history and retry decisions.
- **Alternatives:** Overload FAILED with a flag — muddies queries and watch exit codes.

### 3. DELETE, not POST /cancel
- **Decision:** `DELETE /runs/{id}` → 202 (accepted, still winding down) with `active: true` until the record flips terminal; 404 unknown; 409 already terminal.
- **Why:** REST-natural; 202 reflects the cooperative (non-instant) nature honestly.
- **Alternatives:** Synchronous cancel RPC — would block the HTTP worker until the run unwinds.

### 4. Agent LLM calls are not preempted mid-flight
- **Decision:** If cancel lands during an LLM call, the call completes and the run stops before the next step; command steps are the preemptible ones.
- **Why:** No safe way to abort an in-flight model request from our side; bounding the wait to one step is acceptable and documented.
- **Alternatives:** Timeout every LLM call aggressively — changes normal-path behavior for an edge case.

## Risks / Trade-offs

- [Cancel during integrate commit] → Commit is one tool call: it completes, then the run stops; record says CANCELLED with a committed branch (explicit, queryable).
- [Subscriber sees 202 then still-RUNNING] → Detail polls/follows SSE until terminal; document the wind-down.
- [Quota burn before cancel lands] → One in-flight LLM call may still bill; cancel is prompt, not free.
- [Lock release ordering] → Release in `finally` as today; cancel path shares the same unwind.

## Migration Plan

Additive: token plumbing (default unset = never cancelled, old behavior), endpoint, button, outcome handling. Rollback: never call DELETE. Existing DBs: no schema change (outcome is a string).

## Open Questions

- Should `watch` stream a distinct `cancelled` SSE event (proposed yes, reuse `done` envelope with outcome payload)?
- Keep the uncommitted task branch on cancel, or stash it (proposed keep + report)?
