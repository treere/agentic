## ADDED Requirements

### Requirement: gate_if and auto_merge_below configuration
Steps SHALL accept `gate_if` (expression over kind/risk, validated like `when`). `[project]` SHALL accept `auto_merge_below` (`off|low|medium|high`, default `off`).

#### Scenario: Invalid gate_if rejected at load
- **WHEN** a pipeline declares `gate_if = 'risk == "extreme"'`
- **THEN** config loading fails naming the unknown risk literal
