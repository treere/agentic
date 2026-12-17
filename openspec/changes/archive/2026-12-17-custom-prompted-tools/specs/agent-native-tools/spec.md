## ADDED Requirements

### Requirement: Custom endpoints degrade through prompted-output tools
For custom models with read toolsets in auto mode, a structured-output compatibility failure SHALL retry the same call with PromptedOutput and the same toolsets attached, remembering the structured stage as unsupported for that model. A prompted-stage compatibility failure SHALL fall back to the text-only path and remember the model as tool-unsupported.

#### Scenario: Gateway rejects named tool_choice but accepts tool calls
- **WHEN** the structured attempt fails with a 400 on tool_choice
- **THEN** the same call completes via prompted output with read tools active, and later calls skip the structured stage

#### Scenario: Gateway rejects tools entirely
- **WHEN** the prompted attempt also fails compatibility checks
- **THEN** the call completes via the text-only path and tools are not attempted again for that model
