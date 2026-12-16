## MODIFIED Requirements

### Requirement: Submit runs from the dashboard
The system SHALL provide a submit view (task, workspace directory, model, max-iterations, push flag) that posts to `POST /runs` and navigates to the live run detail on success.

#### Scenario: User submits from the browser
- **WHEN** a user fills the form with a workspace inside the allowed roots and submits
- **THEN** the dashboard shows the new run detail and follows its live progress

#### Scenario: Server rejects the workspace
- **WHEN** the service responds 422 for a workspace outside the allowed roots
- **THEN** the dashboard displays the rejection reason without navigating away
