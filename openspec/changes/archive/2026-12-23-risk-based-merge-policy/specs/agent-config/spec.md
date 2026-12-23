## ADDED Requirements

### Requirement: Integrator merge eligibility inputs
The integrator SHALL receive the run's assessed risk and the project auto-merge threshold/base branch via its context, and SHALL treat unknown risk as ineligible.

#### Scenario: Unknown risk never merges
- **WHEN** integrate runs without a preceding review (risk unknown) and auto_merge_below is set
- **THEN** no merge occurs and the task branch is left as today
