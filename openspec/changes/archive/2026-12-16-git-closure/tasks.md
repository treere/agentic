## 1. Publication (PR)

- [x] 1.1 Add `open_pr` + `pr_url`: integrator pushes (guarded) then creates the PR via gh/glab when present; failures warn, commit stands
- [x] 1.2 Surface `pr_url` in run detail/export; include the markdown post-mortem as PR body when available

## 2. Worktree isolation

- [x] 2.1 Add worktree create/remove tools; executor honors `worktree=true` (per-run checkout on the task branch, lock keyed by worktree, removal in finally with warn-on-failure)
- [x] 2.2 Accept `open_pr`/`worktree` in submit body + CLI flags; persist with the stored request for retry fidelity

## 3. Branch cleanup

- [x] 3.1 Add `dev-swarm cleanup-branches --dir [--merged-only implied] [--all-agent] [--yes]` preview-first deletion of stale local `agent/*` branches

## 4. Verification

- [x] 4.1 Add automated tests: fake `gh` script records PR call and URL lands in record; missing CLI warns not fails; two concurrent worktree runs on one repo both commit; cleanup preview vs execute on fixture branches
- [x] 4.2 Update README (PR flow, worktree mode, cleanup command, mixing-modes warning)
