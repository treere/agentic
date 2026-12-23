## ADDED Requirements

### Requirement: MCP queue listing and queued cancel
The MCP server SHALL provide `queue_list`, and run cancellation SHALL handle queued runs (removal) distinctly from running ones.

#### Scenario: MCP client manages the queue
- **WHEN** a client lists the queue and cancels a queued entry
- **THEN** positions update and the cancelled entry never executes

### Requirement: Manage queued runs over MCP
The MCP server SHALL provide `queue_update` (partial parameter edit, queued-only) and `queue_promote` (move to head of its workspace queue) tools, alongside `queue_list` and queued-aware cancellation.

#### Scenario: MCP client reprioritizes
- **WHEN** a client promotes a queued run
- **THEN** that run is next for its workspace while other workspaces are unaffected
