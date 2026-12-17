## ADDED Requirements

### Requirement: Tool results are secret-redacted before reaching the model
Read-tool outputs SHALL pass through the platform redaction (secret patterns and exact registered values) before being returned to the model.

#### Scenario: Reading a file containing a credential
- **WHEN** read_file opens a file containing a registered secret value
- **THEN** the tool result shows the redacted placeholder instead of the value
