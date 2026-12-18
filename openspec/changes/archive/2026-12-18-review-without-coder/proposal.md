## Why

The reviewer step currently requires a preceding coder step
(`run_ctx.change`), so a review-only pipeline (checkout a branch, run
tests, review) cannot be expressed: the review step fails with
"nothing to review yet" even when the workspace clearly carries the
committed or uncommitted changes under review.

## What Changes

- When no coder step ran, the reviewer synthesizes the change under
  review from the workspace itself: union of `git status` paths and
  the current branch's diff vs its merge-base with main/master.
- If the working tree is clean (changes are committed on the branch),
  the review prompt falls back to that branch diff instead of an empty
  `git diff HEAD`.
- Plan and test report are still required (a review without them is
  meaningless and still fails as today).

## Capabilities

### Modified Capabilities
- `dev-agent-roles`: reviewer may run without a preceding coder step, deriving the change from the workspace diff.

## Impact

- Code: `agents/reviewer.py` (`synthesize_change` + branch-diff fallback
  in the prompt), `orchestrator.py` (reviewer branch accepts a missing
  change when plan/report exist).
- Behavior: pipelines with a coder step unchanged; review-only
  pipelines (checkout -> test -> review) now work and can gate CI via
  the CLI exit code (0 only when approved and done_when met).
