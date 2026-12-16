# project-config Specification

## Purpose
TBD - created by archiving change project-config. Update Purpose after archive.
## Requirements
### Requirement: Declare the pipeline inside the project
The system SHALL look for a `devswarm.toml` file in the workspace root and use it as that project's pipeline and agent configuration when no explicit `--config` is given.

#### Scenario: Project file drives the run
- **WHEN** a workspace contains a valid `devswarm.toml` and no explicit config is provided
- **THEN** the run executes that project's pipeline and agents

#### Scenario: No project file falls back to default
- **WHEN** a workspace contains no `devswarm.toml` and no explicit config is provided
- **THEN** the run executes the built-in default pipeline, exactly as before

#### Scenario: Broken project file fails fast
- **WHEN** the workspace `devswarm.toml` is unparseable or invalid
- **THEN** the submit fails before anything runs, naming the file path and the reason (CLI exit non-zero / HTTP 422), never silently falling back

### Requirement: Scaffold a project config with init
The system SHALL provide `dev-swarm init --dir REPO` writing a commented starter `devswarm.toml` (mirroring the default pipeline), refusing to overwrite an existing file unless `--force` is given.

#### Scenario: Init creates the starter file
- **WHEN** a user runs init on a workspace without `devswarm.toml`
- **THEN** the file is created and validate-config passes on it

#### Scenario: Init refuses to overwrite
- **WHEN** a user runs init on a workspace that already has `devswarm.toml` without `--force`
- **THEN** the command exits non-zero and the existing file is untouched

### Requirement: Resolve per submit and record the source
The system SHALL resolve the pipeline at submit time (explicit flag, else project file, else default), snapshot it for the run, and record the source (`explicit:<path>`, `project:<path>`, `default`) on the run record visible via the API and UI.

#### Scenario: One service serves two configured projects
- **WHEN** two submits target workspaces with different `devswarm.toml` files
- **THEN** each run executes its own workspace's pipeline

#### Scenario: Run shows its config source
- **WHEN** a client inspects a run started from a project file
- **THEN** the record reports the project file as its pipeline source

