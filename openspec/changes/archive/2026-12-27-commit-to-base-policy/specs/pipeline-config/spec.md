## ADDED Requirements

### Requirement: commit_to_base project setting
`[project]` SHALL accept `commit_to_base` (bool, default false). Effective worktree resolution SHALL reject worktree use when the policy is on.

#### Scenario: Worktree request under direct-commit policy
- **WHEN** a run requests a worktree in a commit_to_base project
- **THEN** resolution fails naming the conflict and no run starts
