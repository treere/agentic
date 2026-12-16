# git-closure Specification

## Purpose
TBD - created by archiving change git-closure. Update Purpose after archive.
## Requirements
### Requirement: Open a pull request at integrate time
The system SHALL, when push is enabled and `open_pr` is set, push the task branch and create a PR via the `gh` (preferred) or `glab` CLI if available with a configured remote, recording the resulting `pr_url` on the run; failures SHALL warn without invalidating the commit.

#### Scenario: PR created for a verified run
- **WHEN** integration commits on a task branch with PR enabled and the CLI is present
- **THEN** the run record shows the PR URL alongside branch/commit

#### Scenario: PR tooling unavailable
- **WHEN** `gh`/`glab` or the remote is missing
- **THEN** the run still completes DONE with a warning and no PR URL

### Requirement: Clean up stale agent branches
The system SHALL provide `dev-swarm cleanup-branches --dir REPO` listing local `agent/*` branches merged into the default branch (preview by default) and deleting them only with `--yes`.

#### Scenario: Operator previews cleanup
- **WHEN** the command runs without `--yes`
- **THEN** merged agent branches are listed and nothing is deleted

### Requirement: Isolate parallel runs in git worktrees
The system SHALL, when a run is submitted with `worktree=true`, execute it in a per-run `git worktree` on its task branch and remove the worktree afterwards (commits persist), allowing concurrent runs on the same repository.

#### Scenario: Two worktree runs overlap
- **WHEN** two worktree runs target the same repo concurrently
- **THEN** both proceed without lock contention and each lands on its own branch

#### Scenario: Worktree removal failure
- **WHEN** the worktree cannot be removed after a run
- **THEN** the run outcome is unchanged and a warning names the leftover path

