## Why

Two structural limits cap run quality today. (1) The coder never sees the
codebase: its prompt carries task + plan + feedback, so patch edits must
guess verbatim snippets of unseen files — the recurring anchor-mismatch
failures. (2) Every step call is stateless: each retry rebuilds a
hand-made brief because the model cannot see its own previous attempt.
Meanwhile operator cancel cannot interrupt an in-flight model call (only
the 300s timeout bounds it), and `pydantic-ai>=0.4` is unpinned above
while the installed 2.81 API moves fast.

## What Changes

- **Native read tools for planner/coder**: when an agent's configured
  tools include `read` and a model is configured, the agent gets a
  `FunctionToolset` (deps = the run `Workspace`) with bounded, escape-safe
  tools: `read_file`, `list_files`, `grep`. Writes stay exactly as today
  (structured `files`/`edits` output applied atomically by the harness) —
  tools are read-only, so diff minimality and atomicity guarantees hold.
- **Message-history continuity**: per run and agent, the conversation
  continues across attempts/steps via pydantic-ai `message_history`
  (plumbed through both the direct and MCP-attached call paths). The
  hand-built coder brief remains as a supplement (test/verdict context
  comes from other agents), but the model now sees its own prior outputs
  and tool results verbatim.
- **Mid-call cancellation**: the run's cancel event is bridged to a
  pydantic-ai `CancellationToken` passed to the model call, so operator
  cancel interrupts an in-flight LLM request promptly; the resulting
  `RunCancelled` propagates as cancellation (never as silent heuristic
  fallback).
- **Dependency pin**: `pydantic-ai>=2.81,<3` in pyproject (the API surface
  this change builds on), preventing silent major-version drift.

## Capabilities

### New Capabilities
- `agent-native-tools`: read-only native toolsets for planner/coder, cross-attempt message-history continuity, mid-call cancellation bridging.

### Modified Capabilities
- `agent-config`: the existing `read` tool grant now also enables the native read toolset when a model is configured; removing `read` disables it.
- `run-cancellation`: cancel now interrupts in-flight model calls, not only between steps; a cancelled model call resolves the run as CANCELLED without heuristic fallback side effects.

## Impact

- Code: new `dev_swarm/agent_tools.py` (toolset + grep); `llm.py`
  (`build_agent` deps/toolsets plumbing, custom-text path history +
  cancellation token), `agents/base.py` (history/token plumbing through
  `try_llm` / `run_agent_llm` / MCP path), `mcp.py` (history + token on
  the async path), `orchestrator.py`/`agents/base.py` context (per-agent
  history stored in run context), `executor.py` (cancel bridge lives in
  the call layer), `pyproject.toml` (pin).
- Behavior: no-model heuristic runs unchanged; agents without `read` in
  tools unchanged; coder writes still go through structured output.
- Cost note: message history resends prior context each call (token usage
  grows within a run); the existing token-budget accounting observes it.
- Tests: toolset bounds/escapes, history continuity via `TestModel`,
  cancellation bridge, regression suites for heuristic paths unchanged.
