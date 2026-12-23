## 1. Risk assessment

- [x] 1.1 `ReviewVerdict.risk/risk_reason/risk_signals`; `_ReviewLLM` gains risk fields; deterministic floor function (sensitive paths, lockfiles, diff size via numstat)
- [x] 1.2 Reviewer applies floor over model risk (heuristic fallback = floor); orchestrator stores risk + emits `risk_assessed`

## 2. Conditional gates & expression language

- [x] 2.1 Parser/evaluator: allow `risk` variable with its own literal taxonomy; `StepDef.gate_if` validated like `when`
- [x] 2.2 Orchestrator: gate fires on `gate` OR true `gate_if` evaluated with (kind, risk); ctx carries risk

## 3. Auto-merge

- [x] 3.1 `[project] auto_merge_below`; `tools_git.merge_branch` (ff then no-ff, abort on conflict, clean-tree + checkout guards)
- [x] 3.2 Integrator: eligibility (known risk <= threshold, explicit-or-non-default base), merge, push-base rules, IntegrationResult merged fields; dashboard risk badge

## 4. Verification

- [x] 4.1 Floor unit tests (paths, lockfiles, size thresholds); reviewer floor-over-model test
- [x] 4.2 Gate_if tests: low skips ask, high asks, unknown asks; parser rejects bad risk literals
- [x] 4.3 Auto-merge integration: low-risk merges to explicit base, high-risk does not, unknown never; conflict abort preserves branch
- [x] 4.4 Full suite green; smoke: two runs on a scratch repo (docs change auto-merges, auth change pauses at gate)
