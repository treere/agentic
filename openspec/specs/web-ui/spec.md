# web-ui Specification

## Purpose
TBD - created by archiving change swarm-service-ui. Update Purpose after archive.
## Requirements
### Requirement: Serve a dependency-free dashboard
The system SHALL serve a single static page at `/` (no build step, no JS dependencies) that observes service state through the service API.

#### Scenario: Dashboard loads
- **WHEN** a user opens the service root URL in a browser
- **THEN** the page renders the list of runs retrieved from `GET /runs`

### Requirement: Runs list shows live status
The system SHALL display one row per run with task, outcome/phase, and iteration count, updating as new events arrive without a manual refresh.

#### Scenario: New run appears
- **WHEN** a run is submitted while the dashboard is open
- **THEN** a new row appears showing its current phase and updates through to its final outcome

### Requirement: Run detail shows timeline and outcome
The system SHALL provide a run detail view with the phase timeline, plan summary, test report and review verdict, and the integration result (branch/commit/pushed) when present.

#### Scenario: User opens a finished run
- **WHEN** a user selects a run with outcome DONE
- **THEN** the detail view shows its full phase history, approving verdict, and branch/commit references

