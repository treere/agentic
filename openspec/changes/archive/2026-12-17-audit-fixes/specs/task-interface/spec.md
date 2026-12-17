## ADDED Requirements

### Requirement: Non-loopback serve requires a token
The `serve` command SHALL refuse a non-loopback `--host` unless `DEV_SWARM_TOKEN` is set. Loopback binds are unchanged. `--workers` SHALL size the executor pool.

#### Scenario: LAN bind without token
- **WHEN** an operator runs serve with `--host 0.0.0.0` and no token env
- **THEN** the command exits non-zero with an explanatory message
