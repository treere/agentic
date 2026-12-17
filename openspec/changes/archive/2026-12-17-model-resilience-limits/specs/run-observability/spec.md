## ADDED Requirements

### Requirement: Model calls carry hard usage limits
Every model call SHALL carry a total-token limit derived from the run's max_tokens (when set) and a tool-calls limit guardrail. Breaches SHALL fail the step visibly instead of completing silently over budget.

#### Scenario: Single call exceeds budget
- **WHEN** one model call would exceed the run's token budget
- **THEN** the call is cut by the framework limit and the step fails with feedback
