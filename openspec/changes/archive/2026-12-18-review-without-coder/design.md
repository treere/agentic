## Context

`_run_agent_step` for the reviewer requires plan, change and report.
`change` is only ever set by the coder role. Review-only usage
(checkout target branch -> run tests -> review) has no coder by design.

## Decisions

### 1. Synthesize the change in the orchestrator from git state
- **Decision:** When the reviewer step is reached with plan+report but
  no change, build `CodeChange(summary="review-only (workspace diff)",
  changed_files=<union of git status paths and branch-diff files>)`
  and store it in the run context before calling the reviewer role.
- **Why:** The reviewer role signature (ctx, plan, change, report) and
  all its anti-cheat checks stay unchanged; custom Roles implementations
  keep working.

### 2. Prompt diff falls back to branch diff when working tree is clean
- **Decision:** In `reviewer.review`, if `git diff HEAD` is empty, use
  `tools_git.branch_diff(current_branch)` patch (merge-base with
  main/master, capped) as the prompt diff.
- **Why:** Committed-branch reviews have no working-tree diff; without
  the fallback the reviewer LLM approves blind a second time.

## Risks / Trade-offs

- [Synthesized file list larger than coder's changed_files] -> Union of
  status + branch diff is exactly the review surface; anti-cheat checks
  operate on paths as before.
