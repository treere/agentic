## ADDED Requirements

### Requirement: StepDef when field
Step definitions SHALL accept `when` (string, default empty = always run). The expression SHALL be validated at load: only `kind` comparisons against the task-kind taxonomy, composed with `and`/`or`/`not`, are accepted.

#### Scenario: Malformed expression rejected
- **WHEN** a pipeline declares `when = "kind === bugfix"` or references unknown names
- **THEN** config loading fails with the step name and reason
