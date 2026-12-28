## ADDED Requirements

### Requirement: Pipeline-agnostic run visualization
The dashboard SHALL derive the run stepper and step pills from actual step events (step_started, step, step_skipped) with per-step last-state (done/failed/skipped/current), falling back to macro phases only for runs without step events. Overview Plan/Test/Review cards SHALL render only when the corresponding data exists on the run. Command-step pills SHALL include the step argv when known.

#### Scenario: Custom pipeline run
- **WHEN** a run executes steps author-specs, verify-author (command) and checkpoint
- **THEN** the stepper lists those step names in execution order with truthful states, and no empty Plan/Test/Review cards are shown

#### Scenario: Legacy run without step events
- **WHEN** an old run has only phase history
- **THEN** the stepper renders the macro phases as before

### Requirement: Live events without a client kind registry
The dashboard SHALL consume per-run SSE as unnamed events with the kind inside the JSON payload, deduplicating by event id, so newly introduced backend event kinds arrive live without client changes.

#### Scenario: New event kind
- **WHEN** the backend emits a kind the dashboard has never seen
- **THEN** it appears in the live event stream and the kind filter without a dashboard update

### Requirement: Submit modal parity with the API
The submit modal SHALL expose task_kind, an optional model override and skip-approvals alongside the existing fields, for both new submits and queued-run edits.

#### Scenario: Apply-only submit
- **WHEN** the operator selects task_kind chore in the modal
- **THEN** the submit body carries task_kind=chore so when-routed steps skip authoring
