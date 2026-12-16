## 1. Execution safety (findings 1,2,3,5,6)

- [x] 1.1 `tools_cmd`: drain pipes via communicate-timeout loop (no wait-then-read deadlock)
- [x] 1.2 `tools_fs.write_file`: reject `.git` path segments
- [x] 1.3 `orchestrator`: flock-based workspace lock with off-Unix fallback
- [x] 1.4 `coder`: validate all edits in memory before writing any file
- [x] 1.5 `integrator` + `tools_git.head_commit`: reuse existing branch commit on clean-tree retry; record `base_commit`

## 2. Secrets, correctness (findings 4,11,12,13,17,18)

- [x] 2.1 `executor`: register `.env` snapshot values via `add_secret` (cap list growth in `observability`)
- [x] 2.2 `orchestrator`: coder success clears `verified`; `_fail`/`_cancelled` inspect the executing workspace
- [x] 2.3 `reviewer`: protect test dirs/config files (+ pyproject test settings); prompt carries bounded working-tree diff; drop dead condition
- [x] 2.4 `tools_git.branch_diff`: optional explicit base ref/commit parameter
- [x] 2.5 `tools_fs.list_files`: prune `.git`/`node_modules`/`.venv`, stop at cap without materializing all paths

## 3. Scale (findings 9,10,15)

- [x] 3.1 `store`: light-column filtered runs + workspace stats helpers; `stats` uses one joined `json_extract` query
- [x] 3.2 `projects.worktree_flags`: parse only `[project]` table (no full pipeline load)
- [x] 3.3 `service`: TTL-cached runs snapshot shared across SSE clients
- [x] 3.4 `llm`: explicit timeout on custom-endpoint client (env-overridable)

## 4. Access control & lifecycle (findings 7,8,16,19,20 + leftovers)

- [x] 4.1 `service`: optional token middleware (header or `?token=`); lifespan shutdown; startup stale-RUNNING sweep
- [x] 4.2 `cli`: serve refuses non-loopback without `DEV_SWARM_TOKEN`; `--workers` wired to pool size; submit/watch send token header when env set
- [x] 4.3 `mcp_server`: delegate sink attach to shared helper; HTTP transport refuses non-loopback binds; executor shutdown on exit
- [x] 4.4 `models`/`api`: `store_dir` default "" (opt-in `_persist`, failures logged); numeric bounds on run knobs; delete unused `TaskInput`; `IntegrationResult.base_commit`
- [x] 4.5 `observability`: shared `attach_event_store` used by service + MCP; remove duplicate `datetime` import in `stats.py`
- [x] 4.6 UI: dashboard sends stored token (from `?token=` on first load) on API calls and SSE URLs

## 5. Verification

- [x] 5.1 Regression tests: big-output command, `.git` write rejection, flock after crash, atomic coder patches, integrator retry reuse, secret redaction wiring, verified-cleared, worktree-aware fail note, auth 401/pass, stale-run startup sweep, list_files pruning
- [x] 5.2 Full test suite green; smoke: loopback serve still works without token
