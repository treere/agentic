## 1. Config schema & resolution

- [x] 1.1 Add optional `model` to agent step definitions
- [x] 1.2 Resolve effective model as step > agent definition > run-level in `resolve_model()`
- [x] 1.3 Implement project discovery (`devswarm.toml` at workspace root) with flag > project > default precedence and snapshot-at-submit
- [x] 1.4 Reject broken project files fast with path + reason (CLI exit 2 / HTTP 422), never silent fallback

## 2. Transports & scaffolding

- [x] 2.1 Wire per-submit resolution into executor/service (drop single pipeline-at-startup); `serve --config` keeps override meaning
- [x] 2.2 Add `dev-swarm init --dir [--force]` writing the commented starter file
- [x] 2.3 Record `pipeline_source` on the run (persisted request + `GET /runs/{id}` + UI detail)

## 3. Verification

- [x] 3.1 Add automated tests: discovery precedence (flag/project/default), broken project file rejected, per-submit isolation across two projects, step-model beats agent-model beats run-model, init create/refuse-overwrite/force
- [x] 3.2 Update README (project config convention, precedence, init, per-step model example)
