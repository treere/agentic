## ADDED Requirements

### Requirement: Shared context pack per run
The run context SHALL carry one bounded context pack (file tree plus planner-declared files_to_touch contents, capped and redacted), built once and consumed by planner prompt, coder brief, and reviewer prompt.

#### Scenario: Pack built after planning
- **WHEN** the planner declares files_to_touch
- **THEN** later roles receive those contents from the pack without re-reading the files
