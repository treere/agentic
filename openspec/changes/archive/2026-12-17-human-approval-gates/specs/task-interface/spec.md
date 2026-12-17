## ADDED Requirements

### Requirement: Foreground CLI runs prompt at gates
`dev-swarm run` SHALL prompt on stdin when a gate is reached (approve/reject), unless `--skip-approvals` is given, in which case gates auto-approve.

#### Scenario: Operator approves at the terminal
- **WHEN** a foreground run reaches a gate and the operator answers approve
- **THEN** the gated step proceeds in the same invocation

### Requirement: Approve a service run from the CLI
The system SHALL provide `dev-swarm approve <run_id>` (with a reject option) against a running service, honouring `DEV_SWARM_TOKEN` like other client commands.

#### Scenario: Approve from another terminal
- **WHEN** an operator runs the approve command for a waiting run
- **THEN** that run's gate resolves with the chosen decision
