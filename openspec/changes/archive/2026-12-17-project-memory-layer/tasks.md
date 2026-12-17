## 1. Store

- [x] 1.1 `memory_entries` table + add/list/search methods (workspace-scoped, bounded)
- [x] 1.2 Keyword-ranked recall within budget in memory.py; compose into existing digest (task-aware)

## 2. Tool & plumbing

- [x] 2.1 `remember` tool in agent_tools (optional writer); attach in run_agent_llm when store bound (planner/coder)
- [x] 2.2 Store plumbing: Executor -> run_task -> orchestrator context (CLI foreground unbound = no tool)

## 3. MCP surface

- [x] 3.1 `memory_list` tool + ControlPlane method

## 4. Verification

- [x] 4.1 Store tests: add/list/search ranking, workspace isolation, caps
- [x] 4.2 Injection test: relevant entry appears in digest for matching task, irrelevant excluded by budget/ranking
- [x] 4.3 Full suite green; smoke: two sequential runs on a scratch repo, second run's prompt context contains the first run's remembered entry
