## ADDED Requirements

### Requirement: Stalls can escalate to an approval gate
When `stall_gate_after` is set (>= 2) and a step's identical-failure count reaches it, the run SHALL pause on an approval gate for that step (reason `stall`) instead of failing. Approving SHALL reset the step's failure counter and resume normal retry routing; rejecting, timing out, or having no waiter SHALL fail the run as no-progress.

#### Scenario: Human breaks a semantic deadlock
- **WHEN** a step fails identically twice with `stall_gate_after = 2` and the human approves at the escalation
- **THEN** the run resumes retrying instead of failing

#### Scenario: Rejection keeps today's fast-fail
- **WHEN** the human rejects the stall escalation
- **THEN** the run ends FAILED with the no-progress error

#### Scenario: Default behavior unchanged
- **WHEN** `stall_gate_after` is 0 (default)
- **THEN** the second identical failure fails the run as before, with no gate asked
