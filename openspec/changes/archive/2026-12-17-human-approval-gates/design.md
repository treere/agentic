## Context

The pipeline interpreter (`run_pipeline`) executes steps in a worker
thread; the Executor owns cancellation tokens and the run lifecycle; the
service and MCP server are thin transports over the Executor. A gate is
a synchronization point inside the step loop, so its three concerns —
where waiting happens, who may decide, and what happens on timeout —
must be decided once and shared by all transports.

## Goals / Non-Goals

**Goals:**
- A project can require human approval before any chosen step (typically
  the coder step for plan review, the integrator step for pre-commit
  review), configured in the same TOML that defines the pipeline.
- Decisions work identically from dashboard, CLI, and MCP clients.
- Zero behavior change when no gate is configured.

**Non-Goals:**
- Multi-approver quorum, timed escalation, or comment threads (v1: one
  decision, approve or reject).
- Persisting pending approvals across service restarts (a waiting run is
  in-flight work; the existing INTERRUPTED sweep already covers it).
- Editing the plan/diff at the gate (approval is a decision, not a merge tool).

## Decisions

### 1. Gate on the step *before* it runs: `gate = true`
- **Decision:** `gate`, `gate_timeout`, `gate_on_timeout` live on `StepDef`.
  When the loop reaches a gated step, it waits for a decision *before*
  executing that step's agent/command.
- **Why:** "Approve the plan" = gate on the coder step; "approve the
  diff before commit" = gate on the integrator step. One mechanism
  covers both without new step types.
- **Alternatives:** Dedicated `uses = "approve"` pseudo-steps — a second
  way to express the same pause, and ordering gets confusing on retries
  (retry_from targets). Gating the following step keeps one code path.

### 2. Waiter injected into the orchestrator; Executor owns pending state
- **Decision:** `run_pipeline(..., approval_waiter=None)` where the waiter
  is `(run_id, step_name, timeout) -> bool`. The Executor implements it
  with a per-run registry `{run_id: {"event": Event, "decision": bool}}`
  and polls the cancel token every 0.5s while waiting. `Executor.approve(run_id, approved)`
  sets the decision. The CLI foreground run supplies a stdin-prompt waiter.
- **Why:** The orchestrator stays transport-agnostic and unit-testable
  with a fake waiter; the Executor already owns per-run live state
  (tokens, futures) with the same lifetime and cleanup.
- **Alternatives:** DB-backed approval table — durable, but adds schema,
  polling, and restart semantics for a state that is definitionally
  tied to a live worker thread.

### 3. Rejection fails the run; timeout policy is per-step
- **Decision:** Reject -> run FAILED with `approval rejected at step '<name>'`
  (no retry jump, no feedback loop — the human said no). Timeout
  (when `gate_timeout > 0`) applies `gate_on_timeout`: `"abort"`
  (default, same failure) or `"approve"` (proceed, event recorded).
- **Why:** A rejection is a terminal human decision, not a step failure
  the pipeline should retry around; timeout-to-approve exists for
  low-risk gates (e.g. "wake me if I don't look in 10 min, else proceed").
- **Alternatives:** Reject-as-feedback looping back to the coder —
  attractive but turns a gate into a chat; out of scope for v1.

### 4. Cancel wins; skip is recorded, not silent
- **Decision:** The Executor waiter re-checks the run's cancel token while
  polling; a cancel during a gate resolves the run as CANCELLED.
  `skip_approvals=True` resolves gates instantly and emits
  `approval_granted` with `{"auto": true}`.
- **Why:** Matches the cancel-cooperative model everywhere else; audits
  of "why did this commit without me" must show the skip.

### 5. No waiter available -> explicit failure, never a hang
- **Decision:** If a gate is reached and `approval_waiter is None`, the
  step fails with `approval gate at step '<name>' has no approver`.
- **Why:** Library/embedded callers without a transport would otherwise
  block forever on a thread nobody can signal.

## Risks / Trade-offs

- [Waiting run holds the workspace lock] -> Inherent: a gated run is an
  active run; `gate_timeout` bounds the hold when configured.
- [Two processes (serve + MCP) sharing a DB cannot approve each other's
  gates] -> Pending state is per-process like cancel tokens today;
  documented owner responsibility, same as cancel of a foreign run.
- [Dashboard SSE through the token middleware] -> Approve endpoint is a
  normal POST; buttons reuse the existing token-header plumbing.

## Migration Plan

Additive: new optional StepDef fields (defaults off), one endpoint, one
MCP tool, CLI prompt/flag. Rollback: remove `gate = true` from pipelines.

## Open Questions

- Should `gate_on_timeout = "approve"` require an explicit second opt-in
  at submit time (`skip_approvals` already covers bulk trusted runs)?
  Current lean: step config alone is enough; the event records it.
