## ADDED Requirements

### Requirement: Launch the MCP control server from the CLI
The system SHALL provide a `mcp` subcommand (and a `dev-swarm-mcp` console script) accepting `--db`, repeatable `--allowed-root`, optional `--config`, and transport selection (`--transport stdio|http`, `--host`, `--port`), starting the control MCP server with those settings.

#### Scenario: Operator launches stdio server for a client
- **WHEN** an operator or MCP client runs the mcp command with an allowed root
- **THEN** the server starts on stdio ready for tool calls

#### Scenario: MCP dependency missing
- **WHEN** the `mcp` package is unavailable
- **THEN** the command exits non-zero with an install hint instead of a traceback
