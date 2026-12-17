## ADDED Requirements

### Requirement: Agents may declare a fallback model
Agent definitions SHALL accept `fallback_model` (model string, optional). When set, model failures of the API/empty-response class SHALL retry against the fallback model before the step fails.

#### Scenario: Primary provider down
- **WHEN** the primary model returns server errors and a fallback_model is configured
- **THEN** the call is retried on the fallback model and the step can still succeed

#### Scenario: No fallback configured
- **WHEN** no fallback_model is set and the primary fails transiently
- **THEN** same-model retries apply (RetryOnModelErrors) before giving up
