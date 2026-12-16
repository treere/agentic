## 1. Correctness fixes

- [x] 1.1 Stamp `finished_at` at every terminal exit (DONE/FAILED/CANCELLED/budget) via one finalize path; UI/`stats` durations become real
- [x] 1.2 Scope workspace `.env` to the run (snapshot + restore in worker thread; real env wins per-key; no cross-project bleed in one process)

## 2. Token accounting & budget

- [x] 2.1 Capture `result.usage` on all model paths (native, custom text, MCP) and emit `tokens_in`/`tokens_out` on step events; heuristic steps omit them
- [x] 2.2 Add optional `max_tokens` (run config + submit body, 0 = unlimited) with between-step enforcement ending the run FAILED with a clear error
- [x] 2.3 Surface totals in run detail (step chips) and `stats` (per-model/workspace token aggregates)

## 3. Verification

- [x] 3.1 Add automated tests: finished_at > created_at after a real quick run, env isolation across two sequential submits in one process, usage recorded from a fake model result, budget stop releases lock, stats token math on fixture events
- [x] 3.2 Update README (usage fields, budget flag, env scoping behavior)
