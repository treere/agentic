## MODIFIED Requirements

### Requirement: Scoped command execution
The system SHALL run shell/test commands with the working directory set to the workspace root and SHALL enforce a configurable timeout.

#### Scenario: Tester runs its step's verification command
- **WHEN** the tester runs with a step declaring `argv`
- **THEN** the command executes in the workspace root and the tool returns exit code, stdout, and stderr (bounded)

#### Scenario: Tester step without commands is incomplete
- **WHEN** the tester runs with a step declaring no `argv`
- **THEN** it reports incomplete with a message directing the operator to declare verification in the pipeline TOML, and the run cannot go DONE

#### Scenario: Command timeout is enforced
- **WHEN** a command exceeds the configured timeout
- **THEN** the tool terminates the command and reports a timeout failure
