## ADDED Requirements

### Requirement: CLI task kind flags
`dev-swarm run` and `dev-swarm submit` SHALL accept `--task-kind` with the same values as the service field (`auto` default).

#### Scenario: Force routing from the terminal
- **WHEN** an operator runs with `--task-kind bugfix`
- **THEN** the run's routing uses bugfix even if classified otherwise
