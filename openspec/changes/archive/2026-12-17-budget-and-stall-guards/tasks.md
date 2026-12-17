## 1. Budget fast-fail

- [x] 1.1 `try_llm`: re-raise `UsageLimitExceeded` (never degrade/fallback) on stock, prompted and text paths; MCP async path likewise
- [x] 1.2 Orchestrator: `budget_exceeded` StepOutcome from role handlers; loop fails immediately naming step; emit `budget_warning` at start when max_tokens == 0

## 2. No-progress early stop

- [x] 2.1 Failure fingerprint (normalized feedback) tracked per step in run context; second consecutive identical failure -> FAILED no-progress

## 3. Verification

- [x] 3.1 Tests: breach propagates (no fallback writes), loop fails fast naming step; no-progress triggers on identical repeat, not on differing failures; warning emitted only when unlimited
- [x] 3.2 Full suite green; live re-run of stress scenarios B and D expectations (fast fail, bounded tokens)
