## 1. Resilience capabilities

- [x] 1.1 `AgentDef.fallback_model`; attach `RetryOnModelErrors` always and `ModelFallback` when configured (build_agent, stock + custom)
- [x] 1.2 Plumb fallback through MCP async path identically

## 2. Usage limits

- [x] 2.1 `UsageLimits(total_tokens_limit=ctx.config.max_tokens or None, tool_calls_limit=100)` on sync, custom-text and async calls

## 3. Verification

- [x] 3.1 Tests: transient error retried then succeeds (fake agent counting calls); fallback model invoked on API error when configured; usage limit breach surfaces as step failure, not silent success
- [x] 3.2 Full suite green
