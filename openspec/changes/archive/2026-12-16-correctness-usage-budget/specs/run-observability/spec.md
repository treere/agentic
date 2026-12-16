## MODIFIED Requirements

### Requirement: Structured run events and logs
The system SHALL record structured events for state transitions, agent verdicts, and final run outcome.

#### Scenario: State transition is logged
- **WHEN** the orchestrator moves between phases
- **THEN** an event is emitted containing run id, from/to phase, and timestamp

#### Scenario: Agent step records model and duration
- **WHEN** an agent step completes
- **THEN** its event includes the effective model (or `heuristic`), wall-clock duration, and token usage when the provider reports it

#### Scenario: Final result is inspectable
- **WHEN** a run finishes (DONE or FAILED)
- **THEN** the run record includes outcome, phase history, iteration count, `finished_at` stamped at exit (so durations are real), and references to produced artifacts (branch/commit, test report)

#### Scenario: Events are persisted to the run store
- **WHEN** any run event is emitted for a service-managed run
- **THEN** the event is appended to the queryable run store in addition to traces/logs, so it can be replayed and streamed later
