## ADDED Requirements

### Requirement: CLI pipeline selection flag
`dev-swarm run` and `dev-swarm submit` SHALL accept `--pipeline NAME` selecting a named pipeline file in the target workspace.

#### Scenario: Run the bugfix pipeline from the terminal
- **WHEN** an operator runs with `--pipeline bugfix`
- **THEN** the bugfix pipeline file is resolved and used for the run
