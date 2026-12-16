## 1. Project configuration

- [x] 1.1 Add `[project]` section (`worktree_supported`, `worktree_default`, `base_branch`) with validation (contradictory defaults and invalid names fail at load)
- [x] 1.2 Add effective-resolution helpers (explicit submit > project default > built-in default) for both worktree use and base branch

## 2. Execution

- [x] 2.1 Move worktree lifecycle into the orchestrator: serialized creation from the effective base branch, per-worktree lock, removal in finally with warning event
- [x] 2.2 In-place runs switch to the effective base branch only on a clean tree (dirty refusal before any step)
- [x] 2.3 Executor keys its active-run lock per effective worktree so parallel same-repo runs do not collide

## 3. Plumbing & UI

- [x] 3.1 Accept `base_branch` (+ existing `open_pr`/`worktree`) in submit body and CLI flags; persist with the stored request for retry fidelity
- [x] 3.2 Expose worktree flags and base branch in `/projects` summaries; modal pre-fills/disables worktree and base branch from the selected project

## 4. Verification

- [x] 4.1 Add automated tests: config defaults/validation, effective resolution matrix, unsupported-worktree rejection, default-on worktree execution + cleanup, in-place clean switch vs dirty refusal, worktree-from-base tip, summary flags, parallel worktree regression
- [x] 4.2 Update README (project worktree/base configuration, precedence, dirty-tree guard)
