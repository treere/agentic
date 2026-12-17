## ADDED Requirements

### Requirement: Init scaffolds a minimal setup in the current directory by default
The `init` command SHALL target the current directory when `--dir` is omitted, and SHALL write a minimal `.devswarm/pipeline.toml` (standard steps, tester argv, done_when, guidance comments) without prompt or skill files. `--full` SHALL reproduce the previous verbose scaffold. Existing overwrite refusals (`--force` required) and workspace validation SHALL be unchanged.

#### Scenario: Fresh repo onboarding
- **WHEN** an operator runs `dev-swarm init` inside a git repository with no config
- **THEN** a minimal valid `.devswarm/pipeline.toml` appears and no other files are created

#### Scenario: Refuses to clobber
- **WHEN** init runs where `.devswarm/` or `devswarm.toml` already exists without `--force`
- **THEN** it exits non-zero and leaves the existing config untouched

#### Scenario: Verbose scaffold on request
- **WHEN** an operator runs `dev-swarm init --full`
- **THEN** the previous full scaffold (pipeline copy, agent prompt files, example skill) is produced
