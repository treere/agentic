## Why

Stress testing exposed two costly failure modes:

1. **Budget breach degrades instead of stopping.** With
   `max_tokens=4000`, calls breaching the per-call UsageLimit were
   swallowed, the heuristic fallback wrote placeholder files, and the
   run burned 360s over four doomed attempts — while recording almost
   none of the spent tokens (stress scenario D).
2. **Hopeless tasks repeat the identical failure until the iteration
   cap.** Contradictory tests burned 223,809 tokens over 336s with the
   same failure signature recurring (scenario B). An unlimited token
   budget (`max_tokens=0`, the default) gave no warning either.

## What Changes

- **Budget fast-fail**: `UsageLimitExceeded` from a model call is
  re-raised by the call layer (never heuristic fallback, no placeholder
  writes) and translated by the orchestrator into an immediate run
  failure: `token budget exceeded in model call at step '<name>'`.
  No retries are spent after a breach.
- **No-progress early stop**: the orchestrator fingerprints step
  failure feedback (normalized); when the same fingerprint repeats on
  consecutive attempts of the same step, the run fails fast with
  `no progress: identical failure repeated at step '<name>'` instead of
  exhausting the iteration budget.
- **Unlimited-budget warning**: submitting with `max_tokens=0` (the
  default) emits a `budget_warning` event so long autonomous runs are
  visibly uncapped in dashboards/history.

## Capabilities

### New Capabilities
- `budget-and-stall-guards`: budget fast-fail, repeated-failure early stop, unlimited-budget warning.

### Modified Capabilities
- `service-api`: submit payloads/events surface the budget warning; no endpoint changes.

## Impact

- Code: `agents/base.py` (re-raise UsageLimitExceeded), `llm.py`
  (classify breach vs compat degradation), `orchestrator.py`
  (StepOutcome budget flag, fingerprint tracking, warning event),
  `events.py` (BudgetWarning payload if modeled).
- Behavior: runs without breaches/repeated failures unchanged;
  heuristic fallback no longer fires after a budget breach.
- Deferred follow-up: escalating a stall to a human approval gate
  instead of failing (needs dashboard UX work; noted in design).
