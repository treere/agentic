## ADDED Requirements

### Requirement: Opt-in coder write tools with in-loop checks
When `[project] coder_write_tools = true`, the coder SHALL additionally receive a bounded `write_file` native tool (escape-safe, `.git`-rejecting, size-capped) and may use `run_check` (when configured) after writing, all within one model call. When the setting is off (default), writes SHALL remain structured output applied atomically by the harness.

#### Scenario: Incremental fix loop
- **WHEN** coder_write_tools is on and the coder writes a file then runs the check
- **THEN** a failing check is visible to the model in the same call and it can correct the file before returning

#### Scenario: Default unchanged
- **WHEN** coder_write_tools is off
- **THEN** the coder receives no write tool and edits land via the atomic structured path

### Requirement: Changed files derive from disk in write-tool mode
In write-tool mode the reported `changed_files` SHALL be derived from git status after the call (unioned with any structured edits returned), so review and diff surfaces reflect exactly what was written.

#### Scenario: Partial progress survives a failed attempt
- **WHEN** a coder call writes two files then the step fails later
- **THEN** the written files remain in the working tree for the retry attempt
