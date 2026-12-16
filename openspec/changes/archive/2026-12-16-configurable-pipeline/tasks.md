## 1. Config schema & loading

- [x] 1.1 Define Pydantic models for agent definitions (name, purpose, system_prompt, model, tools allowlist) and pipeline steps (agent/command/fail, retry, on_fail) plus `done_when`
- [x] 1.2 Implement TOML loader with full validation (unknown agent refs, unknown tools, duplicate names) and actionable error messages
- [x] 1.3 Ship embedded `default_pipeline.toml` reproducing today's flow/agents; `--config` replaces it wholesale (no merge)

## 2. Pipeline interpreter

- [x] 2.1 Implement step interpreter in the orchestrator (run step → route on success/failure per step policy, record phase history, bounded retries)
- [x] 2.2 Implement deterministic step handlers (`command` with timeout/tail capture, `fail` with message)
- [x] 2.3 Evaluate `done_when` at pipeline end and surface waived criteria in the run record

## 3. Agent parameterization

- [x] 3.1 Parameterize role agents by definition (purpose/system prompt/model/tool allowlist) while keeping typed output contracts
- [x] 3.2 Enforce tool allowlists per agent and warn on mutation tools granted to review-like steps

## 4. CLI, service & verification

- [x] 4.1 Add `--config` to `run`/`serve` and `validate-config` command (no workspace touched)
- [x] 4.2 Add automated tests: default config parity, custom personality/planner prompt used, command-step pass/fail, invalid configs rejected, `done_when` enforcement
- [x] 4.3 Update README with config reference, example TOML, and the 3.10/3.11 `tomllib` decision
