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

