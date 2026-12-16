## MODIFIED Requirements

### Requirement: Enforce a definition of done
The system SHALL mark a run complete only when a plan exists, code changes are applied, configured verification passes, the reviewer approves, and integration (commit on a task branch) succeeds.

#### Scenario: Missing verification prevents completion
- **WHEN** no verification is declared in the pipeline (tester step without `argv` and no `verify = true` command step passing)
- **THEN** the run SHALL NOT be marked `DONE` and the result reports verification as incomplete with guidance to declare it in the pipeline TOML
