## ADDED Requirements

### Requirement: Queue endpoint and payload fields
The service SHALL provide `GET /queue` returning ordered queued entries, and run payloads SHALL include `queue_position` (null unless QUEUED). Submit SHALL NOT return 409 for a busy workspace anymore.

#### Scenario: Busy workspace submit succeeds as queued
- **WHEN** a client submits to a workspace with an active run
- **THEN** the response is 202 with a run id whose payload shows QUEUED and its position

### Requirement: Edit queued runs over HTTP
The service SHALL provide `PATCH /runs/{id}` accepting mutable submit fields for QUEUED runs only (409 otherwise, 404 unknown), applying the stored request and pending execution parameters atomically. `POST /runs/{id}/promote` SHALL move a queued run to the head of its workspace queue (409 when not queued).

#### Scenario: Edit via dashboard form
- **WHEN** a client patches a queued run's task text
- **THEN** the queued execution uses the new text when it starts
