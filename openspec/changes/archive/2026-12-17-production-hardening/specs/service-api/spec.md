## ADDED Requirements

### Requirement: Health endpoint
The service SHALL expose `GET /health` returning status, version, and active-run count without requiring the API token.

#### Scenario: Supervisor probes liveness
- **WHEN** a supervisor calls /health
- **THEN** it receives 200 with the service state and no run data

### Requirement: Daily token budget gates submission
When `DEV_SWARM_DAILY_TOKEN_BUDGET` is set (> 0), submits SHALL be rejected before starting when the workspace's recorded token usage for today already meets or exceeds the budget.

#### Scenario: Over-budget workspace
- **WHEN** today's usage for the workspace is at the cap and a new run is submitted
- **THEN** submission fails with a budget error and no run is created
