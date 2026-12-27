## ADDED Requirements

### Requirement: Throttled progress events during long steps
When a sink is bound, tool-event streaming SHALL emit a `progress` event (tool-call count, elapsed ms) at most every ~10 tool events during a step, so long executions show liveness without flooding the store.

#### Scenario: Long coder step stays visible
- **WHEN** a coder performs dozens of tool calls
- **THEN** subscribers see periodic progress events between tool_call events
