## ADDED Requirements

### Requirement: Per-agent native tool mode
Agent definitions SHALL accept `native_tools` (`auto` default, `on`, `off`) controlling native tool attempts on custom endpoints. Invalid values SHALL be rejected at config load.

#### Scenario: Operator disables probing
- **WHEN** an agent sets `native_tools = "off"`
- **THEN** its custom-endpoint calls never attempt toolsets
