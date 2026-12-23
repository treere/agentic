## Context

`ProcessEventStream(handler)` (core capability) forwards agent stream
events to a handler and enables streaming requests internally.
`FunctionToolCallEvent.part` carries tool_name/args/tool_call_id;
`FunctionToolResultEvent` carries content. Our event sink is global
(`observability._event_sinks`); CLI foreground runs have none.

## Decisions

### 1. Attach only when a sink exists
- **Decision:** `observability.has_event_sinks()` gates handler
  creation in `run_agent_llm`; the handler is passed through
  `try_llm`/`run_with_mcp_servers` into `build_agent`.
- **Why:** No streaming overhead or log spam where nobody consumes
  events; service/MCP get live tool visibility for free.

### 2. Emit summaries, redacted, at tool-call granularity
- **Decision:** `tool_call`: {tool, call_id, args: redacted str[:300]};
  `tool_result`: {tool, call_id, result: redacted str[:300]} via the
  normal `event()` sink (which redacts string fields and persists).
- **Why:** Token-level deltas would flood the store; tool granularity
  answers "what is it doing right now" for 30-150s calls.

### 3. Streaming rides the existing degradation ladder
- **Decision:** Handler attaches in build_agent for structured and
  prompted attempts; the text fallback builds without it.
- **Why:** If a gateway mishandles streaming, the compat-degrade path
  already falls back safely.

## Risks / Trade-offs

- [Streaming changes provider request shape] -> Degrade ladder covers
  custom; stock providers support streaming natively.
- [Sink write from async handler] -> Synchronous sqlite append inside
  the handler; local tool scale makes this acceptable.
