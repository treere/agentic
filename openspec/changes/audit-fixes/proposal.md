## Why

A full-repo audit (20 findings, 6 must-fix) found concrete defects: shell
commands with >64KB output deadlock until timeout, coder tools can write
inside `.git`, a crashed process leaves the workspace lock held forever,
`.env` secrets are never registered for redaction, coder patches apply
half-way on failure, and integrator retries after a failed push always fail.
Several paths also degrade with history growth (whole-DB scans per request)
and the HTTP/MCP surfaces have no auth when bound beyond loopback.

## What Changes

- Execution safety: drain pipes while waiting in `run_command`; deny `.git`
  writes in `write_file`; replace the `/tmp` presence-lock with `fcntl.flock`
  (OS releases it on process death); apply coder patch edits atomically
  (validate all in memory, then write); integrator reuses the existing
  branch commit when the tree is clean after a prior attempt.
- Secrets: register workspace `.env` snapshot values with `add_secret` at
  submit time so exact values are redacted from events/exports.
- Pipeline correctness: coder success clears the sticky `verified` flag;
  reviewer anti-cheat also protects test-config files (and pyproject test
  settings) and receives the real bounded diff instead of only `--stat`;
  failure/cancel git-status notes inspect the executing workspace
  (worktree-aware); `branch_diff` accepts the run's recorded base commit.
- Scale: light-column store queries for projects/stats, one joined
  step-signal query for stats (no query-per-run), TTL-cached SSE runs feed,
  `[project]`-only TOML parsing for worktree flags, pruned directory walk
  in `list_files`, explicit timeout on custom-endpoint model clients.
- Access control: optional `DEV_SWARM_TOKEN` required on API routes when
  set (header `X-DevSwarm-Token`, or `?token=` for EventSource streams);
  `serve --host` beyond loopback refuses to start without a token; MCP
  HTTP transport refuses non-loopback binds (stdio remains the default).
- Lifecycle: executor shutdown wired into service lifespan and MCP serve;
  stale `RUNNING` rows from a previous process are marked INTERRUPTED at
  startup.
- Defaults: `RunConfig.store_dir` defaults to "" (no JSON file per run for
  service/library runs; CLI `run` still passes its `--store-dir`);
  `serve --workers` now actually sets the executor pool size; numeric run
  knobs gain bounds; dead code removed (`TaskInput`, duplicate import, dead
  reviewer condition, duplicated event-sink attachment).

## Capabilities

### New Capabilities
- `operational-hardening`: execution-safety, secret-redaction, correctness, scale, and access-control invariants from the audit batch.

### Modified Capabilities
- `service-api`: token-gated API routes when `DEV_SWARM_TOKEN` is set; non-loopback `serve` requires a token; executor shutdown on app exit.
- `task-interface`: `serve` refuses non-loopback bind without `DEV_SWARM_TOKEN`; `--workers` sizes the executor pool.

## Impact

- Behavior changes: service/library runs no longer write `.dev_swarm_runs/*.json`
  (CLI `run` unchanged); non-loopback binds need a token (loopback unchanged);
  `IntegrationResult` gains a `base_commit` field (additive).
- Code: tools_cmd, tools_fs, orchestrator (lock/verified/worktree status),
  coder, integrator, reviewer, llm (client timeout), observability (shared
  sink attach), executor (secret registration), api (`_persist` opt-in),
  service (auth + feed cache + lifespan), cli (token guard/workers/client
  headers), mcp_server (sink delegate + HTTP bind guard), store/projects/
  stats (light queries), models (bounds, dead model removal).
- No new dependencies (fcntl is stdlib; flock has a fallback off-Unix).
