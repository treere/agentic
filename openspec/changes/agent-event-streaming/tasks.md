## 1. Streaming handler

- [x] 1.1 `observability.has_event_sinks()`; handler factory emits redacted `tool_call`/`tool_result` events via `event()`
- [x] 1.2 `build_agent(event_handler=...)` attaches `ProcessEventStream` when provided; plumbed through try_llm (stock/prompted) and MCP async path; text fallback unstreamed

## 2. UI

- [x] 2.1 Add tool_call/tool_result to dashboard event kind filter

## 3. Verification

- [x] 3.1 Test: FunctionModel tool call under a registered sink produces tool_call + tool_result events; without sink no handler attached (capability absent)
- [x] 3.2 Full suite green
