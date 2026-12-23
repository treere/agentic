## ADDED Requirements

### Requirement: CLI queue listing
`dev-swarm queue` SHALL list queued runs (position, workspace, age) from a service or a `--db` store, without starting anything.

#### Scenario: Terminal queue check
- **WHEN** an operator runs the queue command while tasks wait
- **THEN** entries print in FIFO order with positions
