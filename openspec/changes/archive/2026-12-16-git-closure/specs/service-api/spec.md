## ADDED Requirements

### Requirement: Submit options for publication and isolation
The system SHALL accept optional `open_pr` and `worktree` booleans on run submission (default false), persist them with the run request, and expose `pr_url` in run records when a PR was created.

#### Scenario: Client requests a PR
- **WHEN** a client submits with push enabled and `open_pr=true`
- **THEN** the resulting run record carries the PR URL when creation succeeded

#### Scenario: Client requests worktree isolation
- **WHEN** a client submits with `worktree=true`
- **THEN** the run executes in its own worktree and concurrent submits to the same repo are not lock-blocked
