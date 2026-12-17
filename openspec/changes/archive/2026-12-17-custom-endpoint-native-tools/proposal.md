## Why

Native read tools (previous change) only engage on stock providers: the
custom-endpoint path (`custom:` models on OpenAI-compatible gateways)
deliberately uses text+JSON parsing because many gateways reject tool
definitions or structured-output modes — so on the operator's actual
gateway the coder/planner never got to read files. Whether a given
gateway supports tools is currently unknowable without trying, and
trying unconditionally risks breaking working text-path runs.

## What Changes

- New per-agent config `native_tools = "auto" | "on" | "off"` (default
  `auto`). With `auto`, a custom-endpoint call that would carry read
  tools first attempts the structured+tools path; on a
  compatibility-looking failure it degrades to today's text path *within
  the same call* and remembers the model as tool-unsupported for the
  process lifetime (one wasted attempt, then zero overhead).
- `on` forces the tools path: failures propagate as step failures (no
  silent degrade). `off` never attempts tools (today's behavior).
- Degrade never triggers on operator cancel (`RunCancelled`) or model
  misconfiguration (`ModelConfigError`) — those propagate as today.
- Transient-looking failures (network errors) degrade for that call
  only but do NOT poison the remembered-unsupported set; only
  compatibility-class failures (unsupported feature, gateway 4xx on the
  request shape) are remembered.
- Scope is the read toolset on custom endpoints. MCP servers on custom
  endpoints keep today's warning + text path.

## Capabilities

### Modified Capabilities
- `agent-config`: `native_tools` field (`auto|on|off`, default `auto`) controlling native tool attempts on custom endpoints.
- `agent-native-tools`: custom-endpoint calls probe tool support once per model, degrade to text+parse on compatibility failure, and remember unsupported models for the process lifetime.

## Impact

- Code: `config.py` (`AgentDef.native_tools`), `agents/base.py`
  (`try_llm` custom-branch probe + unsupported cache, `run_agent_llm`
  passes the mode), `llm.py` (structured+tools attempt helper reusing
  `build_agent` with toolsets/deps, degradation log line).
- Behavior: stock providers unchanged; custom endpoints without read
  tools unchanged; custom endpoints with read grants gain tool attempts
  in `auto` (default) with one-time probe cost at most.
- Tests: fake-agent probe degradation (compat error -> text success +
  remembered), transient error (degrades once, not remembered),
  `RunCancelled`/`ModelConfigError` never degrade, `off` never probes,
  `on` propagates failures.
