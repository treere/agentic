## MODIFIED Requirements

### Requirement: Attempt history survives across retries
The system SHALL preserve structured attempt records and command outputs across retry jumps (not reset per attempt) and rebuild briefs per attempt within budget. The project memory digest is built once at submit and carried unchanged for the whole run.

#### Scenario: Third retry still sees the first failure pattern
- **WHEN** two consecutive attempts fail differently
- **THEN** the third coder brief still contains both failures (within budget), newest first

#### Scenario: Digest does not change mid-run
- **WHEN** another run completes on a different project during a run
- **THEN** this run's briefs keep the digest captured at its submit
