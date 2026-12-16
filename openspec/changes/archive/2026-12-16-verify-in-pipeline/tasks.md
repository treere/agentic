## 1. Schema & interpreter

- [x] 1.1 Remove `RunConfig.verify_commands`; add `StepDef.verify: bool = false`; carry `StepDef` on `AgentContext`
- [x] 1.2 Tester executes its step's `argv`; empty `argv` → incomplete with TOML-pointing message
- [x] 1.3 Succeeding `verify = true` command steps set `tests_passed`; `done_when` satisfied by any passing verifying step
- [x] 1.4 Default pipeline: bare tester step + explanatory comment

## 2. Transports

- [x] 2.1 CLI: drop `--verify-cmd` from `run`/`submit`, remove parser helper
- [x] 2.2 Service: drop `verify_commands` from `SubmitRequest`; resubmit ignores legacy keys
- [x] 2.3 UI: drop verify textarea from submit form and request body

## 3. Verification

- [x] 3.1 Add test helper building a verifying pipeline; migrate all `verify_commands` test usages to it
- [x] 3.2 New tests: tester without `argv` fails actionable; `verify = true` command satisfies DoD; legacy stored request retry ignores verify keys
- [x] 3.3 README: verification documented as pipeline steps only (replace all `--verify-cmd` examples)
