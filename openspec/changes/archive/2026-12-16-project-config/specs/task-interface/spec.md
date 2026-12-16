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

#### Scenario: Project file is used without flags
- **WHEN** a user invokes run without `--config` on a workspace containing `devswarm.toml`
- **THEN** the run executes the project file's pipeline

#### Scenario: Explicit config overrides discovery
- **WHEN** a user invokes run with `--config` on a workspace containing `devswarm.toml`
- **THEN** the run executes the explicit file, ignoring the project file

## ADDED Requirements

### Requirement: Scaffold a project config with init
The system SHALL provide an `init` command writing a commented starter `devswarm.toml` into a workspace, refusing to overwrite without `--force`.

#### Scenario: User initializes a project
- **WHEN** a user runs init on a workspace without `devswarm.toml`
- **THEN** the starter file is created and passes validation

#### Scenario: Init protects existing files
- **WHEN** a user runs init on a workspace that already has `devswarm.toml` without `--force`
- **THEN** the command fails without modifying the file
