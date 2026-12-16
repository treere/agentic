## 1. Project scaffold

- [x] 1.1 Initialize Python project (pyproject) with `pydantic-ai`, Logfire/OTel, and CLI/test dependencies; create package layout (`core/`, `agents/`, `tools/`, `cli/`)
- [x] 1.2 Define core typed models: `TaskInput`, `RunConfig`, `RunState/Phase`, `RunResult`, and per-phase outputs (plan, test report, review verdict, integration result)

## 2. Workspace & git tooling

- [x] 2.1 Implement `Workspace` path resolver that binds all file ops to the target root and rejects escapes (`..`, symlinks outside root)
- [x] 2.2 Implement filesystem tools (`read_file`, `write_file`, `list/glob`) over `Workspace`
- [x] 2.3 Implement scoped command runner (cwd=workspace, timeout, bounded stdout/stderr capture)
- [x] 2.4 Implement git tools (status/diff/branch/commit/push) with policy guards (no push to default branch, task-branch naming)

## 3. Agent roles (pydantic-ai)

- [x] 3.1 Implement planner agent (task + workspace context -> typed plan)
- [x] 3.2 Implement coder agent (plan + feedback -> applies changes via workspace tools) with retry feedback input
- [x] 3.3 Implement tester agent (runs configured verification commands -> typed test report)
- [x] 3.4 Implement reviewer agent (reads diff/report -> typed approve/reject verdict); read-only (no write/git mutation tools)
- [x] 3.5 Implement integrator agent (verified+approved -> branch/commit, optional gated push) as the only git-mutation role

## 4. Orchestration

- [x] 4.1 Implement state-machine orchestrator (`PLAN->IMPLEMENT->TEST->REVIEW->INTEGRATE->DONE`) with bounded retry loop and failure handling
- [x] 4.2 Enforce definition-of-done and per-workspace run lock/serialization
- [x] 4.3 Expose core entry `run_task(task, workspace_dir, config) -> RunResult`

## 5. Observability

- [x] 5.1 Instrument runs/agent calls/tool calls with Logfire/OTel spans and structured state-transition events
- [x] 5.2 Add secret-safe redaction for tool args/env in traces and logs

## 6. CLI & verification

- [x] 6.1 Implement CLI (`run --task --dir`, status/result display) over the core entry
- [x] 6.2 Add automated tests: workspace path-escape guard, command timeout, orchestrator retry/DoD behavior, and git policy (refuse default-branch push) using a temp git repo
- [x] 6.3 Add a README with setup, config (model/credentials), and usage examples
