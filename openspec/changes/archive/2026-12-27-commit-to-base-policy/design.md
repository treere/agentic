## Context

The integrator currently always lands work on `agent/<run-id>-<slug>`:
create/switch branch, commit, optional push/PR, optional risk-gated
auto-merge back into the base. Direct-commit mode is an alternative
landing strategy for projects that intentionally work on one branch.

## Goals / Non-Goals

**Goals:** opt-in direct commits with the same safety rails that make
sense without a task branch (clean-tree commit, detached-HEAD refusal,
idempotent retries, default-branch push refusal).

**Non-Goals:** changing worktree semantics for other modes; auto-merge
in this mode (moot — already on the branch); guarding against a user's
own uncommitted changes being swept into `commit_all` (pre-existing
integrator behavior, amplified here — documented, not solved).

## Decisions

### 1. Policy lives in `[project]`, enforced at worktree resolution
- **Decision:** `commit_to_base: bool = False` on ProjectConfig.
  `effective_worktree` raises ValueError when effective worktree use
  (requested or project-default) coincides with the policy.
- **Why:** Mirrors `worktree_supported=false` handling; fails at
  submit/resolution time (422 / FAILED result) before any execution.

### 2. Direct-commit path in the integrator, before branch creation
- **Decision:** If `ctx.commit_to_base`: require a named current
  branch, capture head_before, reuse-or-commit (below), optionally push
  (non-default only; default warned+skipped), warn-skip PR, return
  with `branch=<current>`, `base_commit=head_before`.
- **Why:** Keeps one integrator entry point and result contract; diff
  rendering already works via base_commit.

### 3. Idempotent retry via run-tagged HEAD message
- **Decision:** On a clean tree, if HEAD's commit subject starts with
  `agent(<run_id>):`, reuse it as this run's commit.
- **Why:** Retried integrate steps (retry_from loops) must not fail
  with "nothing to commit" after a successful direct commit — the same
  problem the branch-reuse path already solves for task branches.

### 4. Default-branch direct commits warn unless explicitly configured
- **Decision:** If the starting branch is main/master and no explicit
  `base_branch` was configured for the run, emit a runtime warning
  (`_warn`) that the run commits directly to a default branch.
- **Why:** Personal repos may legitimately target main; the warning
  makes the choice visible in the run record without forbidding it.

## Risks / Trade-offs

- [`commit_all` sweeps pre-existing user changes into the run commit]
  -> Amplified on the current branch; documented in README. Mitigated
  only by operator discipline (clean tree before submit), same as the
  pre-existing base-branch checkout guard philosophy.
- [No isolation between queued runs on the same workspace] -> The
  run queue already serializes same-workspace execution FIFO.

## Open Questions

- Should direct commits be refused when the tree was dirty at run
  start? That needs a run-start snapshot flag — deferred; warning is
  the v1 mitigation.
