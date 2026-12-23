## Why

Projects that serve several workflows (a bugfix pipeline with
reproduce-first steps, a review-only pipeline, a release pipeline)
must today encode all of them in one `pipeline.toml` or swap files
manually. Named pipeline files let each workflow live in its own file
and be selected at submit time — by name, from any surface.

## What Changes

- Named pipeline files in the workspace:
  `.devswarm/pipelines/<name>.toml` (canonical), falling back to
  `<name>.pipeline.toml` at the repo root when no `.devswarm/` exists.
  Names are validated (`[A-Za-z0-9_-]+`, no path traversal).
- Selection at submit: CLI `--pipeline NAME` on `run`/`submit`, service
  field `pipeline_name`, MCP `run_submit` argument, library
  `run_task(pipeline_name=...)`. Stored in the run's submit parameters
  so retries resolve the same pipeline.
- Precedence: explicit `--config` / server pipeline override > named
  pipeline > default discovery (`.devswarm/pipeline.toml` >
  `devswarm.toml` > built-in). The run record's `pipeline_source`
  shows `named:<path>`. Unknown names fail at submit with the searched
  locations listed.
- `validate-config <path>` already works per file; no change needed.

## Capabilities

### Modified Capabilities
- `pipeline-config`: named pipeline resolution (locations, precedence, name validation, source label).
- `service-api`: submit accepts `pipeline_name`.
- `task-interface`: CLI `--pipeline` on run/submit.
- `control-mcp-server`: `run_submit` accepts `pipeline_name`.

## Impact

- Code: `config.py` (`resolve_pipeline` gains `pipeline_name`),
  `models.py` (`RunConfig.pipeline_name`), `executor.py` (resolution
  precedence + retry parity), `api.py`, `service.py`, `mcp_server.py`,
  `cli.py`.
- Behavior: no named pipeline selected -> identical discovery as today.
