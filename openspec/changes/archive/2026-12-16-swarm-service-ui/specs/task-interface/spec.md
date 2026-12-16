## MODIFIED Requirements

### Requirement: Submit a task via CLI
The system SHALL provide a CLI command to start a run by specifying a task description and a target workspace directory.

#### Scenario: CLI starts a run
- **WHEN** a user invokes the run command with `--task` and `--dir`
- **THEN** the system validates inputs, starts the orchestrated run, and prints the run id and final outcome

#### Scenario: Invalid workspace is rejected
- **WHEN** a user provides a `--dir` that does not exist or is not a git repository
- **THEN** the CLI exits with a clear error and no workspace changes are made

#### Scenario: CLI submits to the service
- **WHEN** a user invokes the submit command with `--task`, `--dir`, and `--server`
- **THEN** the CLI posts the task to the service, prints the returned run id immediately, and exits without waiting for completion

## ADDED Requirements

### Requirement: Watch a service run from the CLI
The system SHALL provide a CLI watch command that streams a service run's events to the terminal until the run finishes.

#### Scenario: User watches a running run
- **WHEN** a user invokes watch with a known run id and reachable server
- **THEN** the CLI prints phase transitions and verdicts live and exits with status 0 on DONE and non-zero on FAILED
