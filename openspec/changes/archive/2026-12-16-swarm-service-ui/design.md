## Context

dev-swarm today is a library + blocking CLI: `run_task()` executes the full
`PLAN→…→INTEGRATE` pipeline synchronously and persists one JSON file per run.
To observe work in flight we need: (1) a process that accepts submissions and
runs them in the background, (2) a store of run records + events that can be
queried and streamed, (3) a UI on top. The orchestrator, agents, and workspace
tooling are reused as-is.

## Goals / Non-Goals

**Goals:**
- `dev-swarm serve` starts an HTTP service; POST a task → run id at once, run proceeds in background.
- Live visibility: per-run event stream (SSE) + run list/detail queries.
- Minimal web UI (single page, no build) showing runs, phase timeline, verdicts, branch/commit.
- Same safety properties as the CLI path (workspace lock, task branches, no default-branch push).

**Non-Goals:**
- Auth/multi-user, TLS, or production hardening (localhost-first; document the gap).
- Parallel runs on the same workspace (existing per-workspace lock still serializes).
- Durable job queue / crash recovery across service restarts (runs are in-memory + persisted records; restart loses in-flight runs — reported, not hidden).
- Rich UI (editing, cancelling, diff rendering) — observe-only v1.

## Decisions

### 1. FastAPI + uvicorn for the service
- **Decision:** HTTP layer on FastAPI, served by uvicorn via `dev-swarm serve`.
- **Why:** Request/response models reuse the existing Pydantic contracts (`RunConfig`, `RunResult`) with zero translation; automatic OpenAPI docs are a free second UI for the API.
- **Alternatives:** stdlib `http.server` — no new deps but hand-rolled routing/SSE/validation; Flask — equivalent but no native Pydantic integration.

### 2. Background execution with in-process executor
- **Decision:** A small executor keeps `run_id → Future/status` in memory and runs `run_task()` in a worker thread pool; the HTTP handler returns after enqueueing.
- **Why:** `run_task()` is synchronous and CPU/light-IO bound (agents); threads are the smallest change that unblocks the request path. No broker to operate.
- **Alternatives:** asyncio rewrite of the pipeline — invasive; Redis/RQ/Celery — durable but a whole infrastructure for v1.

### 3. Run store: SQLite, events appended by the observability layer
- **Decision:** SQLite DB (one file, default `./.dev_swarm.db`) with `runs` + `events` tables. The existing `observability.event()` gains a store sink so every state transition/verdict is persisted and queryable; JSON-file persistence stays as a backup artifact.
- **Why:** Queryable history (`list`, `get`, `events since`) with no server to run; single file is easy to inspect/reset.
- **Alternatives:** keep JSON files + directory scan — listing/filtering and "events since X" get clumsy fast; Postgres — overkill for a local service.

### 4. Live updates via SSE, not websockets
- **Decision:** `GET /runs/{id}/events` is an SSE stream (replay stored events, then tail new ones); UI falls back to polling `GET /runs/{id}` if the stream drops.
- **Why:** One-directional server→client fits perfectly; trivial client code (`EventSource`), no socket protocol to maintain.
- **Alternatives:** websockets — bidirectional power we don't need; pure polling — simplest but laggy/noisy for "watch it work".

### 5. UI: one static page, vanilla JS, served by the service
- **Decision:** A single `index.html` (+ tiny JS) served at `/`, calling the JSON API + SSE. Views: runs table (id, task, outcome, phase, iterations) and run detail (phase timeline, plan summary, test/review verdicts, branch/commit).
- **Why:** No build step, no JS deps, serves from the same process — the smallest UI that answers "cosa sta succedendo".
- **Alternatives:** React/Vite app — better UX ceiling, but build toolchain + separate deploy for v1 observability.

### 6. CLI becomes a thin client too
- **Decision:** Add `dev-swarm submit --task --dir [--server URL]` (prints run id) and `dev-swarm watch <run-id>` (streams SSE to the terminal); existing `run`/`status` keep working against local files.
- **Why:** Same "give work from outside" story for terminal users without duplicating logic.

## Risks / Trade-offs

- [In-flight runs die with the service] → Record `interrupted` outcome on graceful shutdown; document that restart does not resume.
- [Two writers, same workspace] → Reuse the existing workspace lock; second submit gets HTTP 409.
- [Unbounded event growth] → Cap stored tail per run (e.g. last 2000 events) + document retention.
- [No auth] → Bind localhost by default; `--host 0.0.0.0` explicitly opt-in and documented as insecure.
- [Long SSE connections pile up] → Heartbeat comments + client reconnect; single-threaded sanity limit documented.

## Migration Plan

Additive: new modules + deps; `run`/`status` CLI and `run_task()` behavior unchanged. Rollout: store → executor → API → UI → CLI client. Rollback: don't run `serve`; everything else works as before.

## Open Questions

- Default service port (proposed `8765`) and store file location?
- Should `submit` accept full `RunConfig` (verify commands, model) or a curated subset?
- Keep JSON-file run artifacts long-term or deprecate in favor of SQLite?
