## 1. Run store

- [x] 1.1 Add SQLite store (`runs` + `events` tables): create/get/list runs, append events, per-run tail cap with truncated flag
- [x] 1.2 Sink `observability.event()` into the store (in addition to Logfire/logging) with secret-safe redaction preserved

## 2. Background execution

- [x] 2.1 Implement in-process executor: submit → run id at once, `run_task()` in worker threads, `run_id → status/future` registry
- [x] 2.2 Map workspace-lock conflicts to rejection (409) and record `interrupted` outcome on graceful shutdown

## 3. Service API

- [x] 3.1 Add FastAPI app with `POST /runs` (202 + run id; 422 invalid workspace; 409 busy workspace)
- [x] 3.2 Add `GET /runs` (newest first) and `GET /runs/{id}` (404 unknown) reusing Pydantic result models
- [x] 3.3 Add `GET /runs/{id}/events` SSE endpoint (replay stored events, tail live, close after final outcome; 404 unknown)
- [x] 3.4 Add `dev-swarm serve` command (uvicorn; localhost default, configurable host/port/store path)

## 4. Web UI

- [x] 4.1 Serve single static `index.html` at `/` (no build, vanilla JS): runs table fed by `GET /runs`
- [x] 4.2 Implement run detail view (phase timeline, plan/test/review, branch/commit) fed by `GET /runs/{id}` + live SSE updates with polling fallback

## 5. CLI client & verification

- [x] 5.1 Add `dev-swarm submit --task --dir [--server]` (prints run id, exits immediately) and `dev-swarm watch <run-id>` (streams SSE, exit code reflects outcome)
- [x] 5.2 Add automated tests: async submit returns before completion, 422/404/409 paths, SSE replay+live, store tail cap, UI page serves with expected hooks
- [x] 5.3 Update README with service setup, endpoints, UI tour, and security notes (localhost default, no auth)
