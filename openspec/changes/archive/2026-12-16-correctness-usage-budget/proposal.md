## Why

Two data-integrity bugs undermine everything built on run history: `finished_at`
is stamped at run construction (durations always read ~0s), and workspace
`.env` values load into the server process globally, so the first project's
secrets win for later projects in the same process. On top of that, we record
which model ran each step but not how many tokens it used — cost per run,
per project, and per model is invisible, and there is no way to stop a runaway
loop by budget.

## What Changes

- Fix terminal timestamps: every terminal path (DONE/FAILED/CANCELLED) stamps
  `finished_at` at exit, so durations in UI, `history`, and `stats` are real.
- Isolate workspace env per run: the workspace `.env` snapshot is scoped to
  the run (restored afterwards); real process env still wins; no cross-project bleed.
- Capture token usage per agent step (input/output) from the model result and
  record it in step events; surface totals in run detail and `stats` (per model/project).
- Optional per-run token budget (`max_tokens`, 0 = unlimited): exceeding it
  stops the run as FAILED with a clear budget-exceeded error (not a silent falloff).
- Custom-endpoint text path captures usage the same way; heuristic steps record zero/unknown.

## Capabilities

### New Capabilities
- `usage-accounting`: Per-step token capture, run totals, budget enforcement, cost-oriented aggregates.

### Modified Capabilities
- `run-observability`: Terminal timestamps are stamped at exit; step events carry token usage alongside model/duration.
- `project-config`: Workspace `.env` is loaded into a run-scoped snapshot (explicit file > workspace > cwd precedence unchanged, but never leaked across runs).

## Impact

- Core: usage plumbing through `try_llm`/`run_custom_text`/MCP path into the orchestrator; budget check between steps.
- Configuration: new optional `max_tokens` on run config / submit body (default unlimited).
- No storage migration: usage rides in event payloads; old events read as unknown/zero.
