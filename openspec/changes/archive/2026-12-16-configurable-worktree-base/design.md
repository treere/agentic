## Context

`git-closure` shipped worktree runs as a per-submit flag handled by the
executor, locking per workspace in the orchestrator. Two gaps surfaced in
field use on tetris2: (1) projects differ — some cannot use worktrees at all,
so support/default must be project-declared, not submit-discovered;
(2) runs inherit the currently checked-out branch (often a stacked agent
branch), so a named starting branch with automatic clean isolation is needed.

## Goals / Non-Goals

**Goals:**
- A project declares once whether worktrees are supported/default and which branch runs start from.
- Explicit submit values win; forbidden configurations fail fast and loud.
- Worktree handling works identically from service, CLI, and library.
- Parallel same-repo worktree runs cannot deadlock or busy-lock each other.

**Non-Goals:**
- Remote branch creation/fetching (local branches only; `base_branch` must exist locally).
- Automatic branch cleanup on failure (existing cleanup-branches tool covers stale branches).
- Per-step branch switching (one base per run).

## Decisions

### 1. `[project]` section with support/default/base triple
- **Decision:** `worktree_supported` (true), `worktree_default` (false), `base_branch` ("" = HEAD). `worktree_default=true` + `supported=false` is a load-time config error. Invalid branch names fail validation.
- **Why:** One obvious place next to agents/steps; booleans compose without a mode enum; defaults preserve today's behavior byte-for-byte.
- **Alternatives:** Separate `worktree.toml` — splits project truth across files; enum mode (`never/auto/always`) — collapses two independent axes (support vs default) into confusing states.

### 2. Precedence: explicit submit > project default > built-in default
- **Decision:** Worktree effective = explicit request OR `worktree_default`; if effective and not supported → rejected (executor ValueError → HTTP 422; orchestrator FAILED for direct callers). Base branch effective = explicit `base_branch` OR `project.base_branch` OR HEAD.
- **Why:** The submitter's intent wins within project guardrails; the project guardrail is a safety constraint, not a preference.
- **Alternatives:** Silent fallback to in-place when forbidden — hides misconfiguration and surprises operators who assumed isolation.

### 3. Orchestrator owns the worktree lifecycle
- **Decision:** `run_pipeline` computes effective worktree/base, serializes creation (`_WT_CREATE_LOCK`), creates the worktree from the base branch tip on the task branch, locks on the worktree path, and removes it in `finally` (warning event on failure). The executor only keys its active-run lock per worktree when effective.
- **Why:** One implementation for service/CLI/library; creation serialization prevents git admin-lock races between parallel runs (observed failure: second run `workspace busy` from the repo-wide orchestrator lock).
- **Alternatives:** Executor-owned creation (previous design) — CLI/library runs silently ignored `--worktree`.

### 4. In-place base switching requires a clean tree
- **Decision:** Without worktree isolation, a named base branch is checked out after lock acquisition only when `git status` is clean; otherwise the run fails with a clear dirty-tree error before any step executes. The checkout is left in place afterwards (integrator branches from it).
- **Why:** Switching branches with uncommitted work risks destroying or stranding user changes — the guardrail is the feature.
- **Alternatives:** Stash/restore automatically — magic with data-loss edges; worktree-forced whenever base differs — overrides the operator's explicit in-place choice.

### 5. Projects expose flags; UI pre-fills and disables honestly
- **Decision:** `/projects` summaries carry `worktree_supported`, `worktree_default`, `base_branch` (parsed from the project pipeline, defaults on any error). The modal, opened from a project, pre-ticks worktree from the project default, disables the checkbox when unsupported, and pre-fills the base branch.
- **Why:** The UI should never offer a submit the backend will reject for project reasons it already knows.
- **Alternatives:** Let the 422 explain — worse UX, same information available earlier.

## Risks / Trade-offs

- [Base branch deleted mid-flight] → Existence validated at submit and again in the orchestrator; failures are explicit FAILED/422, never silent HEAD fallback.
- [Worktree creation races] → Serialized creation lock; per-worktree run locks; removal failure warns with the leftover path (recoverable via `git worktree prune`).
- [In-place checkout surprises the operator] → Only on explicit base_branch (submit or project default they configured); dirty-tree refusal prevents data loss.

## Migration Plan

Additive schema/fields with behavior-preserving defaults. Rollback: remove `[project]` section (defaults restore prior semantics) and stop passing flags.

## Open Questions

- Should `base_branch` accept remote-tracking refs (e.g. `origin/main`) by creating the task branch from it? Deferred: local branches only in v1.
