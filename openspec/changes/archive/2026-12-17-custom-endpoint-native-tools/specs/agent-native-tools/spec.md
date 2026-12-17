## ADDED Requirements

### Requirement: Custom endpoints probe native tool support once, then degrade permanently
For a custom model with read tools attached in `auto` mode, the system SHALL attempt the structured+tools call; on a compatibility-class failure (unsupported feature or gateway 4xx) it SHALL complete the same call via the text+parse path and SHALL NOT attempt tools for that model again in this process. Transient failures SHALL degrade for that call only without being remembered.

#### Scenario: Gateway rejects tool definitions
- **WHEN** the first tool-enabled call to a custom gateway fails with an unsupported-feature error
- **THEN** the step still completes via the text path, and later calls to that model skip the probe

#### Scenario: Transient network error does not poison the cache
- **WHEN** a tool-enabled call fails with a connection error
- **THEN** that call completes via the text path, but the next call probes tools again

### Requirement: Cancel and misconfiguration never degrade
`RunCancelled` and `ModelConfigError` SHALL propagate in every native_tools mode and SHALL NOT be recorded as tool-unsupported.

#### Scenario: Operator cancels during the probe call
- **WHEN** cancel fires during a tool-enabled custom call
- **THEN** the cancellation propagates and no text-path retry is attempted

### Requirement: Forced mode fails loudly
With `native_tools = "on"`, a failed tool-enabled call SHALL propagate as a step failure instead of degrading to the text path.

#### Scenario: Forced tools on an incapable gateway
- **WHEN** a custom gateway rejects tool definitions and the agent forces `on`
- **THEN** the step fails with the underlying error visible
