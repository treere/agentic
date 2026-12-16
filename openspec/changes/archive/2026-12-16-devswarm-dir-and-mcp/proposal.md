## Why

Two limits surfaced together. First, agent personalities are growing past
what fits comfortably inline in TOML — long system prompts want their own
files with syntax highlighting and reviewable diffs. Second, agents are
currently blind to project tooling (repos, trackers, CLIs) that in modern
setups is exposed via MCP; without it every external capability must be
re-implemented as a builtin tool. A `.devswarm/` project directory holding the
pipeline, prompt files, and MCP server definitions solves both: the project
fully describes its team, in files.

## What Changes

- Project config becomes a directory: `.devswarm/` at the workspace root
  containing `pipeline.toml` (same schema, extended), prompt files, and MCP
  server definitions. The single-file `devswarm.toml` keeps working (dir wins
  if both exist); explicit `--config` accepts a file or a directory.
- Agent definitions gain `purpose_file` / `system_prompt_file` (paths relative
  to the config directory, resolved at load; inline + file together is an
  error; missing file is an error).
- MCP servers are declared in config (`[mcp.servers.<name>]` with stdio
  `command` or HTTP `url`, plus optional tool allowlist) and attached per agent
  (`mcp = ["github", ...]`). With a real model, the agent runs with those
  servers as pydantic-ai toolsets; heuristic fallback ignores MCP with a
  recorded warning.
- Agent skills live in `.devswarm/skills/<name>/SKILL.md` and attach per agent
  (`skills = [...]`, e.g. `skills = ["ponytail"]` on the coder); content is
  injected into the agent's system prompt at load time.
- `init` scaffolds the directory layout (pipeline + one prompt file per agent);
  `validate-config` accepts files or directories.

## Capabilities

### New Capabilities
- `config-directory`: `.devswarm/` layout (pipeline + prompt files), prompt file references, updated `init`/`validate-config`.
- `agent-skills`: SKILL.md skill packs attached per agent and injected into the system prompt.
- `mcp-servers`: Declarative MCP servers (stdio/HTTP), per-agent attach, tool allowlist, model-gated activation.

### Modified Capabilities
- `project-config`: Discovery covers `.devswarm/` (dir > single file), precedence becomes explicit > dir > file > default.
- `agent-config`: Prompt content may live in files; agents may declare MCP servers and skills; validation covers all.
- `pipeline-config`: Agent steps accept an optional `model` with step > agent > run precedence.

## Impact

- Core: loader resolves relative to the config dir and inlines prompt files; `resolve_model` path gains an MCP-capable async run for agents with servers attached (sync heuristic path unchanged).
- New dependency: `mcp` client package (via pydantic-ai's MCP support) for live servers; everything else degrades without it.
- Trust: MCP servers execute local commands / call URLs from repo config — trusted exactly like the repo; document accordingly.
- `devswarm.toml` single-file projects keep working unchanged.
