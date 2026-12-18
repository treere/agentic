## 1. Synthesis & prompt fallback

- [x] 1.1 `reviewer.synthesize_change(ws)`: union of git-status paths and current-branch diff files (merge-base main/master), tolerant of detached/no-branch states
- [x] 1.2 Orchestrator reviewer branch: synthesize when change is None (plan+report still required)
- [x] 1.3 Reviewer prompt: fall back to branch diff when `git diff HEAD` is empty

## 2. Verification

- [x] 2.1 Tests: review-only pipeline (checkout committed branch -> test -> review) approves/rejects via synthesized change; missing plan still fails; synthesized file list matches branch diff
- [x] 2.2 Full suite green
