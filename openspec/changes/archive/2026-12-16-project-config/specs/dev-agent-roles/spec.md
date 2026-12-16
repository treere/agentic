## MODIFIED Requirements

### Requirement: Specialized agents with typed contracts
The system SHALL implement distinct pydantic-ai agents for planning, coding, testing, reviewing, and integrating, each with a typed dependency set and a validated Pydantic output model.

#### Scenario: Agent returns validated structured output
- **WHEN** an agent completes its phase
- **THEN** its result is validated against the phase output model (e.g. plan, test report, review verdict) before the orchestrator consumes it

#### Scenario: Invalid agent output is treated as a phase failure
- **WHEN** an agent produces output that fails validation or a required tool call errors
- **THEN** the orchestrator records the failure and applies the phase failure/retry policy

#### Scenario: Agent runs with its configured personality
- **WHEN** an agent definition provides a purpose and system prompt
- **THEN** the agent uses them for its model call while keeping its role's typed output contract and tool allowlist

#### Scenario: Agent runs with the effective model from the precedence chain
- **WHEN** a step, agent definition, and run-level model are set
- **THEN** the agent's model call uses the step's model first, else the agent definition's, else the run-level model
