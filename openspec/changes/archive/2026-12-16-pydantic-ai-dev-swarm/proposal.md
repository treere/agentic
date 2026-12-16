## Why

Building software tasks end-to-end (understand → code → test → review → commit) is repetitive but requires coordination. This project provides a Python, pydantic-ai-based team of specialized agents that can take a task and a target workspace and autonomously deliver validated changes, with full observability of every decision and tool call.

## What Changes

- New Python project scaffolded around pydantic-ai for multi-agent software development.
- An orchestrator that accepts a task + target directory and drives it through plan → implement → test → review → integrate, with bounded retries.
- Specialized agents (planner, coder, tester, reviewer, integrator) with typed inputs/outputs and explicit tool access.
- Workspace tooling: file read/write, shell/test execution, and git operations scoped to the target directory.
- Observability via Pydantic Logfire / OpenTelemetry traces for runs, agent calls, tool calls, and outcomes.
- A minimal external interface (CLI first) to submit work and inspect run status/results.
- Safe-by-default integration: changes land on a task branch with commits; push/PR is gated (no direct push to `main` by default).

## Capabilities

### New Capabilities
- `agent-orchestration`: Coordinate a development task as a stateful run (plan/implement/test/review/integrate) with retry budgets, failure handling, and a clear definition of done.
- `dev-agent-roles`: Specialized pydantic-ai agents (planner, coder, tester, reviewer, integrator) with typed contracts and role-specific responsibilities.
- `workspace-tooling`: Sandboxed tools for filesystem, shell/test, and git operations bound to an operator-selected target directory.
- `run-observability`: Structured tracing and logs for each run, agent step, and tool invocation (Logfire/OTel compatible), including errors and final outcome.
- `task-interface`: A way to submit a task against a target directory and observe its result (CLI entrypoint; extensible to API).

### Modified Capabilities
<!-- none: greenfield project, no existing specs -->

## Impact

- New codebase: Python package, CLI entrypoint, agent definitions, tool adapters, and run/orchestration logic.
- Dependencies: `pydantic-ai` (core), an observability backend (Logfire/OTel), and standard git/test tooling available on the host.
- External systems: operates on a local git repository (target directory) and optionally a remote for push/PR; no auto-push to protected branches.
- Security/safety: agents execute shell/git against a chosen directory; requires explicit workspace scoping, command guardrails, and secret-safe logging.
