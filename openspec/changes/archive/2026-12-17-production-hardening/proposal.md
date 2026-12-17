## Why

Remaining production gaps after the resilience/tools/memory changes:
secrets can enter model context when read tools open `.env`-like files
(tool results are not redacted before the model sees them); per-agent
message histories grow unbounded on long retry chains; there is no
cross-run spend ceiling (per-run token budget only); and the service
has no liveness endpoint for supervision/scripts.

## What Changes

- **Tool-result redaction**: `read_file`/`grep` outputs are passed
  through the existing secret redaction (patterns + exact registered
  values) before returning to the model.
- **History cap**: per-agent histories are trimmed at seed time to a
  bounded number of complete turns (tool call/result pairs never split),
  keeping the first turn and the most recent ones.
- **Daily token budget**: optional `DEV_SWARM_DAILY_TOKEN_BUDGET`
  (env, 0=off) checked at submit against today's recorded usage for the
  workspace; over-budget submits are rejected before any run starts.
- **Health endpoint**: `GET /health` returns status, version, and
  active-run count (unauthenticated, like static UI files).

## Capabilities

### Modified Capabilities
- `agent-native-tools`: read tool outputs are secret-redacted before reaching the model.
- `service-api`: `GET /health`; submit-time daily-budget rejection when configured.
- `run-observability`: per-agent histories remain bounded across attempts within a run.

## Impact

- Code: `agent_tools.py` (redact outputs), `orchestrator.py` (history
  trim at seed), `store.py` (today-token aggregation per workspace),
  `executor.py` (submit-time budget check), `service.py` (health route).
- Behavior: defaults unchanged when budget env unset; redaction may
  mask secret-looking lines in tool results (by design).
