## MODIFIED Requirements

### Requirement: Submit options for publication and isolation
The system SHALL accept optional `open_pr` and `worktree` booleans and an optional `base_branch` string on run submission (defaults: false/false/""), persist them with the run request, expose `pr_url` in run records when a PR was created, and include `worktree_supported`, `worktree_default`, and `base_branch` in project summaries.

#### Scenario: Client requests a PR
- **WHEN** a client submits with push enabled and `open_pr=true`
- **THEN** the resulting run record carries the PR URL when creation succeeded

#### Scenario: Client requests worktree isolation
- **WHEN** a client submits with `worktree=true`
- **THEN** the run executes in its own worktree and concurrent submits to the same repo are not lock-blocked

#### Scenario: Client names a base branch
- **WHEN** a client submits with `base_branch` set to an existing local branch
- **THEN** the run starts from that branch instead of the checked-out HEAD

#### Scenario: Unknown base branch
- **WHEN** a client submits with a `base_branch` that does not exist locally
- **THEN** the service responds 422 and starts nothing
