## 1. Resolution

- [x] 1.1 `resolve_pipeline(..., pipeline_name=None)`: slug validation, candidate locations, `named:<path>` source, unknown-name error listing searched paths
- [x] 1.2 `RunConfig.pipeline_name`; Executor precedence (passed > server > named > discovery); retry parity via stored request

## 2. Surfaces

- [x] 2.1 Service `pipeline_name` field (422 on invalid); MCP `run_submit` argument; library `run_task(pipeline_name=...)`
- [x] 2.2 CLI `--pipeline` on run/submit

## 3. Verification

- [x] 3.1 Resolver tests: canonical hit, root fallback, unknown name error, traversal rejected, precedence vs explicit config
- [x] 3.2 Parity tests: service submit by name + retry keeps name; MCP submit by name; CLI flag parsing
- [x] 3.3 Full suite green; smoke: repo with bugfix + review pipelines in .devswarm/pipelines/, both invoked by name

## 4. Dashboard picker

- [x] 4.1 Projects payload carries `pipelines` names per workspace
- [x] 4.2 Submit form: Pipeline select populated from the chosen project (Default option = no name sent); free-text fallback for custom paths; submit sends `pipeline_name`
