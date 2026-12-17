## ADDED Requirements

### Requirement: Agents can record project memory through a native tool
When a memory store is bound to the run, planner/coder agents SHALL receive a `remember(content, tags?)` tool that persists a bounded entry scoped to the workspace, tagged with the source run. Without a store, the tool SHALL NOT be attached.

#### Scenario: Coder records a gotcha
- **WHEN** a coder calls remember during a run with content about a repo convention
- **THEN** the entry is stored under that workspace with the run id as source

#### Scenario: No store, no tool
- **WHEN** a run executes without a memory store bound
- **THEN** the agent's toolset contains no remember tool
