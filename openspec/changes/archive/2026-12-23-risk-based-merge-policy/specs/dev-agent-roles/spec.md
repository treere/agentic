## ADDED Requirements

### Requirement: Reviewer verdict carries assessed risk
The reviewer output SHALL include `risk`, `risk_reason`, and `risk_signals`; the final risk SHALL be at least the deterministic floor for the diff.

#### Scenario: Model optimism bounded by floor
- **WHEN** the model rates a lockfile-changing diff low
- **THEN** the verdict risk is at least medium citing the lockfile signal
