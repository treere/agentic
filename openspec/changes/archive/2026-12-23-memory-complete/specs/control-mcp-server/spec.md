## ADDED Requirements

### Requirement: Delete memory entries over MCP
The `memory_delete` tool SHALL delete one entry scoped to the resolved project/workspace, erroring on unknown project or entry.

#### Scenario: MCP client prunes a bad memory
- **WHEN** a client deletes an entry by id for the right project
- **THEN** later memory_list calls no longer include it
