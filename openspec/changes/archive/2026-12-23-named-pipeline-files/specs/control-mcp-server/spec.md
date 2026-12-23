## ADDED Requirements

### Requirement: MCP submit accepts pipeline_name
The `run_submit` tool SHALL accept an optional `pipeline_name` argument with the same validation and resolution as the HTTP field.

#### Scenario: MCP client selects a workflow
- **WHEN** an MCP client submits with `pipeline_name = "review-only"`
- **THEN** the review-only pipeline runs and its source is recorded
