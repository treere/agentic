## Context

`kind` is assigned before/during planning and routes early steps. Risk
can only be judged once a diff exists: the reviewer already sees the
diff, test report and changed files, and its verdict is persisted.
The integrator runs after review in sane pipelines and currently only
commits (and optionally pushes / opens PRs) on a task branch.

## Goals / Non-Goals

**Goals:** express "merge low-risk automatically, pause for humans on
anything riskier" in pipeline config; never let LLM optimism override
hard signals; keep auto-merge off unless explicitly configured.

**Non-Goals:** merging without review in custom pipelines that skip the
reviewer step (risk stays `unknown` -> never eligible); auto-merge in
worktree mode when base is checked out elsewhere (fails loudly, branch
preserved); changing PR flow for non-merged runs.

## Decisions

### 1. Risk lives on the reviewer verdict, floored by deterministic signals
- **Decision:** `_ReviewLLM` gains `risk`/`risk_reason`; final risk =
  max(model risk, deterministic floor). Floor signals: `.github/` ->
  high; auth/security/migration/deploy/env/credential path hints and
  lockfiles -> at least medium; >25 files or >500 deleted lines -> high;
  >10 files or >200 deleted or >800 added lines -> medium.
- **Why:** The reviewer has the full picture; floors make the safety
  properties properties of the harness, not of model mood.

### 2. `gate_if` reuses the `when` expression language, extended with `risk`
- **Decision:** Parser accepts `kind` and `risk` names; literals checked
  against each variable's taxonomy (`unknown` allowed for risk).
  `gate` (bool) OR `gate_if` (expr) triggers the existing approval wait.
- **Why:** One validated mini-language for routing and gating; fail-safe
  on `unknown` falls out of normal comparison semantics.

### 3. Auto-merge is project policy, executed by the integrator
- **Decision:** `[project] auto_merge_below` threshold; eligibility =
  threshold != off AND ctx.risk known AND risk <= threshold AND base
  branch explicit-or-non-default. Merge: ff-only first, else no-ff merge
  commit; conflict -> `git merge --abort` + IntegrationResult error.
  Push of a default branch stays refused (warns); PR flow unchanged
  when not merging.
- **Why:** Policy belongs with other project execution preferences;
  integrator is the only git-mutating role, keeping the invariant.

### 4. Risk context flows through AgentContext like history/cancel
- **Decision:** `AgentContext.risk` seeded from run context per step;
  reviewer verdict updates run-context risk + `risk_assessed` event.
- **Why:** Integrator and gate logic read one current value; no verdict
  plumbing through roles signatures.

## Risks / Trade-offs

- [LLM risk judgment noisy] -> Floors bound the downside; verdict +
  signals are auditable in history/UI.
- [Merge while base moved] -> ff fails, no-ff may conflict -> abort +
  preserve branch + FAILED integration; human resolves.
- [Auto-merge to explicit main] -> Opt-in twice (base_branch explicit +
  auto_merge_below set); push to default still refused.

## Open Questions

- Should `stats` aggregate auto-merge rate by risk? Follow-up; data is
  stored on review/integration JSON already.
