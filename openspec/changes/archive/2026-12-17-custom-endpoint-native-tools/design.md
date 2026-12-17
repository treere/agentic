## Context

`try_llm` splits by model kind: stock strings go through `build_agent`
with toolsets and structured output; `custom:` models go through
`run_custom_text` (plain-text prompt + regex/TypeAdapter JSON parse)
because OpenAI-compatible gateways in the wild variously reject
`tool_choice`, tool definitions, or structured-output modes. The
native-tools change attached read tools only on the stock path, so on
the operator's gateway (OpenCode Go) planner/coder gained history and
cancellation but NOT file reading.

## Goals / Non-Goals

**Goals:**
- Discover per-gateway tool support empirically, once, without breaking
  text-path runs that work today.
- Operator control: force on (fail loud) or off (never probe) per agent.
- No change for stock providers or agents without read tools.

**Non-Goals:**
- MCP toolsets on custom endpoints (keep today's warn + text path).
- Persisting probe results across restarts (per-process set is enough;
  a restart re-probes once).
- Detecting "tools accepted but silently ignored" (not reliably
  detectable; measured via smoke runs instead).

## Decisions

### 1. Probe inside `try_llm`'s custom branch, degrade in-call
- **Decision:** When model is custom, toolsets are present, mode is
  `auto`/`on`, and the model is not in the unsupported set: attempt
  `build_agent(output_type, …, toolsets, deps_type)` + structured
  `run_sync` (with history/cancel plumbing). On failure (see 2),
  `auto` falls through to `run_custom_text` for the same prompt.
- **Why:** The probe is the only way to learn gateway behavior; in-call
  degradation means the step still gets its structured output from the
  text path, so runs never break because a gateway lied about support.
- **Alternatives:** Probe at startup/config validation — a dummy call
  still costs a request and its result may not reflect a real tool call
  shape; probing the real call is both cheaper and more truthful.

### 2. Two failure classes: remembered vs one-shot degrade
- **Decision:** Compatibility-class failures — `ModelFeatureUnsupportedError`,
  `ModelHTTPError` with 4xx status — degrade AND are remembered
  (module-level `set[str]` of model strings in `llm.py`). Any other
  exception degrades for this call only, without remembering (it may be
  a transient network error). `RunCancelled` and `ModelConfigError`
  never degrade in any mode.
- **Why:** Permanently disabling tools because of one network blip would
  be worse than today's status quo; permanently retrying a gateway that
  rejects tool definitions wastes a call per step forever.
- **Alternatives:** Remember on any failure — simpler, but the transient
  case is common enough (rate limits, blips) to matter.

### 3. `native_tools` modes: auto (probe+remember) / on (force) / off (never)
- **Decision:** `AgentDef.native_tools: Literal["auto","on","off"] = "auto"`.
  `on`: tool attempt failures propagate (step fails loudly, no degrade).
  `off`: custom branch goes straight to text path as today.
- **Why:** `auto` is the safe default for unknown gateways; `on` is for
  operators who know their gateway supports tools and want failures
  visible; `off` is the escape hatch if probing misbehaves.
- **Alternatives:** Boolean `native_tools` — can't express "try but
  degrade gracefully", which is the whole point of `auto`.

### 4. Log the degrade, don't warn-spam
- **Decision:** One `log.warning` per degraded model (when remembered),
  including model string and failure class. No per-call warnings.
- **Why:** The degrade is a permanent-for-process capability change the
  operator should discover in logs once, not per step.

## Risks / Trade-offs

- [Gateway accepts tools but returns garbage tool calls] -> Structured
  output validation still gates the result; tool errors surface to the
  model as tool errors it can recover from or fail the step visibly.
- [One wasted paid call per unsupported model per process] -> Bounded
  by number of distinct custom models configured (typically one).
- [Probe result depends on first prompt shape] -> Tool definitions are
  identical across calls for a given agent; acceptable heuristic.

## Migration Plan

Additive: default `auto` only affects custom+read-grant agents, with
in-call degrade. Rollback: set `native_tools = "off"` per agent.

## Open Questions

- Should the remembered set key include the base URL (same model name on
  two gateways)? Lean: key by model string only in v1; operators with
  multi-gateway setups can use `on`/`off` per agent.
