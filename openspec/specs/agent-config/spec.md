# agent-config Specification

## Purpose
TBD - created by archiving change configurable-pipeline. Update Purpose after archive.
## Requirements
### Requirement: Define agents declaratively
The system SHALL load agent definitions from a TOML config file, each with a unique name, a purpose statement, a personality (system prompt), an optional model override, and a tool allowlist chosen from a fixed vocabulary (`read`, `write`, `command`, `git_read`, `git_write`).

#### Scenario: Valid agent file loads
- **WHEN** an operator provides a config with well-formed agent definitions
- **THEN** the system instantiates each agent with its purpose, personality, model, and restricted tool set

#### Scenario: Unknown tool is rejected
- **WHEN** an agent definition lists a tool outside the fixed vocabulary
- **THEN** config loading fails with an error naming the agent and the unknown tool, before any workspace is touched

#### Scenario: Duplicate agent name is rejected
- **WHEN** two agent definitions share the same name
- **THEN** config loading fails with an error naming the duplicated name

### Requirement: Validate configs without running
The system SHALL provide a `validate-config` CLI command that checks a config file and reports all problems without touching any workspace.

#### Scenario: Operator checks a bad config
- **WHEN** a user runs validate-config on a file with an unknown agent reference or tool
- **THEN** the command exits non-zero and prints each problem with its location

