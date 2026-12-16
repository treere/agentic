## Context

Greenfield Python project. Goal: given a task (problem/card) and a target git repo directory, a coordinated team of pydantic-ai agents autonomously produces a validated code change and integrates it (commit, and optionally push a branch).

Constraints from the request:
- Python + `pydantic-ai` for agents.
- Multiple agents collaborating ("swarm") with observability.
- Autonomous end-to-end: elaborate solution, test, write/analyze code, commit/push.
- Operator selects the working folder; work can be submitted from outside.

No existing code/specs in this repo (only OpenSpec scaffolding).

## Goals / Non-Goals

**Goals:**
- A reliable end-to-end autonomous run: task → plan → code → test → review → commit (+ optional push).
- Typed, role-specific agents with explicit tool boundaries.
- Observable runs (traces/logs per run, agent, tool) via Logfire/OTel.
- Safe-by-default git behavior and workspace scoping.
- Minimal CLI to submit work and inspect results.

**Non-Goals:**
- Peer-to-peer emergent swarm / agent self-replication (coordination is orchestrator-driven).
- Parallel multi-task editing of the same workspace (v1 serializes per workspace).
- Full CI/CD platform, web UI, or issue-tracker integrations (extensible later).
- Sandboxing beyond workspace scoping + command guardrails (no container/VM isolation in v1).
- Auto-merging to protected/default branch.

## Decisions

### 1. Orchestration: explicit state machine (not peer swarm)
- **Decision:** A deterministic orchestrator runs a state machine: `PLAN -> IMPLEMENT -> TEST -> REVIEW -> INTEGRATE -> DONE` with bounded transitions (e.g. `TEST/REVIEW fail -> IMPLEMENT`, max N iterations).
- **Why:** Predictable, testable, easy to observe and resume; satisfies "coordinated agents" with far less failure surface than free-form peer messaging.
- **Alternatives:** (a) peer swarm with a message bus — flexible but hard to bound/debug; deferred. (b) single mega-agent — simpler but loses role separation/review gate.

### 2. Agent model: pydantic-ai agents with typed deps & outputs
- **Decision:** One pydantic-ai `Agent` per role (planner, coder, tester, reviewer, integrator). Each declares typed `deps` (workspace handle, git client, command runner, config) and a Pydantic output model (plan, patch summary, test report, review verdict, integration result).
- **Why:** Matches pydantic-ai strengths (typed tools, validated outputs, DI via deps); contracts between agents become data, not free text.
- **Alternatives:** ad-hoc prompt chains — no validated handoff.

### 3. Workspace tooling as scoped tools (not raw shell)
- **Decision:** Expose tools bound to a `Workspace` (root = target dir): `read_file`, `write_file`, `list/glob`, `run_command` (cwd forced to workspace, timeout), `git_*` (status/diff/branch/commit/push). All paths resolved and rejected if they escape the workspace root. Commits/push use git CLI via the tool layer.
- **Why:** Single enforcement point for scoping, logging, and policy; agents never get arbitrary host paths.
- **Alternatives:** unrestricted shell — unsafe, unobservable. Full container sandbox — heavier than v1 needs.

### 4. Git/integration policy: branch + gated push, never default branch
- **Decision:** Integrator creates a task branch (`agent/<run-id>-<slug>`), commits with a structured message, runs final verification. Push to remote is opt-in/configurable; default is commit locally on the branch. Direct push to default branch (`main`/`master`) is refused.
- **Why:** Preserves autonomy while preventing irreversible damage to a mainline. PR creation can be added as a follow-up tool.
- **Alternatives:** push straight to main — meets "autonomous" literally but unacceptable risk.

### 5. Observability: Logfire/OTel spans + structured run events
- **Decision:** Instrument with pydantic-ai's Logfire/OTel integration: one trace per run, spans per agent invocation and per tool call (args summarized, secrets redacted, duration, result/error). Emit structured run events (state transitions, verdicts) to a run log.
- **Why:** Gives "observable swarm" out of the box and works with standard OTel backends.
- **Alternatives:** print logging only — not queryable, no per-tool timing.

### 6. Task interface: CLI first, core library underneath
- **Decision:** A `core` run function (`run_task(task, workspace_dir, config) -> RunResult`) invoked by a thin CLI (`swarm run --task ... --dir ...`). CLI is the "give work from outside" entrypoint; the core is callable from a future API/queue.
- **Why:** Smallest useful interface; keeps transport separate from orchestration.
- **Alternatives:** API-first — more surface area before the core works.

### 7. Definition of done & retry budget
- **Decision:** Done = plan exists, implementation applied, configured verification commands pass, reviewer returns an approving verdict, and changes are committed on a task branch. Test/review failures loop back to implement with a max-iterations budget (configurable, default small e.g. 3); exhausting the budget fails the run with a report.
- **Why:** Makes "autonomous" bounded and auditable.
- **Alternatives:** unbounded retries — hangs/cost blowup.

### 8. Concurrency: one active run per workspace
- **Decision:** Take a workspace lock for the duration of a run; reject or queue concurrent runs targeting the same directory.
- **Why:** Prevents git/index conflicts. Cross-workspace parallelism is naturally safe and can come later.

## Risks / Trade-offs

- [Agent edits tests to "pass"] → Reviewer checks diff; test files treated as sensitive (flagged / require explicit allowance). Verification runs the project's own command.
- [Runaway cost/loops] → Max-iterations and per-run timeout/token budget; fail with partial report.
- [Destructive shell commands] → Workspace-scoped cwd, command allow/deny policy, no writes outside root, git-guard refuses default-branch push.
- [Secret leakage in traces] → Redact env/secrets from logged tool args; configurable redaction.
- [Flaky/absent tests in target repo] → Tester runs discovered/configured commands; if none, report "no verification" and reviewer/orchestrator marks run incomplete rather than "green".
- [pydantic-ai/model API variance] → Pin supported versions; keep model configurable behind a small provider config.

## Migration Plan

Greenfield — no migration. Rollout is incremental:
1. Scaffold package + core types + workspace tool layer.
2. Implement orchestrator + roles over a mock/no-op model for tests.
3. Wire real pydantic-ai model + Logfire.
4. Add CLI. No rollback concern (new repo); revert by not adopting.

## Open Questions

- Default model/provider and how credentials are supplied (env vs config file)?
- Should "push" default to on or off when a remote exists? (proposal assumes off/explicit.)
- Should the integrator open a PR (gh/glab) when available, or stop at pushed branch?
- Allow running project-defined verification commands only, or also agent-chosen commands?
- Per-task workspace isolation (git worktree) vs running in-place on a branch?
