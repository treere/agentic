## ADDED Requirements

### Requirement: Named pipeline resolution
When a pipeline name is requested, resolution SHALL look for `.devswarm/pipelines/<name>.toml` then `<name>.pipeline.toml` at the workspace root, returning source `named:<path>`. Names not matching `[A-Za-z0-9_-]+` SHALL be rejected. Unknown names SHALL fail listing the searched locations. Precedence SHALL be explicit config > named pipeline > default discovery.

#### Scenario: Bugfix pipeline by name
- **WHEN** a run requests pipeline `bugfix` and `.devswarm/pipelines/bugfix.toml` exists
- **THEN** that file is used and the run source is `named:<path>`

#### Scenario: Unknown name fails clearly
- **WHEN** a run requests a name with no matching file
- **THEN** resolution fails listing the searched paths and no run starts

#### Scenario: Traversal rejected
- **WHEN** a name contains separators or dots
- **THEN** it is rejected before any file access
