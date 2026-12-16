## Why

Worktrees are opt-in per submit, but not every project supports them (dirty
trees, submodules, tooling that assumes in-place checkouts), and every run
currently inherits whatever branch happens to be checked out — including
stacked agent branches. Projects should declare their execution preferences
once, and submitters should be able to name the branch a run starts from,
with a clean isolated worktree created automatically from it.

## What Changes

- Project-level `[project]` config in the pipeline TOML: `worktree_supported`
  (default true), `worktree_default` (default false), `base_branch`
  (default "" = current HEAD). Contradictory config fails at load.
- Effective worktree resolution: explicit submit request OR project default;
  requesting a worktree on a project that forbids it is rejected (422).
- Optional `base_branch` on submit/CLI/UI: worktree runs start from that
  branch tip automatically; in-place runs check it out first, refusing on a
  dirty tree. Explicit submit value wins over the project default.
- Worktree lifecycle moved into the orchestrator (all entrypoints: service,
  CLI, library), with serialized creation and a per-worktree lock so parallel
  runs on one repo no longer collide.
- Projects summaries expose the flags; the submit modal pre-fills/disables
  the worktree checkbox and base branch from the selected project.

## Capabilities

### New Capabilities
<!-- none: extension of git-closure/project-config -->

### Modified Capabilities
- `project-config`: `[project]` section (worktree support/default, base branch) with validation and precedence rules.
- `git-closure`: Effective worktree resolution honors project configuration; runs can start from a named base branch, automatically in a fresh worktree or via clean-checkout in place.
- `service-api`: Submit accepts optional `base_branch`; project summaries expose worktree flags and base branch.

## Impact

- Schema: additive optional `[project]` table and submit field; existing configs unchanged (defaults preserve current behavior).
- Execution: worktree creation/removal owned by the orchestrator; executor lock keyed per worktree when effective.
- No storage migration: submit options persist in the existing request JSON.
