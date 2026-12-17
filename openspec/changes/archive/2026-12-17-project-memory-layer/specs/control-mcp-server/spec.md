## ADDED Requirements

### Requirement: Inspect project memory over MCP
The MCP control server SHALL provide a `memory_list` tool returning a workspace's memory entries (newest first, bounded), erroring for unknown projects. It SHALL NOT expose other workspaces' entries.

#### Scenario: Client reads memory
- **WHEN** an MCP client lists memory for a known project
- **THEN** it receives that project's entries only
