## Context

The probe change established per-model degradation with memory. The
live smoke showed the exact rejection: HTTP 400 on `tool_choice`
named-function choice — the structured-output tool — while auto/regular
tool calls remain untested by that failure. `PromptedOutput` is the
framework mode for "tools allowed, final output as prompted text".

## Goals / Non-Goals

**Goals:** unlock read tools on gateways that reject structured output
but accept tool calls, with the same probe-and-remember safety.

**Non-Goals:** stock-provider changes; MCP-on-custom (still text path);
write tools.

## Decisions

### 1. Three-stage ladder with per-stage memory
- **Decision:** Stage sets in `llm.py`: `_STRUCTURED_UNSUPPORTED`
  (skip stage 1, start at 2), `_TOOLS_UNSUPPORTED` (skip 1+2, text only).
  Compat failure at stage 1 -> remember stage 2, retry same call at
  stage 2. Compat failure at stage 2 -> remember stage 3, retry same
  call text-only. Transient failures degrade one call without memory
  (existing rules). Cancel/config errors never degrade.
- **Why:** Each stage is strictly more compatible; memory bounds wasted
  attempts to one per stage per model per process.

### 2. Prompted attempt reuses the stock structured plumbing
- **Decision:** Stage 2 builds the agent with
  `output_type=PromptedOutput(output_type)` plus the same toolsets/deps,
  history and cancellation token; result.output is already validated by
  the framework against the inner type.
- **Why:** One code path for history/usage harvesting; only the output
  mode differs.

## Risks / Trade-offs

- [Gateway accepts tools but loop never terminates] -> UsageLimits
  tool-calls cap + call timeout bound the loop.
- [Prompted JSON parse failures] -> Framework retries per output
  retries defaults; degrade ladder still ends at text path.

## Open Questions

- Stage-2 success rate on the operator gateway to be measured by the
  live smoke in verification.
