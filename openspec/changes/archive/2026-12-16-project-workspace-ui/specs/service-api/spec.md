## ADDED Requirements

### Requirement: Discover projects over HTTP
The system SHALL expose `GET /projects` returning project summaries merged from git repositories under the configured allowed roots (bounded scan) and distinct workspaces in run history, each with a stable path-hash id, config presence/source, run count, last outcome/time, and active flag.

#### Scenario: Client lists projects
- **WHEN** a client calls `GET /projects`
- **THEN** it receives summaries sorted by last activity, including repositories with zero runs

#### Scenario: No roots configured
- **WHEN** the service runs without `--allowed-root`
- **THEN** discovery falls back to history-derived projects only

### Requirement: Filter runs by workspace
The system SHALL accept an optional `workspace` query parameter on `GET /runs` and on the runs live feed, restricting results to that workspace.

#### Scenario: Client scopes the list to one project
- **WHEN** a client calls `GET /runs?workspace=<abs-path>`
- **THEN** only runs for that workspace are returned/streamed
