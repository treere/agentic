## Why

Runs end at a local commit on a task branch: merging, reviewing on the host,
and cleaning up are manual chores that break the "autonomous to production"
promise. And parallelism stops at one run per workspace (the lock), even
though git worktrees make concurrent runs on the same repo safe. Closing the
git loop — PR out, branches pruned, worktrees for parallelism — is what turns
finished runs into merged work.

## What Changes

- Optional PR creation at integrate: with push enabled and `open_pr` set, the
  integrator pushes the task branch and runs `gh pr create` (or `glab`), recording the PR URL on the run; failures warn, never un-commit.
- Branch cleanup CLI: `dev-swarm cleanup-branches --dir REPO [--merged-only]`
  lists/deletes stale `agent/*` local branches (merged into the default
  branch by default; `--yes` to execute, preview otherwise).
- Worktree-parallel runs: submit accepts `worktree=true`; the executor checks
  out a per-run `git worktree`, runs there (same lock semantics per worktree),
  commits to the same task branch, and removes the worktree afterwards —
  enabling concurrent runs on one repo without lock contention.
- Integration result gains `pr_url`; run detail shows it; history/export include it.

## Capabilities

### New Capabilities
- `git-closure`: PR publication at integrate, stale-branch cleanup, per-run git worktree isolation for parallel runs.

### Modified Capabilities
- `agent-orchestration`: Worktree runs execute in an isolated checkout and clean it up afterwards; in-place runs unchanged.
- `workspace-tooling`: Git tools gain worktree create/remove and PR creation (guarded, CLI-based).
- `service-api`: Submit accepts `open_pr` and `worktree` options; run records expose `pr_url`.

## Impact

- Integrator grows an optional post-commit phase reusing existing push policy (never default branch; PR only from task branches).
- Executor/orchestrator gain a worktree lifecycle (create before run, remove in finally; failure to remove warns, never fails a committed run).
- No new dependencies: `gh`/`glab` invoked via the existing command runner when present; absence degrades to branch-only with a warning.
