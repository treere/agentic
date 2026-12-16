## MODIFIED Requirements

### Requirement: Isolate parallel runs in git worktrees
The system SHALL, when a run is submitted with `worktree=true`, execute it in a per-run `git worktree` on its task branch and remove the worktree afterwards (commits persist), allowing concurrent runs on the same repository.

#### Scenario: Two worktree runs overlap
- **WHEN** two worktree runs target the same repo concurrently
- **THEN** both proceed without lock contention and each lands on its own branch

#### Scenario: Worktree removal failure
- **WHEN** the worktree cannot be removed after a run
- **THEN** the run outcome is unchanged and a warning names the leftover path

#### Scenario: Project-level worktree configuration wins
- **WHEN** the project pipeline declares worktree support/default
- **THEN** effective worktree use follows the project configuration (see project-config), and requesting a worktree on a project that forbids it is rejected

#### Scenario: Worktree starts from the named base branch
- **WHEN** a worktree run names a base branch (submit or project default)
- **THEN** its worktree is created from that branch's tip on a fresh task branch automatically

#### Scenario: In-place run switches to the named base branch only when clean
- **WHEN** a non-worktree run names a base branch and the tree is clean
- **THEN** the base branch is checked out before the first step; with uncommitted changes the run instead fails before any step executes
