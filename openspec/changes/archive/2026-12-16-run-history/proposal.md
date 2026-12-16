## Why

Today a run's story lives in two places that don't serve analysis: a JSON blob
(for CLI runs) and a SQLite store (for service runs) that you can only browse
one run at a time from the dashboard. Questions like "why do my runs fail on
this repo?", "which step burns the most retries?", "what did the reviewer say
last Tuesday?" require manual digging. A proper history layer — queryable,
exportable, summarized — turns past runs into the dataset that improves future
ones (and justifies the per-step model/cost tracking we deferred until now).

## What Changes

- Record the effective model and duration of every agent step in the run
  events (the missing "who did what, with what, how long" dimension).
- `dev-swarm history` CLI over the store DB: list/filter runs (outcome,
  workspace, since/until, task substring), show one run as a timeline.
- `dev-swarm export <run-id> [--format json|markdown]`: full post-mortem
  bundle (record + ordered events + verdicts + diff stat) to stdout/file.
- `dev-swarm stats`: aggregates over the store — runs by outcome, success
  rate, avg iterations/duration, top failing steps, per-workspace breakdown.
- `dev-swarm prune --older-than 30d [--dry-run]`: retention with a preview
  mode (deletes runs + their events; vacuum).
- UI: run detail shows per-step model/duration (from enriched events);
  dashboard gains an Export button (downloads the JSON bundle).

## Capabilities

### New Capabilities
- `run-history`: Queryable history CLI (list/show), post-mortem export (JSON/markdown), aggregate stats, retention pruning.

### Modified Capabilities
- `run-observability`: Agent step events record effective model and duration; UI detail surfaces them.

## Impact

- Core: step events gain `model` + `duration_ms` (orchestrator measures, agents report resolved model); store/API pass them through (payload JSON, no schema migration).
- CLI: three new read-mostly commands + prune (the only destructive one, guarded by `--dry-run` default preview... actually: `--dry-run` flag prints what would go; without it asks? Non-interactive services: require explicit `--older-than`; default refuses without a bound. Decide: prune requires `--older-than`, prints count, needs `--yes` unless `--dry-run`. Keep simple: `--dry-run` default-off? I'll spec: dry-run preview + `--yes` to execute.)
- UI: small additions (step meta in detail, export button reusing the diff/download pattern).
- No pipeline/config changes; works on existing DBs (old events simply lack the new fields).
