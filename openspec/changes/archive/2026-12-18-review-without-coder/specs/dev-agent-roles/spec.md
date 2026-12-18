## ADDED Requirements

### Requirement: Reviewer can run without a preceding coder step
When a reviewer step is reached with a plan and test report but no coder-produced change, the system SHALL synthesize the change under review from the workspace (git status paths union current-branch diff files) and proceed. Missing plan or test report SHALL still fail the step.

#### Scenario: Review-only pipeline on a committed branch
- **WHEN** a pipeline checks out a branch, runs tests, then reaches the reviewer with no coder step
- **THEN** the reviewer runs against the branch's changed files and can approve or reject

#### Scenario: Missing plan still fails
- **WHEN** a reviewer step is reached without any planner step
- **THEN** the step fails as before (nothing to review yet)
