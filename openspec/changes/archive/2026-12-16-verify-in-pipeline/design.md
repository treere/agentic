## Context

`RunConfig.verify_commands: list[list[str]]` feeds only the tester agent; the
service, CLI, executor-resubmit, and UI form all shuttle it through. Meanwhile
the pipeline already has two verification-capable step kinds (tester agent,
`command`) with no way to declare *what* to run. Collapsing onto the TOML
removes a whole parameter from every layer.

## Goals / Non-Goals

**Goals:**
- Exactly one place declares verification: pipeline steps in TOML.
- Same safety as before: no declared verification → run cannot go DONE, with an
  error that tells the operator what to add and where.
- Old stored requests containing `verify_commands` don't crash retry (ignored).

**Non-Goals:**
- Multiple test commands per tester step (one `argv` per step; chain steps).
- Migrating old `RunConfig`-based callers automatically (breaking, documented).
- Per-submit verification override via API (deferred with per-submit configs).

## Decisions

### 1. Tester reads `step.argv` from its step definition
- **Decision:** `AgentContext` carries the current `StepDef`; tester executes `ctx.step.argv`, else reports incomplete (`passed=False, incomplete=True`) with "declare `argv` on the tester step in your pipeline TOML".
- **Why:** The step is the natural owner — same place as retries/routing. No new schema beyond what steps already have.
- **Alternatives:** Keep a run-level field with a new name — same duplication, new spelling.

### 2. `verify = true` flag on command steps
- **Decision:** New optional `StepDef.verify` (default false); a succeeding command step with the flag sets the run's `tests_passed` flag, exactly like a passing tester step.
- **Why:** Lets deterministic-only pipelines satisfy the definition of done without a model call.
- **Alternatives:** Tester-agent-only verification — forces an LLM-shaped step where none is needed.

### 3. Hard removal, not deprecation
- **Decision:** Delete the field/flags outright; resubmit ignores legacy keys via `.get()`.
- **Why:** A deprecated-but-working flag keeps two truths alive; the codebase is pre-1.0 with the operator in the room.
- **Alternatives:** Warn-and-forward into a synthetic tester step — magic, harder to reason about.

### 4. Default pipeline ships a bare tester step
- **Decision:** `default_pipeline.toml` keeps `[[steps]] name = "test", uses = "agent.tester"` with no `argv` plus an explanatory comment; such runs fail at test with the actionable message.
- **Why:** Preserves the old invariant (no verification → never DONE) while teaching the fix. The repo's own test helper provides `argv = ["true"]` for green-path tests.

## Risks / Trade-offs

- [Users lose `--verify-cmd` convenience] → One small TOML file replaces it; README shows the 5-line version.
- [Tester step with empty argv looks broken] → The error message is the documentation: names the step and the fix.
- [`verify = true` on a non-test command] → Operator's explicit choice; surfaced like any done-criteria decision.

## Migration Plan

Single commit: schema, tester, interpreter flags, CLI/API/UI removal, test helper + updates, README. Rollback: revert the commit. Stored legacy requests keep working (keys ignored).

## Open Questions

- None blocking. (Per-submit verification override stays deferred.)
