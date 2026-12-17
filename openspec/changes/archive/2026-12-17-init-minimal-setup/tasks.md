## 1. Implicit default agents

- [x] 1.1 Synthesize `AgentDef(name=role, role=role)` in pipeline validation for step-referenced role names without explicit blocks; explicit definitions win wholesale
- [x] 1.2 Keep load errors for undefined non-role agent names; duplicate-name validation unchanged

## 2. Minimal init scaffold

- [x] 2.1 `init`: `--dir` defaults to `.`; validity/--force behavior unchanged
- [x] 2.2 Default scaffold writes only `.devswarm/pipeline.toml`: guidance header comments, five standard steps (tester `argv = ["python3", "-m", "pytest", "-q"]`, retry wiring), `[done_when]`; no prompt/skill files
- [x] 2.3 `--full` flag reproduces the current verbose scaffold byte-for-byte in behavior (pipeline copy + agents/*.md + skills/example)

## 3. Docs

- [x] 3.1 README project-config section: describe minimal default init, implicit agents, and `--full`

## 4. Verification

- [x] 4.1 Update existing init tests (test_project_config, test_devswarm_dir_mcp) for the minimal default; keep `--full` assertions on the old artifacts
- [x] 4.2 New tests: init in cwd without --dir; minimal scaffold loads via validate-config path and runs a heuristic smoke run; implicit-agent resolution matrix (implicit, explicit-wins, unknown-name error)
- [x] 4.3 Full suite green; smoke: fresh repo -> init -> run a trivial task end to end on the minimal scaffold
