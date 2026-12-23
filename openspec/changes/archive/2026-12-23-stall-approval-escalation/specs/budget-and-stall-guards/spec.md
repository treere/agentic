## ADDED Requirements

### Requirement: Stall threshold configurable per run
`stall_gate_after` SHALL be accepted on submit surfaces (service field, MCP argument, CLI flag, RunConfig), validated >= 0, and preserved across retries via stored submit parameters.

#### Scenario: Retry preserves escalation setting
- **WHEN** a run with stall_gate_after=2 is retried
- **THEN** the retry also escalates at 2 identical failures instead of failing immediately
