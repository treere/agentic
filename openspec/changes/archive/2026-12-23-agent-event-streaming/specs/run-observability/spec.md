## ADDED Requirements

### Requirement: Streamed tool events persist like step events
`tool_call` and `tool_result` events SHALL be stored in the run event stream and replayed to late subscribers identically to other kinds.

#### Scenario: Late subscriber replays tool activity
- **WHEN** a client opens the event stream after tool calls happened
- **THEN** the replay includes the tool_call/tool_result events in order
