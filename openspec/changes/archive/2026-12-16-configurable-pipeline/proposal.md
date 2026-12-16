## Why

Pipeline and agents are hardcoded: phases are fixed in code, personalities live in
source strings, and the only knobs are a few flags (verify command, retries, push).
Anyone wanting a different team (e.g. a stricter reviewer, a docs writer, a
deterministic format/lint step instead of an LLM call) must fork the code. A
declarative configuration layer turns the swarm into a tool operators can shape
without touching Python.

## What Changes

- A configuration file (TOML) describing **who the agents are** (name, purpose,
  personality/system prompt, model, allowed tools) and **what the pipeline does**
  (ordered steps, each either an agent call or a deterministic action such as
  running a command, with retry policy and on-failure routing).
- Built-in deterministic step types (run a command, fail the run with a message)
  alongside agent steps, so non-agentic work is explicit instead of hidden inside
  agent code.
- The orchestrator interprets the configured pipeline instead of a hardcoded
  state machine; the current `PLAN→…→INTEGRATE` flow ships as the default config
  so existing behavior is unchanged.
- Validation of the config at load time with clear errors, plus a CLI command to
  check a config file without running anything.

## Capabilities

### New Capabilities
- `agent-config`: Declarative agent definitions — identity, purpose, personality (system prompt), model override, and allowed tool set.
- `pipeline-config`: Declarative pipeline — ordered steps (agent or deterministic), per-step retry budget, and on-failure routing; shipped with a default config reproducing today's flow.

### Modified Capabilities
- `agent-orchestration`: The orchestrator executes the configured pipeline (steps, retries, failure routing) instead of a hardcoded phase sequence; the default config preserves current behavior and definition of done.
- `dev-agent-roles`: Role agents are instantiated from agent definitions (personality, model, tools) rather than hardcoded prompts; role separation and tool boundaries still enforced.

## Impact

- New code: config schema (Pydantic), TOML loader + validator, pipeline interpreter in the orchestrator, deterministic step handlers, `validate-config` CLI command.
- New dependency: none for parsing (stdlib `tomllib`); format is TOML.
- Existing behavior unchanged when no config is given (embedded default config).
- Service `serve`/`submit` accept a config file path; `run` CLI accepts `--config`.
