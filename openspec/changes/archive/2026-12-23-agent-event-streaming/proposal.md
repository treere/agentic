## Why

Long model calls (30-150s observed in stress tests) are invisible:
the dashboard shows nothing between step start and step end. The
framework can stream typed run events (tool calls/results) during a
call, but we never opted in.

## What Changes

- Attach a `ProcessEventStream` capability to model calls when an
  observability sink is registered (service/MCP runs): function tool
  calls and results are emitted as `tool_call`/`tool_result` run
  events (tool name, call id, redacted preview) into the same event
  store/SSE stream as step events.
- No sink (plain CLI/library) -> no capability attached, behavior and
  cost identical to today.
- Custom-endpoint degradation ladder unchanged: streaming is part of
  the structured/prompted attempts; the text fallback stays
  non-streaming.

## Capabilities

### Modified Capabilities
- `agent-native-tools`: tool activity during model calls is streamed as run events when a sink is bound.
- `run-observability`: `tool_call`/`tool_result` event kinds are part of the stored stream.

## Impact

- Code: `llm.py` (build_agent event_handler -> ProcessEventStream),
  `agents/base.py` (handler factory, sink gating), `mcp.py` (handler
  passthrough), `ui/app.js` (event kinds filter).
