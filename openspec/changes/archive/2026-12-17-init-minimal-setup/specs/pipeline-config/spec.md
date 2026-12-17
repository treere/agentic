## ADDED Requirements

### Requirement: Unknown-agent validation exempts role names
Config validation SHALL accept step agent references that name a known role (implicit default) and SHALL still reject references to undefined non-role agent names at load.

#### Scenario: Non-role typo still rejected
- **WHEN** a step uses `agent.planer` (not a role, not defined)
- **THEN** config loading fails naming the unknown agent
