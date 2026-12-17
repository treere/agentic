## 1. Taxonomy & planner classification

- [x] 1.1 Add `TASK_KINDS` + `Plan.kind` (default `feature`); planner LLM schema gains `kind`
- [x] 1.2 Keyword heuristic classifier (bugfix/docs/refactor/chore/feature) used by the no-model fallback and as the run-start default
- [x] 1.3 `RunConfig.task_kind` (`auto` default, Literal-validated); resolution order override > planner > heuristic with `classified` events

## 2. Conditional routing

- [x] 2.1 `StepDef.when` field; `ast`-whitelist parser/validator (kind comparisons only, taxonomy-checked literals) + evaluator
- [x] 2.2 Orchestrator: `run_ctx.kind`; skip evaluation before gate check; skipped attempts/events; retry jumps flow forward past skipped steps

## 3. Submit plumbing

- [x] 3.1 Service `task_kind` field + retry parity; MCP `run_submit` argument; CLI `--task-kind` on run/submit
- [x] 3.2 Dashboard: kind shown on the run view (from plan)

## 4. Verification

- [x] 4.1 Unit tests: heuristic classifier matrix, `when` parser valid/invalid expressions, evaluator semantics
- [x] 4.2 Orchestrator tests: bugfix/feature branches in one pipeline, retry into skipped branch, gate not asked for skipped steps, override beats planner, no-`when` pipelines unchanged
- [x] 4.3 Service + MCP parity tests (submit with kind, retry preserves); full suite green
- [x] 4.4 Smoke: one pipeline with bugfix-only and feature-only steps run twice (bugfix task, feature task) verifying disjoint step paths
