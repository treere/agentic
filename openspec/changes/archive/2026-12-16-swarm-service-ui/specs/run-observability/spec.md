## MODIFIED Requirements

### Requirement: Structured run events and logs
The system SHALL record structured events for state transitions, agent verdicts, and final run outcome.

#### Scenario: State transition is logged
- **WHEN** the orchestrator moves between phases
- **THEN** an event is emitted containing run id, from/to phase, and timestamp

#### Scenario: Final result is inspectable
- **WHEN** a run finishes (DONE or FAILED)
- **THEN** the run record includes outcome, phase history, iteration count, and references to produced artifacts (branch/commit, test report)

#### Scenario: Events are persisted to the run store
- **WHEN** any run event is emitted for a service-managed run
- **THEN** the event is appended to the queryable run store in addition to traces/logs, so it can be replayed and streamed later

## ADDED Requirements

### Requirement: Bound the stored event tail
The system SHALL cap the number of stored events per run and report truncation.

#### Scenario: High-volume run exceeds the cap
- **WHEN** a run emits more events than the configured per-run limit
- **THEN** the store keeps the most recent events and marks the record as truncated
