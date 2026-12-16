## 1. Directory layout & prompt files

- [x] 1.1 Accept a config directory (`pipeline.toml` inside) in loader, resolver, `validate-config`, and `--config`
- [x] 1.2 Add `purpose_file`/`system_prompt_file` (relative to config dir, inlined at load); inline+file conflict and missing file are validation errors
- [x] 1.3 Discovery precedence explicit > dir > file > default; keep single-file projects working
- [x] 1.4 `init` scaffolds `.devswarm/` (pipeline + five agent prompt files + commented MCP example); refuse-overwrite on the directory

## 2. MCP servers

- [x] 2.1 Schema: `[mcp.servers.<name>]` (stdio command/args/env or HTTP url/headers, optional `tools` allowlist); agent `mcp` attach with unknown-server validation
- [x] 2.2 Async run helper entering servers (factory seam for tests) and running the pydantic-ai agent with toolsets; typed output contract unchanged
- [x] 2.3 Model-gated activation: no model or missing `mcp` package → skip MCP, fallback path, recorded warning
- [x] 2.4 Enforce the per-server tool allowlist at the construction seam

## 3. Verification

- [x] 3.1 Add automated tests: dir discovery/precedence, prompt file inlining/conflict/missing, MCP validation (unknown server), factory-seam allowlist test, init dir layout + validate, precedence recorded in source
- [x] 3.2 Update README (directory layout, prompt files, MCP declaration + attach, trust notes) and default `init` docs

## 4. Agent skills

- [x] 4.1 Agent `skills` field + loader inlining `SKILL.md` content (missing file = validation error)
- [x] 4.2 Inject skill content into the agent system prompt in `run_agent_llm`; `init` writes `skills/example/SKILL.md`
- [x] 4.3 Add automated tests: attach + injection, missing skill rejected, init example validates
