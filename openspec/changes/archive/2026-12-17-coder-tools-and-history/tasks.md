## 1. Foundations

- [x] 1.1 Pin `pydantic-ai>=2.81,<3` in pyproject
- [x] 1.2 Cancellation bridge: watcher thread Event->CancellationToken; `RunCancelled` re-raised by `try_llm` (never silent fallback); wired through direct + MCP async paths

## 2. Native read toolset

- [x] 2.1 New `agent_tools.py`: `FunctionToolset` (deps=Workspace) with bounded `read_file`, `list_files`, `grep` (skip `.git`, escape-safe via Workspace.resolve)
- [x] 2.2 Attach in `run_agent_llm` when model configured + `read` in resolved tools (planner/coder); `build_agent` gains deps/toolsets plumbing; tool-less paths (custom text-parse) unchanged

## 3. Message-history continuity

- [x] 3.1 `_RunContext.histories` keyed by agent name; `AgentContext.message_history` seeded/harvested (`all_messages()`) across direct, custom-text, and MCP paths
- [x] 3.2 Coder brief remains (other agents' context); usage accounting unchanged

## 4. Verification

- [x] 4.1 Toolset tests: bounds enforced, escape rejected, `.git` skipped by grep
- [x] 4.2 TestModel integration: coder-class call with read tools returns structured output; second call's history contains the first call's messages
- [x] 4.3 Cancellation bridge test (event set -> token cancelled); cancelled call produces no fallback writes (orchestrator-level)
- [x] 4.4 Full suite green; smoke: gated/ungated pipelines on a scratch repo with a fake local model or heuristic path unchanged
