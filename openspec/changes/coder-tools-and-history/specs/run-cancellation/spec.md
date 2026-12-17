## ADDED Requirements

### Requirement: Cancellation interrupts in-flight model calls
Cancelling a run SHALL abort an in-flight model call via the framework cancellation token, and the resulting cancellation SHALL NOT trigger heuristic fallback behavior for that step.

#### Scenario: No fallback writes after cancel
- **WHEN** a coder model call is cancelled mid-flight
- **THEN** the run ends CANCELLED and no fallback file (e.g. AGENT_RUN.md) is written for that step
