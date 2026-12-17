## ADDED Requirements

### Requirement: Budget events are stored like other step events
`budget_warning` and budget/no-progress failures SHALL appear in the run's stored event stream with the same shapes as other step events, so existing history/stats consumers keep working.

#### Scenario: Post-mortem shows the stop reason
- **WHEN** a run stops for budget or no-progress
- **THEN** its event stream contains the terminating event/error text
