## ADDED Requirements

### Requirement: Attempt history survives across retries
The system SHALL preserve structured attempt records and command outputs across retry jumps (not reset per attempt) and rebuild briefs per attempt within budget.

#### Scenario: Third retry still sees the first failure pattern
- **WHEN** two consecutive attempts fail differently
- **THEN** the third coder brief still contains both failures (within budget), newest first
