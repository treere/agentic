## Context

The interpreter executes steps linearly with retry jumps; the planner
already produces a typed `Plan` (summary/steps/files/verify) that is
stored on every run. Classification belongs to that same moment: the
planner reads the task, and the pipeline can branch from its answer.
Two more sources must agree with it: the no-model heuristic path and an
explicit operator override at submit time.

## Goals / Non-Goals

**Goals:**
- One pipeline TOML serves bugfix/feature/refactor/docs/chore work, with
  per-step conditions decided inside the run (not by the submitter).
- Routing is declarative and validated at load — no eval, no silent typos.
- Override available for when the operator knows better than the planner.

**Non-Goals:**
- Free-form labels or user-defined taxonomies (fixed five kinds in v1).
- Per-kind `done_when` criteria (a follow-up; routing steps already
  changes what "verified" means in practice).
- ML classification or confidence scores (planner LLM + keyword heuristic
  are enough; the override covers disagreements).

## Decisions

### 1. Taxonomy on `Plan.kind`, five fixed kinds
- **Decision:** `Plan.kind: Literal["bugfix","feature","refactor","docs","chore"]`
  defaulting to `"feature"`. The planner LLM schema gains the same field.
- **Why:** The plan is already stored per run, versioned by pydantic, and
  shown in the UI; defaulting keeps legacy stored plans loadable.
- **Alternatives:** A separate classification record/table — new state to
  keep in sync with the plan for zero benefit in v1.

### 2. `when` expressions over `kind` only, parsed with `ast`, never eval'd
- **Decision:** `StepDef.when: str = ""`. Grammar: comparisons
  `kind == "x"`, `kind != "x"`, `kind in ["a", "b"]`, `kind not in [...]`,
  combined with `and`/`or`/`not` and parentheses. Validation walks the
  `ast` tree with a node whitelist and checks every literal against the
  taxonomy; evaluation walks the same tree. Anything else is a load error.
- **Why:** Pipelines are authored in TOML by project owners; a tiny
  expression language covers routing needs without Python's eval surface.
- **Alternatives:** `when = ["bugfix"]` list-only syntax — simpler, but
  can't express `!= docs` or compound conditions that real routing wants;
  list form can be added later if the expression proves too much.

### 3. Kind resolution order: override > planner > heuristic
- **Decision:** `run_ctx.kind` initializes from `RunConfig.task_kind`
  (when not `"auto"`) else the keyword heuristic over the task text. A
  planner step then sets it from `Plan.kind` unless an override exists.
  Each assignment emits `classified` with its `source`.
- **Why:** Steps before any planner (e.g. a command step) still route
  sanely; the planner refines rather than being the only classifier;
  the operator override always wins and is auditable.
- **Alternatives:** Classify only at planner completion and treat earlier
  steps as kind-agnostic — simpler, but then reproduce-first bugfix
  command steps (the motivating case) can't be gated by kind.

### 4. Skipped steps are recorded, free, and flow forward on retry
- **Decision:** A false `when` records an attempt (`kind="skip"`, ok) and
  an event, consumes no retry budget, and advances. A retry jump whose
  target doesn't match the kind simply flows forward through subsequent
  skips to the next matching step (or pipeline end -> done_when check).
- **Why:** Forward flow is the only sane semantics for jumps into a
  branch the current kind doesn't take; recording makes the taken path
  visible in briefs/UI.

### 5. Gate check happens after the skip check
- **Decision:** `when` is evaluated before `gate`: a skipped step never
  asks for approval.
- **Why:** Asking a human to approve a step that won't run is noise.

## Risks / Trade-offs

- [Planner misclassifies] -> Override at submit + heuristic baseline;
  classification event makes mistakes visible in post-mortem.
- [`when` typos silently routing wrong] -> Load-time validation against
  the taxonomy turns typos into startup errors.
- [Retry into skipped region wastes a jump] -> Bounded by the same global
  iteration cap; recorded in attempts for debugging.

## Migration Plan

Additive: new optional fields with safe defaults; existing pipelines
without `when` behave identically. Rollback: remove `when` lines.

## Open Questions

- Per-kind `done_when` overrides (`[done_when.bugfix]`) — defer until
  routing proves insufficient for a real pipeline.
- Should `stats` break down by kind in the same change? Lean: follow-up,
  data is already stored on the plan.
