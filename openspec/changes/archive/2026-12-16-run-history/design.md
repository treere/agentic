## Context

The store already persists runs + structured events (SQLite), and the CLI
persists JSON summaries per run. What is missing is (a) *content*: step events
carry phase names but not which model ran them nor how long they took, and
(b) *access*: no query, no export, no aggregates, no retention — analysis
means opening sqlite3 by hand.

## Goals / Non-Goals

**Goals:**
- Every agent step leaves model + duration in the event stream.
- Answer "what happened" from the terminal: list, show, export, stats.
- Safe retention: preview-first prune.
- Surface the new step metadata in the UI detail without redesign.

**Non-Goals:**
- Cross-service analytics / warehousing (one SQLite file is the dataset).
- Cost accounting in currency (durations + model ids recorded; price tables are a separate, rate-dependent problem — deferred).
- Editing history (append-only; prune deletes whole runs only).
- Natural-language querying ("why do runs fail?") — stats show where, humans infer why.

## Decisions

### 1. Enrich step events, don't add tables
- **Decision:** `phase` events gain `model` (effective resolved model or `"heuristic"`) and `duration_ms` (wall time of the step body); command events gain `duration_ms` + `exit_code`. No schema migration (payload JSON).
- **Why:** Events already flow to store/Logfire/SSE; enrichment rides the same pipe and old rows stay valid (missing fields = unknown).
- **Alternatives:** New `steps` table — joins for every query, migration work, same data.

### 2. CLI reads the store DB; JSON-file runs get an import path
- **Decision:** `history`/`export`/`stats`/`prune` take `--db` (default `.dev_swarm.db`); CLI `run` (non-service) histories live in JSON files — `export` accepts a run JSON file too, `history`/`stats` stay DB-scoped and document it.
- **Why:** One query engine (SQL) instead of two; JSON import would duplicate the store for marginal gain.
- **Alternatives:** Unify everything into the DB (import on every CLI run — writes on a read path, surprising).

### 3. Markdown export is a narrative, JSON export is the data
- **Decision:** `--format json` (default): record + events + verdicts + diff stat, machine-readable. `--format markdown`: chronological narrative (header, timeline table, verdicts, failures, diff stat) for pasting into issues/reviews.
- **Why:** Two audiences (scripts vs humans); markdown generated from the same loader, no extra storage.
- **Alternatives:** Only JSON — humans get raw dumps; only markdown — scripts can't consume it.

### 4. Prune is explicit and preview-first
- **Decision:** `prune --older-than 30d` lists what would go (`--dry-run` default behavior = print only); actual delete needs `--yes`. Deletes runs + events in one transaction + `VACUUM`. Refuses to run without `--older-than`.
- **Why:** Destructive ops need guardrails; transaction keeps runs/events consistent.
- **Alternatives:** Auto-retention by count — silent data loss; per-run delete command — finer but rarely needed (defer).

### 5. Stats are simple SQL aggregates
- **Decision:** Counts by outcome, success rate, avg iterations/duration (from created/finished), top failing steps (from `phase`+`failed` events), per-workspace breakdown, all over an optional `--since/--workspace` filter.
- **Why:** Answers the post-mortem questions directly with queries anyone can extend.
- **Alternatives:** Fancy breakdowns (per-model cost) — needs price data we deliberately don't track yet.

### 6. UI: step meta line + export button, nothing more
- **Decision:** Detail Overview shows per-step `model · duration` chips (from events, "unknown" when absent); an Export button downloads the JSON bundle via the existing API shape (client-side blob from `GET` calls).
- **Why:** Keeps the dashboard-v2 information architecture; no new endpoints (export composes existing ones client-side).
- **Alternatives:** Server-side export endpoint — new API for what the client can already assemble.

## Risks / Trade-offs

- [Duration includes queueing, not just model time] → Documented as wall time; good enough for "what's slow" triage.
- [Old events lack model/duration] → UI/stats show "unknown", never crash; COALESCE-style defaults in queries.
- [Prune on a live DB] → Single transaction; in-flight runs re-create their rows on completion (upsert semantics already used).
- [Markdown fidelity] → Best-effort narrative; JSON is the source of truth when they disagree (stated in the export header).

## Migration Plan

Additive: event fields (ignored by old readers), new CLI commands, UI additions. Rollback: don't call them. No migration (payload JSON is schemaless).

## Open Questions

- Should `history` also read the JSON-file run dir (unify CLI + service histories)? Proposed: no for now, documented gap.
- Time parsing for `--since` (ISO only, or also `7d`/`yesterday`)? Proposed: ISO + `Nd` shorthand.
