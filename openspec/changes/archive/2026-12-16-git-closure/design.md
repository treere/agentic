## Context

Integration today stops at commit (+optional branch push). The workspace lock
serializes runs per repo, which is correct for in-place checkouts. Git
worktrees were explicitly deferred ("in-place on a branch" open question from
the first design). `gh`/`glab` CLIs are the standard PR surfaces on dev
machines and are already ubiquitous where this service runs.

## Goals / Non-Goals

**Goals:**
- Finished run → open PR with URL recorded, zero extra operator steps when enabled.
- Stale `agent/*` branches disposable in one preview-first command.
- Two runs on the same repo at once, safely, via worktrees.

**Non-Goals:**
- Auto-merge (PRs wait for human/CI — the swarm proposes, humans dispose).
- Remote branch deletion on PR merge (host-side setting; local cleanup only).
- Worktree pooling/reuse (create-remove per run; pooling is premature).

## Decisions

### 1. PR creation is an integrator post-phase, CLI-based, warn-never-fail
- **Decision:** After a successful commit (and push if enabled), if `open_pr` and a `gh` (else `glab`) executable exists and `origin` is configured: push (if not already), then `gh pr create --title <commit subject> --head <branch> --fill` (glab: `mr create`). Capture URL into `IntegrationResult.pr_url`. Any failure (no CLI, no remote, auth) records a warning; `committed` stays true.
- **Why:** Reuses the existing command runner and push policy; PRs are publication, not correctness — a committed branch is already a valid outcome.
- **Alternatives:** GitHub REST API client — needs token plumbing and a dep; forge-specific code in agents — wrong layer.

### 2. Worktree-per-run behind an explicit submit flag
- **Decision:** `worktree=true` on submit: executor resolves the repo, creates `<tmp>/devswarm-<run_id>` via `git worktree add -b <task-branch> <path> HEAD`, runs the whole pipeline with that root, then `git worktree remove` in finally (branch and commits persist). The per-workspace lock key becomes the worktree path, so parallel worktree runs don't contend; in-place runs keep the repo lock. Mixing modes targeting the same repo concurrently is the operator's responsibility (documented).
- **Why:** Git-native isolation, no copy of the tree; existing tooling (fs/git/test) works unchanged inside the worktree.
- **Alternatives:** Full clone per run — heavy and loses shared history ergonomics; branch-switching in place — races by definition.

### 3. Cleanup is a preview-first CLI, merged-only by default
- **Decision:** `cleanup-branches` lists `agent/*` local branches merged into the default branch (`git branch --merged`), prints them, deletes only with `--yes`. `--all-agent` widens to unmerged too (still preview-first).
- **Why:** Mirrors prune's safety pattern; merged-only is the safe 95% case.
- **Alternatives:** Auto-delete on PR merge detection — needs polling/GitHub state; v1 stays manual-but-one-command.

### 4. `pr_url` flows like other integration fields
- **Decision:** Add optional `pr_url` to `IntegrationResult`; persisted in run JSON/store payloads, shown in UI detail header and exports. Old records read as empty.
- **Why:** Zero migration (JSON payload), consistent with branch/commit display.

## Risks / Trade-offs

- [gh not installed/authenticated] → Warning + branch-only outcome; run still DONE.
- [Worktree remove fails (dirty tree from failed run)] → Warn with path; next run's create uses a fresh unique path; stale worktrees prune-able via `git worktree prune` (documented).
- [Two modes racing on one repo] → Documented operator responsibility; default in-place lock unchanged.

## Migration Plan

Additive flags/fields/commands; defaults preserve today's behavior exactly (no PR, no worktree, no cleanup runs uninvited).

## Open Questions

- Should PR body include the run export (markdown post-mortem from run-history)? Proposed yes when both exist — cheap reuse, high review value.
