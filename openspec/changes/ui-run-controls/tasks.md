## 1. Cooperative cancellation core

- [ ] 1.1 Add cancel token to `AgentContext` and check it in the pipeline interpreter before every step (unset = current behavior)
- [ ] 1.2 Make `run_command` abortable via the token (terminate child, return cancelled marker mapped to run termination)
- [ ] 1.3 Introduce terminal `CANCELLED` outcome: record partial history/artifacts, release lock, note uncommitted branch state

## 2. Service, CLI & UI

- [ ] 2.1 Add `DELETE /runs/{id}` (202 active / 404 unknown / 409 terminal); executor tracks per-run tokens
- [ ] 2.2 Add cancel button in run detail (active runs only) with wind-down state until terminal; `watch` exits non-zero on `CANCELLED`
- [ ] 2.3 Surface `CANCELLED` distinctly in list/detail/store queries

## 3. Verification

- [ ] 3.1 Add automated tests: cancel between steps, cancel during long command, cancel finished → 409, unknown → 404, lock released after cancel (resubmit succeeds)
- [ ] 3.2 Update README (cancel semantics: cooperative, branch kept, quota note) and note the P1→P2 ordering
