## ADDED Requirements

### Requirement: Role-named agents may be implicit
A step referencing `agent.<role>` where `<role>` is one of planner/coder/tester/reviewer/integrator SHALL resolve to the built-in default agent for that role when no `[[agents]]` block defines that name. An explicit block for the same name SHALL take precedence wholesale.

#### Scenario: Steps without agent blocks
- **WHEN** a pipeline's steps use `agent.planner`..`agent.integrator` with no `[[agents]]` section
- **THEN** the config loads and behaves as the default pipeline for those steps

#### Scenario: Explicit block overrides the implicit default
- **WHEN** a pipeline defines `[[agents]] name = "coder"` with a custom model
- **THEN** coder steps use that definition, not the implicit default
