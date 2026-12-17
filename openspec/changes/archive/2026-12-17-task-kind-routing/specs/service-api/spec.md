## ADDED Requirements

### Requirement: Submit accepts a task kind override
`POST /runs` SHALL accept `task_kind` (`auto` default; one of the taxonomy kinds otherwise), stored in the run's submit parameters so retries preserve it. Invalid values SHALL be rejected with 422.

#### Scenario: Override survives retry
- **WHEN** a run submitted with `task_kind = "bugfix"` is retried
- **THEN** the retry also routes as bugfix regardless of planner output
