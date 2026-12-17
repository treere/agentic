## Context

`build_agent` constructs the agent per call; capabilities attach there.
`try_llm` currently swallows generic exceptions to None (heuristic
fallback). `UsageLimits` is a per-call run parameter in both sync and
async paths.

## Decisions

### 1. RetryOnModelErrors always on, 3 attempts with backoff (capability defaults)
- **Decision:** Attach `RetryOnModelErrors()` in `build_agent` for both
  stock and custom agents.
- **Why:** Transient errors (rate limit, unavailable, server, connection,
  empty response — the capability's default set) are the most common
  failure class observed; retrying in-framework beats heuristic fallback.

### 2. Fallback model is per-agent opt-in config
- **Decision:** `AgentDef.fallback_model: str | None`; when set,
  `ModelFallback(fallback_model)` capability attached. No default.
- **Why:** Fallback choice (cost/quality/provider) is an operator
  decision; silent provider switching without config would surprise.

### 3. UsageLimits per call from run budget
- **Decision:** `total_tokens_limit = config.max_tokens` when > 0;
  `tool_calls_limit = 100` fixed guardrail. Cross-step accounting in the
  orchestrator unchanged.
- **Why:** The per-call cap stops a single call from blowing the whole
  budget before the between-step check can fire; tool-call cap bounds
  exploration loops now that native tools exist.

## Risks / Trade-offs

- [Retries multiply cost on persistent errors] -> Bounded attempts (3)
  with backoff; fallback only when configured.
- [UsageLimits breach raises in-call] -> Surfaces as step failure with
  feedback through existing generic handling; budget semantics preserved.

## Open Questions

- Sticky fallback (`sticky=True`) when primary is down for the whole run:
  not in v1 config surface; ModelFallback default passes=1.
