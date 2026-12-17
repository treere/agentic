## Why

Model failures today degrade silently: stock-path exceptions make
`try_llm` return None and the heuristic fallback writes placeholder
output (e.g. coder `AGENT_RUN.md`) so a run can look successful without
the model having done anything. A single call can also blow past the
run token budget (checked only between steps) and loop on tool calls
until the 300s timeout.

## What Changes

- `RetryOnModelErrors` capability (same-model retries with backoff on
  transient provider errors) attached to every model call by default.
- Optional per-agent `fallback_model`: `ModelFallback` capability tries
  the fallback model when the primary fails with API/empty-response
  errors, instead of heuristic fallback.
- `UsageLimits` on every model call: `total_tokens_limit` from the
  run's `max_tokens` budget when set, plus a fixed generous
  `tool_calls_limit` guard against runaway tool loops. Limit breaches
  surface as step failures with feedback (existing budget semantics).

## Capabilities

### Modified Capabilities
- `agent-config`: agents may declare `fallback_model`.
- `run-observability`: usage-limit breaches and fallback attempts are visible as step failures/events (no silent placeholder success when a fallback model is configured and also fails: the step fails normally).

## Impact

- Code: `config.py` (`AgentDef.fallback_model`), `llm.py` (`build_agent`
  capabilities + `usage_limits` plumbing), `agents/base.py` (pass
  limits + fallback), `mcp.py` (same on async path).
- Behavior: transient provider blips retry instead of degrading;
  configured fallbacks absorb provider outages; single calls are
  hard-capped by token/tool budgets.
