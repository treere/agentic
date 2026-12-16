## MODIFIED Requirements

### Requirement: Agents receive structured context briefs
The system SHALL provide the coder with a structured brief (plan, latest review verdict, latest test output, recent command outputs, prior failures, and the project memory digest when present) and the reviewer with diff, report, and recent command outputs, instead of a single feedback string. Planner input additionally includes the project memory digest when present.

#### Scenario: Coder retry includes full verdict and output
- **WHEN** a run returns to implementation after a failed test or rejected review
- **THEN** the coder receives the failure details, the complete verdict or output tail, and prior diff context so it can address the reported issues

#### Scenario: Planner sees recent project history
- **WHEN** a planner step runs for a workspace with prior terminal runs
- **THEN** its prompt includes the bounded history digest before proposing a plan
