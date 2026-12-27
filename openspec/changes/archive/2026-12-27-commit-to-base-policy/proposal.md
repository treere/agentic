## Why

Some projects are single-branch/personal: creating an `agent/*` task
branch for every run is friction, not safety. A project-level opt-in
lets such repos commit run results directly on the current branch,
while the default (branch-per-run) remains untouched for everyone else.

## What Changes

- New `[project] commit_to_base = true` (default false):
  - Worktree runs are rejected at submit/resolution (worktrees exist
    to isolate a branch; direct-commit mode has no branch to isolate).
  - The integrator never creates or switches branches: it commits the
    run's changes on the current named branch. Detached HEAD fails
    integration with a clear error.
  - Retry-safe: if a retried integrate step finds a clean tree whose
    HEAD commit is this run's `agent(<run-id>): …` commit, it reuses
    that commit instead of failing "nothing to commit".
  - Push: with `allow_push`, the current branch is pushed when it is
    not a default branch; pushing main/master stays refused (warned,
    not failed — the local commit already landed). PR creation is
    skipped with a warning (a branch does not PR against itself).
  - Committing directly to a default branch that was NOT explicitly
    configured as `base_branch` emits a runtime warning on the run.
- `base_commit` records the pre-commit HEAD, so diffs render correctly.

## Capabilities

### New Capabilities
- `commit-to-base`: direct-commit project policy — eligibility guards, idempotent retry reuse, push/PR semantics.

### Modified Capabilities
- `pipeline-config`: `[project] commit_to_base` field; worktree resolution rejects worktree=true under the policy.

## Impact

- Code: `config.py` (field + worktree guard), `agents/base.py`
  (AgentContext field), `orchestrator.py` (plumbing from project config),
  `agents/integrator.py` (direct-commit path), `cli.py` (config show
  includes the flag), README project-config section.
- Behavior: default off -> integrator behavior identical to today.
  Auto-merge is bypassed in this mode (already on the target branch).
