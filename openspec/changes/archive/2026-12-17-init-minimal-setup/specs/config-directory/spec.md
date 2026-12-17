## ADDED Requirements

### Requirement: Minimal directory layout is a single pipeline file
A minimal `.devswarm/` setup SHALL consist of `pipeline.toml` alone; prompt files (`agents/*.md`) and skill packs remain supported when a project adds them.

#### Scenario: Minimal setup validates and runs
- **WHEN** only `.devswarm/pipeline.toml` (minimal scaffold) exists in a repo
- **THEN** config discovery loads it and a run executes the standard steps
