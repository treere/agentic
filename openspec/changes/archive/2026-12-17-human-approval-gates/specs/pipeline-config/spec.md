## ADDED Requirements

### Requirement: StepDef approval gate fields
Step definitions SHALL accept `gate` (bool, default false), `gate_timeout` (seconds, default 0, must be >= 0), and `gate_on_timeout` (`abort` | `approve`, default `abort`), validated at config load.

#### Scenario: Invalid gate timeout rejected
- **WHEN** a pipeline declares a negative `gate_timeout`
- **THEN** config loading fails naming the file and field
