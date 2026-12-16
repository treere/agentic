## MODIFIED Requirements

### Requirement: Git operations are workspace-bound and policy-guarded
The system SHALL provide git tools (status, diff, branch, commit, push) that operate on the target repository and enforce integration policy.

#### Scenario: Direct push to default branch is refused
- **WHEN** an integration step attempts to push to the repository default branch (`main` or `master`)
- **THEN** the git tool refuses the push and returns a policy error

#### Scenario: Commit is created on a task branch
- **WHEN** integration commits an approved change
- **THEN** the commit is created on a task-named branch (not the default branch) with a structured message referencing the run/task

## ADDED Requirements

### Requirement: Worktree and PR operations
The system SHALL provide git tools to create/remove a per-run worktree on a named branch and to open a pull request from a task branch via `gh`/`glab` when available, always workspace-bound and never targeting the default branch.

#### Scenario: Worktree lifecycle
- **WHEN** tooling creates a worktree for a run
- **THEN** the checkout sits on the task branch and removal leaves the branch and its commits intact

#### Scenario: PR creation refusal cases
- **WHEN** PR creation is requested without a remote or available CLI
- **THEN** the tool reports what is missing instead of failing the commit
