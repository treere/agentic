# agent-native-tools Specification

## Purpose
TBD - created by archiving change coder-tools-and-history. Update Purpose after archive.
## Requirements
### Requirement: Planner and coder models can read the workspace natively
When a model is configured and the agent's tools include `read`, the agent SHALL receive bounded read-only tools (`read_file`, `list_files`, `grep`) resolved inside the workspace. Writes SHALL remain structured output applied by the harness; no native write tool SHALL be exposed.

#### Scenario: Coder inspects a file before patching
- **WHEN** a coder with a model and `read` tool runs in a repo
- **THEN** it can read file contents via tools before returning its edits

#### Scenario: Read tool cannot escape the workspace
- **WHEN** a read tool is asked for a path outside the workspace
- **THEN** the call fails without returning outside content

### Requirement: Agent conversations continue across attempts within a run
Within one run, calls to the same agent SHALL continue that agent's message history, so retries see the agent's own prior outputs and tool results.

#### Scenario: Coder retry sees its previous attempt
- **WHEN** a coder step fails and the pipeline retries it
- **THEN** the next coder call's history includes its previous output

### Requirement: Model calls accept the run cancellation token
Model calls made for a run SHALL be cancellable via the run's cancel signal while in flight.

#### Scenario: Cancel during a long model call
- **WHEN** the operator cancels while a planner/coder model call is running
- **THEN** the call aborts promptly and the run resolves CANCELLED without heuristic fallback writes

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

