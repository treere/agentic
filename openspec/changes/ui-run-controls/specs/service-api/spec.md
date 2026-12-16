## MODIFIED Requirements

### Requirement: Submit a task asynchronously over HTTP
The system SHALL expose `POST /runs` accepting a task description, workspace directory, and run options, and SHALL return a run id immediately while execution continues in the background.

#### Scenario: Successful submission
- **WHEN** a client posts a valid task and an existing git workspace
- **THEN** the service responds `202` with the run id and starts the orchestrated run in the background

#### Scenario: Invalid workspace is rejected
- **WHEN** a client posts a `--dir` equivalent that does not exist or is not a git repository
- **THEN** the service responds `422` with a clear error and starts nothing

#### Scenario: Busy workspace is rejected
- **WHEN** a client submits a task for a workspace that already has an active run
- **THEN** the service responds `409` and leaves the active run untouched

## ADDED Requirements

### Requirement: Cancel an active run over HTTP
The system SHALL expose `DELETE /runs/{id}` accepting cancellation for active runs (`202`), rejecting unknown ids (`404`) and already-terminal runs (`409`).

#### Scenario: Client cancels an active run
- **WHEN** a client deletes an active run id
- **THEN** the service responds `202` and the run record transitions to `CANCELLED` with partial history
