## 1. Config & plumbing

- [x] 1.1 `ProjectConfig.commit_to_base`; `effective_worktree` raises on conflict
- [x] 1.2 `AgentContext.commit_to_base` plumbed from pipeline project config in orchestrator ctx creation

## 2. Integrator direct-commit path

- [x] 2.1 Named-branch guard; head_before capture; clean-tree reuse of this run's `agent(<run-id>):` HEAD commit; else `commit_all`
- [x] 2.2 Push current branch iff allow_push and non-default (warn-skip otherwise); PR warn-skip; default-branch-implicit warning via `_warn`

## 3. Docs & visibility

- [x] 3.1 `dev-swarm config` Project line includes commit_to_base; README project-config note (dedicated/clean-tree caveat)

## 4. Verification

- [x] 4.1 Tests: direct commit lands on current branch with no agent branch created; worktree rejected; detached HEAD fails; retry reuses commit; push skipped+warned on default branch; policy off unchanged
- [x] 4.2 Full suite green
