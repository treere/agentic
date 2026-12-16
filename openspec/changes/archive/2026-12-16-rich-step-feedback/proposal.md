## Why

Steps already fail and retry — but the handoff is lossy: the coder gets a
500-char error string, review verdicts collapse into one line, and
deterministic command output reaches no agent at all. The reviewer → coder
loop (the core of the swarm) therefore works half-blind: the coder knows
*something* failed, not *what exactly* and *where*. Making failure context
structured, bounded, and shared turns retries from "try again" into "fix
this specific thing".

## What Changes

- A structured run context (blackboard) per run: every step appends an
  attempt record (step, kind, ok, summary, detail bounded per-section);
  command stdout/stderr is captured keyed by step name; failures accumulate
  newest-first instead of overwriting a single feedback string.
- Agent briefs built from context with a total budget (newest attempts first,
  oldest dropped): the coder receives plan + last review verdict (with
  requested changes) + last test output + recent command outputs; the reviewer
  additionally receives recent command outputs alongside diff and report.
- Step failure stays a first-class event (exceptions, model errors, nonzero
  exits all produce structured failures routed per step policy) — unchanged
  mechanics, richer payload.
- Planner and integrator inputs unchanged (no re-planning loop in this change).

## Capabilities

### New Capabilities
- `run-context`: Structured per-run context (attempt records, command outputs, budgets) assembled by the orchestrator and consumed as agent briefs.

### Modified Capabilities
- `dev-agent-roles`: Coder and reviewer receive structured context briefs (verdicts, outputs, failures) instead of a single feedback string.
- `agent-orchestration`: Attempt history and command outputs persist across retries; briefs are rebuilt per attempt within budget.

## Impact

- Core: context assembly in the orchestrator + brief builders per role; agent prompts grow (bounded) — model cost per retry rises slightly, success rate per retry should rise more.
- No schema/config changes (no new TOML surface); no transport changes (briefs are internal).
- Existing retry/route mechanics untouched; tests assert on brief *content*, not prompts verbatim.
