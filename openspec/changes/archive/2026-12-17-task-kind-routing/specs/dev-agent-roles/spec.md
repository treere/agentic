## ADDED Requirements

### Requirement: Planner reports the task kind
The planner's output SHALL include `kind` (one of `bugfix`, `feature`, `refactor`, `docs`, `chore`, defaulting to `feature` for legacy shapes), and the no-model fallback SHALL classify via keyword heuristic instead of always returning the same kind.

#### Scenario: Legacy plan payload loads
- **WHEN** a stored plan JSON without `kind` is parsed
- **THEN** it loads with kind `feature`
