## Context

Read tools now expose file contents to the model; histories persist
across attempts; budgets were per-run only. Each item closes one of
those gaps with mechanisms already in the codebase (redact(),
json_extract aggregates, env-gated knobs).

## Decisions

### 1. Redact at the tool boundary, reusing existing redaction
- **Decision:** `read_file` and `grep` return `redact(text)` output.
  The executor already registers workspace `.env` values (and secret-
  named env vars) at submit, so exact-value masking applies.
- **Why:** Tool results are the one unredacted path into model context
  and persisted history; boundary redaction covers all consumers.

### 2. Trim histories by complete turns, first + recent
- **Decision:** `_trim_history(messages, cap_turns=20)`: group into
  (request, response) turns; keep turn 0 and the most recent turns
  fitting the cap; applied to the stored list in place at seed time.
- **Why:** Splitting a tool call from its result breaks provider
  invariants; turn-aware trimming is the safe subset of compaction
  without an extra model call.
- **Alternatives:** LLM summarization compaction — follow-up if trimmed
  histories lose needed context in practice.

### 3. Daily budget as env knob checked at submit, workspace-scoped
- **Decision:** `DEV_SWARM_DAILY_TOKEN_BUDGET` parsed at Executor
  construction; `store.tokens_today(workspace)` sums tokens_in/out from
  today's step events for that workspace; submit raises ValueError
  (422 on HTTP) when already over.
- **Why:** Env knobs match existing operator config patterns
  (DEV_SWARM_TOKEN); submit-time check fails fast before any spend.

### 4. Health mirrors the auth middleware's open-path policy
- **Decision:** `GET /health` outside the token-gated prefixes,
  returning `{status, version, active_runs}`.
- **Why:** Supervision/scripts need liveness without credentials;
  payload contains no run data.

## Risks / Trade-offs

- [Redaction over-masks legit code] -> Patterns are the existing
  conservative set; exact-value masking only for registered secrets.
- [Trimming drops early context] -> First turn retained (task+initial
  instructions); brief channel still carries structured feedback.

## Open Questions

- USD spend budgets (pricing tables) — deferred; token budget is the
  provider-agnostic proxy available today.
