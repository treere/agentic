## Why

Task classification today is one-dimensional (`kind`): it routes steps
*before* work happens, but says nothing about how risky the resulting
change is. Operators cannot express "low-risk changes may merge
themselves; anything touching auth or deleting lots of code waits for
me" — every run is either fully gated or fully autonomous.

## What Changes

- **Risk dimension (post-change)**: the reviewer verdict gains `risk`
  (`low|medium|high`), `risk_reason`, and `risk_signals`. Deterministic
  signals (sensitive paths, lockfiles, deletion/diff size) impose a
  *floor* the LLM judgment cannot go below; the model may raise it.
  Emitted as a `risk_assessed` event and stored on the review.
- **Conditional gates**: steps gain `gate_if = "<expr>"` — the existing
  gate now fires only when the expression over the run context
  (`kind`, `risk`) is true. `risk` is `unknown` before review, and
  expressions like `risk != "low"` therefore fail safe (ask) when
  unassessed. The `when` mini-language is extended to the `risk` variable.
- **Auto-merge policy**: `[project] auto_merge_below = "off|low|medium|high"`
  (default `off`). When set, the integrator merges the task branch into
  the base branch after commit if the assessed risk is at or below the
  threshold (approved + verified pipeline position still required by
  step order). Auto-merge to main/master only when that base branch was
  explicitly configured; pushing a default branch stays refused.
  Conflicts abort the merge cleanly and fail integration with the task
  branch preserved.

## Capabilities

### New Capabilities
- `risk-based-merge`: post-change risk assessment with deterministic floors, conditional gates, risk-gated auto-merge.

### Modified Capabilities
- `dev-agent-roles`: reviewer verdict carries risk fields.
- `pipeline-config`: `gate_if` expression field; `[project] auto_merge_below`.
- `agent-config`: integrator merge behavior is driven by project policy + run risk context (no new per-agent field).

## Impact

- Code: `models.py` (ReviewVerdict risk fields, IntegrationResult merge
  fields), `agents/reviewer.py` (floor computation, LLM risk, branch
  diff already present), `config.py` (gate_if + auto_merge_below +
  risk variable in expression validation), `orchestrator.py`
  (risk tracking, gate_if evaluation, risk_assessed event, ctx risk
  plumbing), `agents/integrator.py` + `tools_git.merge_branch`
  (ff/no-ff merge with abort-on-conflict), `ui/app.js` (risk badge).
- Behavior: default `auto_merge_below = off` and no `gate_if` ->
  unchanged. Risk assessment is additive metadata until policy uses it.
