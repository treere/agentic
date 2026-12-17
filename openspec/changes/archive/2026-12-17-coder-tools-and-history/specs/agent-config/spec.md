## ADDED Requirements

### Requirement: The read tool grant enables native read tools
An agent whose resolved tools include `read` SHALL receive the native read toolset when a model is configured; an agent without `read` SHALL NOT receive it, regardless of role.

#### Scenario: Read removed disables native tools
- **WHEN** a coder's tools are set to `["write"]` only
- **THEN** its model calls run without the read toolset (role tool requirements still validated as today)
