## Why

Verification is currently split across two places: `RunConfig.verify_commands`
(CLI flags, API body) and pipeline steps. That split is accidental — the tester
agent already runs inside the pipeline, and deterministic `command` steps can
verify too. One source of truth (the TOML pipeline) removes the duplication and
makes verification versionable, reviewable, and per-project like everything else.

## What Changes

- **BREAKING**: `RunConfig.verify_commands` is removed; `--verify-cmd` disappears
  from `run`/`submit`; `POST /runs` no longer accepts `verify_commands`.
- The tester agent executes its step's `argv` (empty `argv` → clean incomplete
  with a message pointing at the TOML, never silent green).
- `command` steps gain `verify = true`: on success they mark verification passed
  (for fully deterministic pipelines without a tester agent).
- `done_when.tests_passed` is satisfied by any passing verifying step (tester
  agent or `verify = true` command); waiving rules unchanged.
- The default pipeline's tester step ships without `argv` (with a comment): runs
  without a verification-declaring config fail at test with an actionable error,
  same as the old no-verify-command behavior.

## Capabilities

### New Capabilities
<!-- none: rework of existing behavior -->

### Modified Capabilities
- `workspace-tooling`: The tester runs the commands from its pipeline step's `argv`, not from run config.
- `agent-orchestration`: "Missing verification" now means no verification declared in the pipeline; `verify = true` command steps can satisfy `done_when.tests_passed`.
- `ui-submit`: The submit form drops the verify-commands field (verification lives in the server pipeline config).

## Impact

- **BREAKING** for CLI/API users passing verify commands and for stored submit requests containing them (gracefully ignored on retry).
- All existing tests using `verify_commands` move to TOML-declared verification via a test helper.
- README updated: verification documented as pipeline steps only.
