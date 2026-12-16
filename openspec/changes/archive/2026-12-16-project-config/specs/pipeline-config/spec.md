## MODIFIED Requirements

### Requirement: Define pipelines as ordered steps
The system SHALL load an ordered step list from the TOML config where each step is either an agent call (`uses = "agent.<name>"`) or a deterministic action (`uses = "command"` with `argv`, or `uses = "fail"` with `message`), with a per-step retry budget and an on-failure policy (`retry_step` or `abort`).

#### Scenario: Default flow runs unchanged
- **WHEN** no config file is provided
- **THEN** the embedded default config reproduces the plan/implement/test/review/integrate flow with identical outcomes

#### Scenario: Deterministic command step runs
- **WHEN** a pipeline contains a command step (e.g. a formatter or linter)
- **THEN** the orchestrator runs it in the workspace and treats nonzero exit or timeout as step failure per its on-failure policy

#### Scenario: Step references an unknown agent
- **WHEN** a step uses `agent.<name>` with no matching agent definition
- **THEN** config loading fails with an error naming the step and the missing agent

#### Scenario: Agent step declares its own model
- **WHEN** an agent step sets `model`
- **THEN** that step's model call uses it, overriding the agent definition's model and the run-level model

#### Scenario: Project file is discovered automatically
- **WHEN** a workspace contains `devswarm.toml` and no explicit config is given
- **THEN** loading resolves to the project file per the flag > project file > default precedence
