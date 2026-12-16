## MODIFIED Requirements

### Requirement: Submit a task asynchronously over HTTP
The system SHALL expose `POST /runs` accepting a task description, workspace directory, and run options, and SHALL return a run id immediately while execution continues in the background.

#### Scenario: Successful submission
- **WHEN** a client posts a valid task and an existing git workspace
- **THEN** the service responds `202` with the run id and starts the orchestrated run in the background

#### Scenario: Invalid workspace is rejected
- **WHEN** a client posts a `--dir` equivalent that does not exist or is not a git repository
- **THEN** the service responds `422` with a clear error and starts nothing

#### Scenario: Workspace outside allowed roots is rejected
- **WHEN** roots are configured and a client posts a workspace outside all of them
- **THEN** the service responds `422` with a clear error and starts nothing

#### Scenario: Busy workspace is rejected
- **WHEN** a client submits a task for a workspace that already has an active run
- **THEN** the service responds `409` and leaves the active run untouched

## ADDED Requirements

### Requirement: Persist the submit request with the run
The system SHALL store the original submit parameters on the run record so retry can resubmit them exactly, migrating existing databases without data loss.

#### Scenario: Retry reads stored parameters
- **WHEN** a client retries a run recorded before this change
- **THEN** the service either uses the migrated record or responds with a clear message if parameters are absent
