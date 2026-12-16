# web-ui Specification

## Purpose
TBD - created by archiving change swarm-service-ui. Update Purpose after archive.
## Requirements
### Requirement: Serve a dependency-free dashboard
The system SHALL serve static dashboard assets (`index.html`, `styles.css`, `app.js`: no build step, no JS dependencies) at `/` that observe service state through the service API.

#### Scenario: Dashboard loads
- **WHEN** a user opens the service root URL in a browser
- **THEN** the page renders the app shell with Projects/Runs navigation and the list of runs retrieved from `GET /runs`

#### Scenario: Static assets are served
- **WHEN** a browser requests the dashboard styles or script
- **THEN** the service returns them with correct content types

### Requirement: Runs list shows live status
The system SHALL display one row per run with task, outcome pill, phase, iteration count, relative time and duration, updating as new events arrive without a manual refresh. Search and status filter chips narrow the list.

#### Scenario: New run appears
- **WHEN** a run is submitted while the dashboard is open
- **THEN** a new row appears showing its current phase and updates through to its final outcome

#### Scenario: User filters and searches
- **WHEN** a user types in search or toggles a status chip
- **THEN** only matching runs are shown, live updates keep applying

### Requirement: Run detail shows timeline and outcome
The system SHALL provide a run detail view reachable by URL with a header card (task, status pill, duration, workspace linking to its project when known, pipeline source, branch/commit with copy), a phase stepper derived from phase history, and tabs for Overview (plan/test/review verdicts, warnings), live Events (autoscroll, kind filter), and Diff.

#### Scenario: User opens a finished run
- **WHEN** a user selects a run with outcome DONE
- **THEN** the detail view shows its full phase history as completed steps, approving verdict, and branch/commit references

#### Scenario: User watches events
- **WHEN** a user opens the Events tab of a running run
- **THEN** events stream in order with autoscroll and kind filtering, capped to keep the page responsive

#### Scenario: User jumps from a run to its project
- **WHEN** a user clicks the workspace link in a run detail header
- **THEN** the project view for that workspace opens

