## Why

The pipeline config currently lives outside the project it drives: passed via
`--config` on the operator's machine, one file per service invocation. But the
pipeline *belongs* to the project — its agents, verification commands, and
quality bar are project properties, versioned and reviewed like code. Keeping
the config inside the target repo makes every project self-describing: clone,
submit, and the swarm already knows how that project wants to be built.

On top of placement, model choice needs the same granularity: a cheap fast
model may be fine for planning while review deserves the strongest one (or the
Codex subscription for coding steps only). Per-step model override gives that
without multiplying config files or flags.

## What Changes

- Convention: a `devswarm.toml` file in the workspace root declares that
  project's team and pipeline (same schema as today).
- Auto-discovery with clear precedence: explicit `--config` flag > workspace
  `devswarm.toml` > built-in default. No flag and no project file = current
  behavior, unchanged.
- The service resolves the pipeline per submit from the target workspace (not
  once at startup), so one service can drive many projects each with its own
  config; an invalid project file fails the submit fast (`422`) naming the file.
- New `dev-swarm init --dir REPO` scaffolds a commented starter `devswarm.toml`
  (refuses to overwrite without `--force`).
- Each run records which config source it used (explicit file, project file, or
  default), visible in the run detail.
- Agent steps accept an optional `model`: effective model precedence is
  step > agent definition > run-level `--model`/config. No model anywhere =
  current heuristic fallback, unchanged.

## Capabilities

### New Capabilities
- `project-config`: `devswarm.toml` convention, discovery precedence, `init` scaffolding, per-submit resolution, source recorded on the run.

### Modified Capabilities
- `pipeline-config`: Adds discovery rules, invalid-project-file handling, and per-step `model` override with precedence.
- `service-api`: The service resolves the pipeline per submit from the target workspace; invalid project configs are rejected with 422.
- `task-interface`: New `init` command; `run --config` documented as full override of discovery.
- `dev-agent-roles`: Agents run with the effective model from the step > agent > run precedence chain.

## Impact

- Core: pipeline resolution moves to submit time (executor/service), with the loaded file snapshotted for the run (mid-run edits don't affect it); model resolution gains one level (step).
- CLI: `init` command; `--config` semantics clarified (override, not merge).
- Trust model unchanged: the project file is trusted like the repo itself (same operator, allowlist still gates *which* repos).
- Existing setups without `devswarm.toml` and without step models behave exactly as today.
