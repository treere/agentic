## ADDED Requirements

### Requirement: Configure worktree support per project
The system SHALL support an optional `[project]` section in the pipeline config with `worktree_supported` (default true), `worktree_default` (default false), and `base_branch` (default "" meaning current HEAD). Effective worktree use is the explicit submit request OR the project default, refused when unsupported; `worktree_default=true` with `worktree_supported=false` and invalid branch names are config errors at load time.

#### Scenario: Project forbids worktrees
- **WHEN** a project declares `worktree_supported = false` and a run requests a worktree
- **THEN** the submit fails fast with a clear error naming the project setting

#### Scenario: Project defaults to worktrees
- **WHEN** a project declares `worktree_default = true` and a run does not request one
- **THEN** the run executes in a per-run worktree anyway

#### Scenario: Project declares a default base branch
- **WHEN** a project declares `base_branch = "main"` and a run does not name one
- **THEN** the run starts from `main` instead of the currently checked-out branch

#### Scenario: Contradictory project config
- **WHEN** `worktree_default = true` appears with `worktree_supported = false`
- **THEN** config loading fails naming the contradictory settings
