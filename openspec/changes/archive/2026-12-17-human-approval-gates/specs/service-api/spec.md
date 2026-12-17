## ADDED Requirements

### Requirement: Approve a waiting run over HTTP
The service SHALL provide `POST /runs/{id}/approve` accepting a decision (`approve` or `reject`), returning 404 for unknown runs and 409 when the run is not waiting at a gate. Run payloads SHALL include `awaiting_approval` (gated step name or null), and waiting runs SHALL show phase `approval`.

#### Scenario: Dashboard approves
- **WHEN** a client approves a run waiting at a gate
- **THEN** the gated step proceeds and subscribers see `approval_granted`

#### Scenario: Approving a run that is not waiting
- **WHEN** a client approves a running-but-ungated or finished run
- **THEN** the response is 409 and the run is unaffected

### Requirement: Submit can skip approvals
`POST /runs` SHALL accept `skip_approvals` (default false), stored with the run's submit parameters for retry parity.

#### Scenario: Retry preserves the skip decision
- **WHEN** a skipped-approval run is retried
- **THEN** the retry also auto-approves gates
