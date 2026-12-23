## ADDED Requirements

### Requirement: Submit accepts pipeline_name
`POST /runs` SHALL accept optional `pipeline_name`, validated as a slug and stored with the submit parameters so retries resolve the same named pipeline. Invalid names SHALL be rejected with 422.

#### Scenario: Named submit over HTTP
- **WHEN** a client submits with `pipeline_name = "review-only"`
- **THEN** the run executes that pipeline file and records source `named:<path>`

### Requirement: Project payloads list available named pipelines
Project summaries SHALL include `pipelines`: the sorted names of named pipeline files discoverable in that workspace (`.devswarm/pipelines/*.toml` stems and root `<name>.pipeline.toml` stems), so clients can populate a picker without extra requests.

#### Scenario: Dashboard picker data
- **WHEN** a client fetches `GET /projects` for a repo with `.devswarm/pipelines/bugfix.toml`
- **THEN** that project's entry lists `"bugfix"` in `pipelines`
