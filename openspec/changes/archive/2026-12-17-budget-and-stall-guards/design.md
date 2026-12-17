## Context

From `try_llm`, a breached call currently looks like any other model
error: return None -> caller heuristic fallback -> step may "succeed"
with placeholder output. The orchestrator's between-step budget check
also misses breached calls because their usage is never recorded (the
SDK's `UsageLimitExceeded` carries only a message — verified against
2.81; no partial usage is exposed).

## Goals / Non-Goals

**Goals:** a budget breach ends the run promptly and visibly; identical
repeated failures stop early; unlimited budgets are announced.

**Non-Goals:** partial-usage accounting for breached calls (not exposed
by the SDK); human escalation on stall (follow-up using approval gates);
changing default budgets (still opt-in caps).

## Decisions

### 1. UsageLimitExceeded propagates like RunCancelled, mapped to a dedicated outcome
- **Decision:** `try_llm` re-raises `UsageLimitExceeded` (both paths;
  on the custom ladder it is NOT a compat failure and never degrades).
  `_run_agent_step` catches it per role and returns
  `StepOutcome(ok=False, budget_exceeded=True, feedback="token budget exceeded in model call")`.
  The loop returns `_fail` immediately on `budget_exceeded` — no retry,
  no fallback side effects for that step.
- **Why:** The budget is an operator-set hard constraint; treating its
  breach as a generic step failure that retries/fallbacks defeats it.

### 2. No-progress = same normalized feedback twice in a row on the same step
- **Decision:** `_RunContext.last_failure: tuple[step_name, fingerprint] | None`.
  Fingerprint = normalized feedback (lowercase, whitespace-collapsed,
  truncated). On a failed outcome, if it matches the previous failure
  for the same step, fail fast; otherwise store and continue. Any
  success (or different step) resets/updates appropriately: only
  *consecutive identical* failures on the same step trigger.
- **Why:** Two identical failures in a row is strong evidence the loop
  cannot self-correct (same brief, same history direction); one repeat
  is still cheap insurance against flaky tests.
- **Alternatives:** N=3 repeats — slower to save; N=1 (never retry same
  failure) — too aggressive for flaky tests/model variance.

### 3. Unlimited budget warns once per run
- **Decision:** At run start (orchestrator), if `config.max_tokens == 0`,
  emit `budget_warning` event `{reason: "unlimited"}`.
- **Why:** The default is legitimatelyused for short interactive runs;
  visibility without behavior change nudges operators to cap long ones.

## Risks / Trade-offs

- [Breached call's tokens unrecorded] -> Documented SDK limitation;
  fast-fail bounds total waste to one capped call per run.
- [False no-progress stop on flaky-identical errors] -> Fingerprint is
  on normalized feedback text; flaky tests usually vary. Threshold 2.

## Open Questions

- Escalate-to-gate on stall instead of failing: follow-up proposal
  reusing approval infrastructure.
