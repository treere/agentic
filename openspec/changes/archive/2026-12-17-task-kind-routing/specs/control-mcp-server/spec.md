## ADDED Requirements

### Requirement: MCP submit accepts a task kind override
The `run_submit` tool SHALL accept an optional `task_kind` argument with the same values and default as the HTTP field.

#### Scenario: MCP client forces a kind
- **WHEN** an MCP client submits with `task_kind = "refactor"`
- **THEN** the run routes steps as refactor regardless of planner output
