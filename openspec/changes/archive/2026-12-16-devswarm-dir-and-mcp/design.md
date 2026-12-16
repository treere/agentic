## Context

`devswarm.toml` is one flat file; prompts inline don't scale and there is no
story for project tooling (GitHub, trackers, CLIs) beyond builtin tools.
pydantic-ai ships MCP client support (`MCPServerStdio`,
`MCPServerStreamableHTTP` as agent toolsets), currently unused. The loader
(`load_pipeline`/`resolve_pipeline`, `AgentDef`) is the natural seam for both:
directory-aware loading with file inlining, plus server declarations carried
into agent construction.

## Goals / Non-Goals

**Goals:**
- `.devswarm/` directory: `pipeline.toml` + `agents/*.md` + MCP defs in TOML.
- Long prompts as files, resolved relative to the config dir, validated at load.
- Agents call MCP tools when a real model is configured; clean no-op otherwise.
- Single-file `devswarm.toml` keeps working (no forced migration).

**Non-Goals:**
- MCP for deterministic `command` steps (agent steps only, v1).
- Remote config fetching (local files only).
- Hot-reload of prompts/servers mid-run (snapshot at submit, as with pipelines).
- A UI MCP browser (detail shows attached server names only).

## Decisions

### 1. Layout: `.devswarm/pipeline.toml` + `agents/<role>.md`
- **Decision:** Directory contains `pipeline.toml` (required, same schema + `*_file`/`mcp` fields) and prompt files anywhere under it (convention `agents/`). `purpose_file`/`system_prompt_file` are relative to the `.devswarm/` dir.
- **Why:** One required entrypoint, free placement for the rest; relative paths keep the project portable.
- **Alternatives:** Fixed filenames per agent — rigid; absolute paths — unportable.

### 2. Inline + file together is an error
- **Decision:** Setting both `system_prompt` and `system_prompt_file` (same for purpose) fails validation; missing file fails validation. Loader inlines file content into the definition (downstream unchanged).
- **Why:** No precedence guessing between two sources of truth; fail fast with path + reason.
- **Alternatives:** File wins silently — hides config mistakes.

### 3. Discovery: explicit > dir > file > default
- **Decision:** `--config` (file or dir) wins; else `<root>/.devswarm/` with `pipeline.toml`; else `<root>/devswarm.toml`; else built-in default. Recorded source strings gain `project:<dir>/` (unchanged format).
- **Why:** Extends the existing rule by one step; single-file projects untouched.
- **Alternatives:** Deprecate the single file now — gratuitous breakage.

### 4. MCP declaration: `[mcp.servers.<name>]`, attach per agent
- **Decision:** Server def: stdio (`command = [...]`, optional `args`, `env`) or HTTP (`url`, optional `headers`); optional `tools` allowlist. Agent def: `mcp = ["name", ...]` referencing declared servers (unknown name = validation error).
- **Why:** Mirrors how MCP hosts configure servers; attach-per-agent keeps least privilege (coder gets repo tools, reviewer maybe none).
- **Alternatives:** Global servers for all agents — simple but maximal privilege by default.

### 5. Activation is model-gated, via an async run helper
- **Decision:** When an agent has MCP servers AND a real model resolves, the call goes through an async helper entering servers with an `AsyncExitStack` and running the pydantic-ai agent with them as toolsets (output contract unchanged). Otherwise (no model / heuristic fallback / `mcp` package absent) MCP is skipped and a warning is recorded on the run.
- **Why:** MCP needs live servers + a model; without either there is nothing to call. Async helper isolates the lifecycle from the sync pipeline; validation of the *contract* (typed output) stays identical.
- **Alternatives:** Sync-only with servers pre-started — lifecycle ownership unclear; refusing to run without MCP lib — breaks offline installs.

### 6. Tool allowlist enforced at the seam
- **Decision:** If `tools` is set on a server, only those tools are exposed to the agent (implemented in our server-construction helper, behind a factory seam testable with fakes); unset = whole server, documented.
- **Why:** Least privilege should be expressible; a factory seam keeps tests hermetic (no subprocess/network).
- **Alternatives:** Whole-server-only — simpler, but pushes filtering onto every user.

### 7. `init` scaffolds the directory
- **Decision:** `init` now writes `.devswarm/pipeline.toml` (default flow, reviewer uses `system_prompt_file`) + `agents/<role>.md` for all five roles with the current default prompts + a commented `[mcp.servers.example]` block. Refuse-overwrite now checks the directory.
- **Why:** The scaffold demonstrates every feature by example and stays runnable as-is.
- **Alternatives:** Keep single-file init — teaches the legacy layout first.

## Risks / Trade-offs

- [MCP servers run repo-defined commands] → Same trust as the repo; document that `serve` over untrusted checkouts now also trusts their MCP servers. `validate-config` never starts servers.
- [Async MCP in a threaded executor] → Each run gets its own event loop via the helper (`asyncio.run` per agent call); no loop sharing across worker threads.
- [Prompt files edited mid-run] → Snapshot at submit (content inlined at load), like the pipeline.
- [`mcp` package missing at runtime] → Import lazily; agents run without MCP + warning instead of crashing.

## Migration Plan

Additive: loader dir-awareness, new agent fields (optional), MCP helper + factory, `init`/validate dir support. Rollback: keep using `devswarm.toml` / no `mcp` keys. No schema migration (config is read fresh each submit; DB untouched).

## Open Questions

- Should the UI detail list attached MCP servers per agent step (cheap, from the config) — proposed yes, small.
- Cap MCP tool-call rounds per agent invocation (pydantic-ai `max_tool_calls`?) — proposed to expose, default conservative.

### 8. Agent skills as SKILL.md packs, inlined at load
- **Decision:** Skills are directories `.devswarm/skills/<name>/` containing `SKILL.md`; agents attach them with `skills = [...]`. The loader reads each `SKILL.md` at load time into the agent definition; `run_agent_llm` appends them to the system prompt under a `# Skills` section. Missing dir/file or unreadable `SKILL.md` is a validation error naming the agent and skill. Heuristic fallback keeps the injected prompt out (no model = no prompt) without warnings — skills are prompt content, not tools.
- **Why:** Same file format as Claude Code/OpenCode skills, so existing skill packs (e.g. ponytail) drop in unmodified. Inlining at load keeps the snapshot guarantee (mid-run skill edits don't affect in-flight runs) and downstream code unchanged (prompt stays a string).
- **Alternatives:** Runtime file reads per agent call — breaks snapshot semantics and adds I/O to every step; separate skill tool the model must call — extra round trips for content that fits in context.
