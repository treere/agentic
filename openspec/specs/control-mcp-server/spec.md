# control-mcp-server Specification

## Purpose
TBD - created by archiving change human-approval-gates. Update Purpose after archive.
## Requirements
### Requirement: Approve a waiting run over MCP
The MCP control server SHALL provide a `run_approve` tool (run_id, decision) resolving a pending gate, erroring when the run is unknown or not waiting.

#### Scenario: MCP client approves a gated run
- **WHEN** an MCP client calls the approve tool for a waiting run
- **THEN** the gated step proceeds and the decision is visible in run events

