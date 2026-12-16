## 1. Step metadata in events

- [x] 1.1 Measure wall time per agent/command step and emit `duration_ms` on step events
- [x] 1.2 Record the effective resolved model (`heuristic` when none) on agent step events
- [x] 1.3 Surface per-step model/duration in the UI run detail (Overview), `unknown` for old events

## 2. History CLI

- [x] 2.1 Add `dev-swarm history [--db] [--outcome] [--workspace] [--since/--until] [--task]` list + single-run timeline
- [x] 2.2 Add `dev-swarm export <id> [--format json|markdown] [--out]` (record + ordered events + verdicts + diff stat)
- [x] 2.3 Add `dev-swarm stats` (outcome counts, success rate, avg iterations/duration, top failing steps, per-workspace) with history filters
- [x] 2.4 Add `dev-swarm prune --older-than <Nd> [--yes]` (preview by default, transactional delete + VACUUM, refuses unbounded)

## 3. Verification

- [x] 3.1 Add automated tests: step events carry model/duration, history filters, export JSON/markdown content, stats math on fixture DB, prune dry-run vs execute, old events without fields render as unknown
- [x] 3.2 Update README (history tour: list/show/export/stats/prune, step metadata)
