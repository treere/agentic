## ADDED Requirements

### Requirement: Queued runs survive service restart
At startup, QUEUED rows owned by a dead process SHALL be re-enqueued (params reconstructed from stored requests) in original submission order instead of being interrupted. RUNNING rows SHALL still be marked INTERRUPTED.

#### Scenario: Restart with pending queue
- **WHEN** the service restarts with QUEUED rows from the previous process
- **THEN** those runs execute after restart in their original order

#### Scenario: Corrupt stored request
- **WHEN** a dead-process QUEUED row has no usable stored request
- **THEN** it is marked INTERRUPTED with an explanatory error

### Requirement: Shared per-run context pack
The run SHALL build one bounded context pack (file tree + planner-declared files' contents, capped and redacted) consumed by planner, coder brief and reviewer prompt instead of each role re-listing the repo.

#### Scenario: Coder brief carries the pack
- **WHEN** the planner declares files_to_touch
- **THEN** the coder brief includes those files' capped contents without new tool reads
EOF
cat > /tmp/dq2.py << 'PY'
PY
