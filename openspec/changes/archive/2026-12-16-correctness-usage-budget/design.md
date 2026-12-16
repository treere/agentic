## Context

`RunResult.finished_at` uses `default_factory=now` at construction and is never
updated, so every persisted record claims it finished when it started.
`ensure_env()` mutates global `os.environ` with `setdefault`, so in a
long-running service the first workspace `.env` wins for all later workspaces
sharing key names. Model results in pydantic-ai carry `.usage` (input/output
tokens) but both call paths (`try_llm`, `run_custom_text`, MCP async) discard it.

## Goals / Non-Goals

**Goals:**
- Real durations everywhere (UI took, `history`, `stats` avg duration).
- Per-run env isolation in a shared server process.
- Token usage per agent step, totals per run/project/model, optional hard budget.

**Non-Goals:**
- Currency pricing (token counts only; prices change and belong to the operator's spreadsheet).
- Exact provider billing reconciliation (usage as reported by the provider SDK).
- Migrating old records (old events simply have no usage fields).

## Decisions

### 1. Stamp `finished_at` in one finalize helper
- **Decision:** All terminal returns (DONE/FAILED/CANCELLED/budget-exceeded) funnel through setting `finished_at = now()` before persistence; `save_result` already prefers the field.
- **Why:** One place, no missed path; old rows keep their (wrong) values but new rows are correct.
- **Alternatives:** Stamp in store on update — hides logic in persistence, CLI-run JSON path would still be wrong.

### 2. Run-scoped env via context snapshot, applied in worker thread
- **Decision:** At submit, the executor captures the workspace env snapshot (parsed `.env` dict, real env wins per-key) and applies it around the run via a context-variable/set-restore in the worker thread; LLM builders read `DEV_SWARM_API_*` from the scoped view first, then process env.
- **Why:** Worker threads are the isolation unit we already have; restore-on-exit makes sequential submits in one process independent. No global mutation visible to other runs.
- **Alternatives:** Thread-local env copies — build_agent reads os.environ directly everywhere; passing env dict through every signature — wide churn for the same effect via contextvar.

### 3. Usage rides step events; budget checked between steps
- **Decision:** Agent call sites append `(input, output)` usage to the context; the orchestrator emits it in the existing `step` event (`tokens_in`, `tokens_out`) and tracks cumulative total. After each step, if `max_tokens > 0` and total exceeds it, the run ends FAILED with `token budget exceeded` (lock released, partial artifacts noted like other failures). Custom text path reads `result.usage` from the str-agent result identically.
- **Why:** Events are already the analysis substrate (history/stats/UI); between-step checks match the cooperative cancellation model (never mid-call).
- **Alternatives:** Abort mid-call on token estimates — providers don't stream token counts reliably enough; record-only without enforcement — half the feature.

### 4. Heuristic steps report zero usage
- **Decision:** Steps without a model call emit no token fields (read as unknown), never fabricated numbers.
- **Why:** Honest data; stats aggregates skip missing values rather than averaging zeros in.

## Risks / Trade-offs

- [Provider usage fields differ (some endpoints omit usage)] → Missing usage records as unknown; budget only enforced on known totals (documented).
- [Contextvar scoping leaks if a future code path spawns threads] → Snapshot/restore ispaired in the same worker; new thread spawns must re-apply (noted in code comment).
- [Budget stops a run right before integrate] → Same semantics as failure: commit does not happen, partial workspace state reported; operator retries with higher budget.

## Migration Plan

Additive: new optional config field, new event fields, timestamp fix. Old DBs: durations for old runs remain ~0 (events still allow recomputing real span from first/last event timestamps where needed).

## Open Questions

- Should `stats` also estimate currency from a user-supplied price table env (`DEV_SWARM_MODEL_PRICES`)? Deferred until counts prove useful.
