## ADDED Requirements

### Requirement: API routes can require a shared token
When a token is configured (`DEV_SWARM_TOKEN` env or `create_app(auth_token=...)`), API routes SHALL reject requests without a matching `X-DevSwarm-Token` header (or `?token=` for event streams). Static UI files remain reachable without it.

#### Scenario: Unauthenticated API call
- **WHEN** a token is configured and a client calls an API route without it
- **THEN** the response is 401 and no run state changes

#### Scenario: Authenticated API call
- **WHEN** a client sends the configured token
- **THEN** the request proceeds as before

### Requirement: Executor shuts down with the app and stale runs are closed at startup
On app shutdown the executor SHALL mark in-flight runs interrupted; on startup, `RUNNING` rows created by a previous process SHALL be marked INTERRUPTED.

#### Scenario: Service restarts mid-run
- **WHEN** the service starts with stale RUNNING rows from a dead process
- **THEN** those runs show INTERRUPTED instead of RUNNING forever
