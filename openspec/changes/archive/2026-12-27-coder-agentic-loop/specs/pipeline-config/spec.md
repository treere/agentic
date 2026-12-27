## ADDED Requirements

### Requirement: coder_write_tools project setting
`[project]` SHALL accept `coder_write_tools` (bool, default false) and `coder_check` (argv list, default empty). `coder_check` without write tools still exposes `run_check` on the pre-edit tree.

#### Scenario: Check-only configuration
- **WHEN** only `coder_check` is set
- **THEN** the coder can run the check tool but writes still land via structured edits
