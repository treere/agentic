## Context

`_RunContext` today holds only the *latest* plan/change/report/verdict plus
one `feedback: str` overwritten on every failure (capped at 500 chars at the
call site). The coder prompt is `task + plan.summary + steps + feedback`.
The reviewer sees diff + current report only. Command steps return
ok/fail with stdout captured but discarded after the step. Retry works, but
each retry knows less than the run does.

## Goals / Non-Goals

**Goals:**
- Coders see *what* failed with enough detail to fix it: last review verdict
  (comments + requested changes), last test output, recent command outputs.
- Failures accumulate as structured records (step, kind, summary, detail),
  newest-first, within a total budget — no more single-string overwrite.
- Command output becomes readable context for later agent steps.
- Failure stays routable: same `on_fail`/`retry` mechanics, richer payload.

**Non-Goals:**
- Re-planning (planner input unchanged; planner never sees failures in v1).
- Unbounded context: hard budgets, oldest dropped first, always.
- Persisting the full context in the store (events already capture transitions;
  in-memory context + existing reports suffice for v1).
- New TOML surface (no config changes; briefs are assembled, not configured).

## Decisions

### 1. Attempt records + keyed command outputs (blackboard)
- **Decision:** `_RunContext` gains `attempts: list[AttemptRecord]` (`step`, `kind`, `ok`, `summary`, `detail` ≤4k chars) appended on every step completion, and `command_outputs: dict[str, str]` (tail ≤2k chars each) on every command step. A `build_brief()` renders role-specific briefs within a ~6k char total budget, newest first.
- **Why:** Structured + bounded beats a longer string: sections survive, truncation is per-section and predictable, tests can assert on structure.
- **Alternatives:** Bigger feedback string — same information, unparseable and untestable; full history unbounded — token blowup on flapping runs.

### 2. Coder brief: plan + verdicts + outputs, newest first
- **Decision:** `build_coder_brief()` emits: task + plan summary/steps; "latest review" (approved flag, comments, requested_changes list in full); "latest tests" (command + exit + output tail); "recent commands" (per-step tails); then older failures newest-first until budget. Replaces the single feedback string (kept as first line for continuity).
- **Why:** Mirrors exactly what a human fixer asks: what broke, where, what did the checks say.
- **Alternatives:** Give coder everything unfiltered — wastes the budget on stale attempts; give only last failure — loses the pattern across attempts.

### 3. Reviewer brief gains command outputs
- **Decision:** Reviewer prompt adds an "other step outputs" section (command steps since last implement, bounded) next to diff + report.
- **Why:** The reviewer judges verification; lint/typecheck command output is verification evidence it currently can't see.
- **Alternatives:** Leave reviewer as-is — keeps the blind spot the user explicitly flagged.

### 4. Failure stays mechanical, payload gets structured
- **Decision:** `StepOutcome` keeps `(ok, feedback, fail_prefix, cancelled)`; the orchestrator *additionally* records an `AttemptRecord` per step and derives the next feedback from the brief, not from a single error string. Routing (`abort`/`retry_step`, budgets) untouched.
- **Why:** No behavior change in *flow*, only in *information* — retry tests keep passing, new tests assert brief content.
- **Alternatives:** New outcome types per failure kind — churns every adapter for no routing benefit.

### 5. Budgets: 4k detail / 2k command tail / 6k brief
- **Decision:** Per-section caps as above, brief filled newest-first, hard stop at budget.
- **Why:** Numbers small enough to keep prompt cost sane, large enough for a traceback + a verdict. Tunable later, constants now (not config surface — see non-goals).
- **Alternatives:** Configurable budgets — premature knob; unbounded — see token blowup.

## Risks / Trade-offs

- [Prompt cost per retry rises] → Bounded (~6k chars); expected fewer retries overall. Watch real runs, tune caps.
- [Secrets in command output flow into prompts] → Redaction already applies to logged args; extend the same `redact()` to stored command tails before briefing.
- [Stale context misleads after many retries] → Newest-first + budget naturally ages out old attempts; verdicts always show their attempt age implicitly by order.

## Migration Plan

Purely additive internals: context fields, brief builders, adapter call-site changes (pass brief instead of raw feedback string). Rollback: revert. No config/store/transport changes.

## Open Questions

- Should the planner see a compact failure digest after N consecutive failures (re-plan trigger)? Proposed: no, observe first.
- Persist attempt history on the run record for post-mortem (events carry transitions today)? Proposed: later, if debugging needs it.
