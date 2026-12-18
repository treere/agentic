## ADDED Requirements

### Requirement: Submit accepts pipeline_name
`POST /runs` SHALL accept optional `pipeline_name`, validated as a slug and stored with the submit parameters so retries resolve the same named pipeline. Invalid names SHALL be rejected with 422.

#### Scenario: Named submit over HTTP
- **WHEN** a client submits with `pipeline_name = "review-only"`
- **THEN** the run executes that pipeline file and records source `named:<path>`
