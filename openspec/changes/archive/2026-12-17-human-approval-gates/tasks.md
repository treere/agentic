## 1. Config & orchestrator core

- [x] 1.1 Add `gate`, `gate_timeout`, `gate_on_timeout` to `StepDef` with validation (negative timeout, bad policy rejected at load)
- [x] 1.2 `run_pipeline`: gate check before gated step via injected `approval_waiter`; reject -> FAILED naming step; no waiter -> explicit FAILED; emit `approval_*` events; record attempt

## 2. Executor pending approvals

- [x] 2.1 Pending registry per run (decision event + step name); `approve(run_id, decision)` API; waiter polls cancel token and resolves CANCELLED; `skip_approvals` auto-approve with event
- [x] 2.2 `RunConfig.skip_approvals`; stash in stored submit request (retry parity); set row phase to `approval` while waiting; cleanup on run end

## 3. Transports

- [x] 3.1 Service: `POST /runs/{id}/approve` (404 unknown / 409 not-waiting), `awaiting_approval` in run payload, `skip_approvals` on submit
- [x] 3.2 Dashboard: Approve/Reject buttons in run view when `awaiting_approval` is set, driven by SSE events
- [x] 3.3 MCP: `run_approve` tool (not read-only) + spec delta in control plane
- [x] 3.4 CLI: stdin prompt waiter for foreground `run`, `--skip-approvals` on run/submit, `approve` subcommand (token-aware)

## 4. Verification

- [x] 4.1 Orchestrator tests with fake waiter: approve proceeds, reject fails naming step, timeout abort/approve, cancel-wins, no-waiter failure, skip records auto-approval, ungated pipelines unchanged
- [x] 4.2 Service tests: approve flow end-to-end (gated integrator step pauses, HTTP approve resumes to DONE), 404/409 paths, token middleware still applies
- [x] 4.3 MCP round-trip: submit gated run, poll status shows awaiting, `run_approve` releases it
- [x] 4.4 Full suite green; smoke: gated pipeline on a scratch repo via service + dashboard buttons
