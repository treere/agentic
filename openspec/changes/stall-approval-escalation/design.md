## Context

No-progress tracking today: per-step fingerprint, second consecutive
identical failure fails the run. Approval infrastructure (Executor
pending registry, waiter protocol, dashboard/MCP/CLI decisions) is
transport-agnostic and keyed by run+step — a stall escalation is just
another waiter invocation.

## Decisions

### 1. Threshold semantics: count of consecutive identical failures
- **Decision:** `stall_gate_after = N` (N>=2): when a step's identical-
  failure count reaches N, escalate instead of failing. N=0 (default):
  current behavior (fail at count 2). N=1 behaves like 0.
- **Why:** Counts (not booleans) let operators pick "ask me after the
  second identical failure" vs "let it burn 3 attempts first".

### 2. Escalation reuses the gate waiter verbatim
- **Decision:** Same `approval_waiter(run_id, step)` call, same pending
  registry (step name shown as awaiting_approval), same decide
  endpoints. `ApprovalEvent` gains optional `reason` ("stall").
  Timeout during stall wait counts as reject (fail no-progress).
- **Why:** Zero new transport surface; dashboard buttons just work.

### 3. Approve resets the step's counter, then normal routing resumes
- **Decision:** On approve, clear that step's fingerprint+count and
  fall through to the existing retry routing for this failure.
- **Why:** A human "continue" means "try again from here"; re-escalation
  requires a fresh identical-failure streak.

## Risks / Trade-offs

- [Human approves repeatedly, loop resumes] -> Each escalation needs a
  fresh streak of N identical failures; global iteration cap still bounds.
- [No waiter (library/CLI foreground)] -> Falls back to no-progress fail;
  CLI foreground supplies stdin waiter as for static gates.
