## Why

`dev-swarm init` today requires `--dir` and scaffolds a full copy of the
default pipeline: five verbose `[[agents]]` blocks restating code
defaults, five prompt `.md` files, and an example skill — ~100 lines
before the user reaches the handful of choices that actually differ per
project. Onboarding should be the opposite: run one command inside a
repo, get a minimal working setup (~25 lines), and grow it only by
adding the overrides you actually need.

## What Changes

- `dev-swarm init` runs in the current directory by default (`--dir`
  still accepted; `--force` semantics unchanged: refuse to overwrite an
  existing `.devswarm/` or `devswarm.toml`).
- Default scaffold becomes **minimal**: a single
  `.devswarm/pipeline.toml` with the five standard steps (tester wired
  to `pytest`), `retry_from` wiring, `[done_when]`, and header comments
  explaining how to customize (models, tools, skills, MCP servers,
  gates, `when` routing). No prompt files, no example skill.
- `--full` flag restores today's verbose scaffold (full default pipeline
  copy + `agents/*.md` prompt files + `skills/example/`) for users who
  want the annotated starting point.
- Enabling mechanism: **implicit default agents**. A step using
  `agent.<role>` (planner/coder/tester/reviewer/integrator) no longer
  requires a matching `[[agents]]` block — the config loader synthesizes
  the default agent for that role; an explicit block overrides it
  wholesale. Unknown agent names still fail at load.

## Capabilities

### Modified Capabilities
- `task-interface`: `init` defaults to the current directory, scaffolds minimally by default, `--full` restores the verbose scaffold.
- `agent-config`: steps may reference role-named agents without an explicit `[[agents]]` definition; explicit definitions win.
- `pipeline-config`: unknown-agent validation now exempts role names, which resolve to implicit defaults.
- `config-directory`: the directory layout produced by `init` in minimal mode is a single `pipeline.toml` (prompt/skill files remain supported when present).

## Impact

- Code: `cli.py` (init handler + parser: `--dir` default `.`, `--full`),
  `config.py` (implicit-agent synthesis in `PipelineConfig` validation),
  new minimal scaffold text (in `cli.py` or a shipped template file).
- Behavior: existing configs keep working identically (explicit agents
  unchanged); `init` output changes from verbose to minimal unless
  `--full`; `--force`/`--dir` contract preserved.
- Tests: update init scaffold assertions in `test_project_config.py` /
  `test_devswarm_dir_mcp.py`; new tests for cwd-default init, minimal
  scaffold content + validation, `--full` parity with today's output,
  implicit-agent resolution (defined/undefined/unknown names).
- Docs: README project-config section updated to describe the minimal
  default and `--full`.
