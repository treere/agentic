## Why

Live probe result: the configured OpenAI-compatible gateway accepts
`tool_choice=auto` but rejects named function choices — which is how
pydantic-ai implements structured output (`final_result` tool). So on
custom endpoints the probe degrades fully to text-only and planner/
coder stay blind, even though plain tool calls would likely work.

## What Changes

- Custom-endpoint ladder per model (in addition to the existing probe):
  1. structured output + tools (current probe attempt),
  2. **PromptedOutput + tools** (new): native read tools active, final
     answer as prompted JSON text parsed/validated by the framework,
  3. text+parse path (current `run_custom_text`, tool-less).
  Compatibility failures at stage 1 remember the model at stage 2;
  failures at stage 2 remember it at stage 3. Transient failures degrade
  one call only (same rules as the existing probe).
- Applies whenever read toolsets are attached (planner/coder with
  `read`); stock providers unchanged.

## Capabilities

### Modified Capabilities
- `agent-native-tools`: custom endpoints gain a prompted-output tool stage between structured-tools and text-only degradation.

## Impact

- Code: `agents/base.py` (`try_llm` custom ladder), `llm.py`
  (stage sets: `_STRUCTURED_UNSUPPORTED`, `_TOOLS_UNSUPPORTED`;
  prompted attempt via `build_agent(PromptedOutput(...), toolsets...)`).
- Behavior: on gateways rejecting named tool_choice but accepting tool
  calls, planner/coder regain file reading with structured results;
  elsewhere behavior identical to today.
