## Why

Today memory is only a digest of recent run outcomes injected into
planner/coder prompts. Durable *knowledge* — decisions, conventions,
gotchas discovered in this repo — evaporates between runs unless a
human writes it down. Agents themselves are best placed to record such
findings during a run, and later runs in the same repo should recall
them (bounded, relevant, on demand).

## What Changes

- Persistent per-workspace memory store (SQLite table in the run store):
  entries with content, optional tags, source run id, timestamp.
- `remember` native tool for planner/coder (deps carry store + run id):
  agents record durable findings during a run (content capped). Only
  attached when a memory store is available (service/MCP runs; CLI
  foreground without store skips it).
- Bounded recall injection: at submit, relevant entries (keyword match
  against the task, newest first) join the existing memory digest fed
  to planner prompt and coder brief, under the same character budget.
- MCP `memory_list` tool (and store API) to inspect/clear a project's
  memory; entries are workspace-scoped and never cross projects.

## Capabilities

### Modified Capabilities
- `agent-native-tools`: coder/planner gain a `remember` write-back tool when a memory store is bound.
- `control-mcp-server`: `memory_list` tool for inspecting project memory.
- `run-memory` (existing capability name may differ): digest now includes recalled memory entries under the shared budget.

## Impact

- Code: `store.py` (memory_entries table + CRUD/search), `memory.py`
  (recall ranking + injection composition), `agent_tools.py`
  (remember tool factory), `agents/base.py` (attach when store bound),
  `orchestrator.py`/`api.py`/`executor.py` (store plumbing into run
  context), `mcp_server.py` (tool).
- Behavior: no store bound -> no remember tool, digest unchanged;
  runaway memory growth bounded by injection budget and listing limits.
