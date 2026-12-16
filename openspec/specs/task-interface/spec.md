# task-interface Specification

## Purpose
TBD - created by archiving change pydantic-ai-dev-swarm. Update Purpose after archive.
## Requirements
### Requirement: Submit a task via CLI
The system SHALL provide a CLI command to start a run by specifying a task description and a target workspace directory.

#### Scenario: CLI starts a run
- **WHEN** a user invokes the run command with `--task` and `--dir`
- **THEN** the system validates inputs, starts the orchestrated run, and prints the run id and final outcome

#### Scenario: Invalid workspace is rejected
- **WHEN** a user provides a `--dir` that does not exist or is not a git repository
- **THEN** the CLI exits with a clear error and no workspace changes are made

### Requirement: Inspect run status and result
The system SHALL expose run status and final result (outcome, phase, summary, branch/commit when present) through the CLI.

#### Scenario: User inspects a completed run
- **WHEN** a user requests status for a known run id
- **THEN** the system displays the recorded outcome, phase history, and integration summary

### Requirement: Core run callable independent of transport
The system SHALL expose a programmatic core entry (e.g. `run_task(task, workspace_dir, config)`) that returns a structured run result.

#### Scenario: Core invoked without CLI
- **WHEN** a caller invokes the core entry with a valid task and workspace
- **THEN** it receives a typed result object containing run id, outcome, and reports without depending on CLI parsing

