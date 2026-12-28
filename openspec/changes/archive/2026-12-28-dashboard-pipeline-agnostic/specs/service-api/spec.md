## ADDED Requirements

### Requirement: Current step in run summaries and detail fallbacks
Run summaries SHALL include current_step and current_step_started_at. Run detail SHALL include the stored submit options (task_kind, model, skip_approvals) and fall back to classified/risk_assessed event values for kind/risk when no plan/review exists.

#### Scenario: Pipeline without planner or reviewer
- **WHEN** a run has classified and risk_assessed events but no plan or review
- **THEN** its detail carries classified_kind and assessed_risk from those events

### Requirement: Self-describing per-run SSE payloads
Per-run event streams SHALL send unnamed events whose JSON payload contains the event kind, including a terminal done payload.

#### Scenario: SSE consumer
- **WHEN** a client streams /runs/{id}/events
- **THEN** every data payload parses as JSON with a kind field, and the final payload has kind=done
