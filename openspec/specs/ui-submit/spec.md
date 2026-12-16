# ui-submit Specification

## Purpose
TBD - created by archiving change ui-submit-and-diff. Update Purpose after archive.
## Requirements
### Requirement: Submit runs from the dashboard
The system SHALL provide a submit view (task, workspace directory, verify commands, model, max-iterations, push flag) that posts to `POST /runs` and navigates to the live run detail on success.

#### Scenario: User submits from the browser
- **WHEN** a user fills the form with a workspace inside the allowed roots and submits
- **THEN** the dashboard shows the new run detail and follows its live progress

#### Scenario: Server rejects the workspace
- **WHEN** the service responds 422 for a workspace outside the allowed roots
- **THEN** the dashboard displays the rejection reason without navigating away

### Requirement: Retry a finished run with identical parameters
The system SHALL offer a retry action on finished runs that resubmits the persisted original request as a new run.

#### Scenario: User retries a failed run
- **WHEN** a user triggers retry on a run with outcome FAILED
- **THEN** a new run starts with identical parameters and the dashboard follows it

#### Scenario: Retry on a busy workspace
- **WHEN** retry targets a workspace with an active run
- **THEN** the service responds 409 and the dashboard reports that the workspace is busy

