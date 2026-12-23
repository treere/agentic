## ADDED Requirements

### Requirement: Tool activity streams as run events when a sink is bound
When an event sink is registered, function tool calls and results during model calls SHALL be emitted as `tool_call`/`tool_result` events with tool name, call id, and redacted previews. Without a sink, no streaming capability SHALL be attached.

#### Scenario: Coder reads files during a long call
- **WHEN** a coder with read tools runs under the service
- **THEN** subscribers see tool_call events before the step completes

#### Scenario: Plain CLI run unchanged
- **WHEN** no sink is registered
- **THEN** no event-stream capability is attached to the agent
