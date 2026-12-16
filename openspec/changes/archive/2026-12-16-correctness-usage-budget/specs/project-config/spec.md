## MODIFIED Requirements

### Requirement: Declare the pipeline inside the project
The system SHALL look for project configuration in the workspace root — a `.devswarm/` directory first, then a `devswarm.toml` file — and use it as that project's pipeline and agent configuration when no explicit `--config` is given. The workspace `.env` (precedence: explicit env file > workspace `.env` > cwd `.env`, real process env always wins per-key) SHALL be applied scoped to that run only and restored afterwards, never leaking into other runs of the same service process.

#### Scenario: Project file drives the run
- **WHEN** a workspace contains a valid `devswarm.toml` and no explicit config is provided
- **THEN** the run executes that project's pipeline and agents

#### Scenario: Project directory takes precedence over the file
- **WHEN** a workspace contains both `.devswarm/pipeline.toml` and `devswarm.toml` and no explicit config is given
- **THEN** the run executes the directory's pipeline

#### Scenario: No project file falls back to default
- **WHEN** a workspace contains no `.devswarm/` and no `devswarm.toml` and no explicit config is provided
- **THEN** the run executes the built-in default pipeline, exactly as before

#### Scenario: Broken project file fails fast
- **WHEN** the workspace `.devswarm/pipeline.toml` or `devswarm.toml` is unparseable or invalid
- **THEN** the submit fails before anything runs, naming the file path and the reason (CLI exit non-zero / HTTP 422), never silently falling back

#### Scenario: Two projects keep separate env values
- **WHEN** two sequential submits in one service process target workspaces whose `.env` files define the same key differently
- **THEN** each run observes its own workspace value and the process env is unchanged afterwards
