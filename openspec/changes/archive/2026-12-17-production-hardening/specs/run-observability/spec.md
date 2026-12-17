## ADDED Requirements

### Requirement: Per-agent histories stay bounded within a run
Seeded message histories SHALL be trimmed to a bounded number of complete turns (first turn plus most recent), never splitting a tool call from its result.

#### Scenario: Long retry chain
- **WHEN** an agent's history exceeds the turn cap
- **THEN** the next call receives a trimmed history whose tool pairs remain intact
