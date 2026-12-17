## 1. Redaction & history bounds

- [x] 1.1 Redact read_file/grep outputs in agent_tools via observability.redact
- [x] 1.2 Turn-aware history trim at orchestrator seed time (first + recent turns, pairs intact)

## 2. Budget & health

- [x] 2.1 `store.tokens_today(workspace)` aggregate; Executor submit-time daily budget check from env knob
- [x] 2.2 `GET /health` endpoint (status/version/active_runs, unauthenticated)

## 3. Verification

- [x] 3.1 Tests: redacted .env read, trim preserves pairing and first turn, budget rejection at/over cap and pass-through when unset, /health shape + no data leak
- [x] 3.2 Full suite green
