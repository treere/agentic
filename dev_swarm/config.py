"""Declarative configuration: agent definitions + pipeline steps (TOML)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Literal

if sys.version_info < (3, 11):
    raise ImportError("dev_swarm config requires Python >= 3.11 (stdlib tomllib)")

import tomllib

from pydantic import BaseModel, Field, field_validator, model_validator

from .models import RISK_LEVELS, TASK_KINDS

TOOL_VOCABULARY = ("read", "write", "command", "git_read", "git_write")
ROLES = ("planner", "coder", "tester", "reviewer", "integrator")
READ_ONLY_ROLES = ("reviewer",)
MUTATION_TOOLS = ("write", "git_write")
# Role -> tools the implementation needs to do its job.
REQUIRED_TOOLS: dict[str, tuple[str, ...]] = {
    "planner": (),
    "coder": ("write",),
    "tester": ("command",),
    "reviewer": (),
    "integrator": ("git_write",),
}

DEFAULT_SYSTEM_PROMPTS: dict[str, str] = {
    "planner": "You are a senior planner. Respond with a concise engineering plan.",
    "coder": "You are a senior engineer. Make the smallest complete code change.",
    "tester": "You are a meticulous tester. Report command results exactly.",
    "reviewer": "You are a strict reviewer. Approve only verified, minimal changes.",
    "integrator": "You are a careful release engineer. Commit cleanly or fail loudly.",
}

DEFAULT_TOOLS: dict[str, list[str]] = {
    "planner": ["read"],
    "coder": ["read", "write"],
    "tester": ["read", "command"],
    "reviewer": ["read", "git_read"],
    "integrator": ["read", "git_read", "git_write"],
}


class MCPServerDef(BaseModel):
    """One MCP server: stdio (command) or HTTP (url). Empty tools = all tools."""

    command: str | None = None
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    tools: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _one_transport(self) -> MCPServerDef:
        if bool(self.command) == bool(self.url):
            raise ValueError("exactly one of 'command' (stdio) or 'url' (HTTP) is required")
        if self.command is not None and not self.command.strip():
            raise ValueError("'command' must not be empty")
        if self.url is not None and not self.url.strip():
            raise ValueError("'url' must not be empty")
        return self


class MCPConfig(BaseModel):
    servers: dict[str, MCPServerDef] = Field(default_factory=dict)


class AgentDef(BaseModel):
    name: str = Field(min_length=1)
    role: str
    system_prompt: str = ""
    system_prompt_file: str | None = None
    model: str | None = None
    tools: list[str] = Field(default_factory=list)
    native_tools: Literal["auto", "on", "off"] = "auto"  # custom-endpoint tool probe mode
    write_tools: bool | None = None  # write/check eligibility override; None = only built-in "coder" agent
    tool_calls_limit: int | None = Field(default=None, ge=0)  # per-agent tool-call cap; None = inherit run config
    history_max_turns: int | None = Field(default=None, ge=0)  # per-agent compaction bound; 0 disables
    history_compaction_strategy: Literal["lite", "window", "clear", "summarize", "native", "off"] | None = None  # per-agent strategy override
    history_keep_recent: int | None = Field(default=None, ge=0)  # per-agent recent-verbatim window override
    history_summary_refresh_turns: int | None = Field(default=None, ge=1)  # per-agent summary refresh threshold
    history_summary_model: str | None = None  # per-agent summarizer model override (default: run model)
    reasoning_effort: Literal["low", "medium", "high", "xhigh", "max"] | None = None  # forwarded as model setting (custom path)
    fallback_model: str | None = None  # ModelFallback target on API/empty-response errors
    mcp: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    skill_docs: dict[str, str] = Field(default_factory=dict, exclude=True)

    @field_validator("role")
    @classmethod
    def _known_role(cls, v: str) -> str:
        if v not in ROLES:
            raise ValueError(f"unknown role {v!r} (expected one of {', '.join(ROLES)})")
        return v

    @field_validator("tools")
    @classmethod
    def _known_tools(cls, v: list[str]) -> list[str]:
        for t in v:
            if t not in TOOL_VOCABULARY:
                raise ValueError(f"unknown tool {t!r} (expected one of {', '.join(TOOL_VOCABULARY)})")
        return v

    def resolved_prompt(self) -> str:
        return self.system_prompt or DEFAULT_SYSTEM_PROMPTS[self.role]

    def resolved_tools(self) -> list[str]:
        return list(self.tools) if self.tools else list(DEFAULT_TOOLS[self.role])


def _parse_when(expr: str):
    """Parse a `when` expression into a validated AST (kind comparisons only).

    Grammar: `kind == "x"`, `kind != "x"`, `kind in ["a", "b"]`,
    `kind not in [...]`, combined with and/or/not and parentheses.
    Anything else (names, calls, subscripts, other ops) is rejected, so
    expressions are evaluated by walking this tree — never with eval().
    """
    import ast

    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"invalid when expression {expr!r}: {exc.msg}") from exc

    def check_literals(values: list, var: str) -> None:
        allowed = TASK_KINDS if var == "kind" else (*RISK_LEVELS, "unknown")
        for v in values:
            if v not in allowed:
                raise ValueError(
                    f"invalid when expression {expr!r}: unknown {var} {v!r} "
                    f"(expected one of {', '.join(allowed)})")

    def walk(node) -> None:
        if isinstance(node, ast.Expression):
            walk(node.body)
        elif isinstance(node, ast.BoolOp) and isinstance(node.op, (ast.And, ast.Or)):
            for value in node.values:
                walk(value)
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            walk(node.operand)
        elif isinstance(node, ast.Compare) and len(node.ops) == 1 and len(node.comparators) == 1:
            if not (isinstance(node.left, ast.Name) and node.left.id in ("kind", "risk")):
                raise ValueError(f"invalid when expression {expr!r}: left side must be 'kind' or 'risk'")
            var = node.left.id
            op, comp = node.ops[0], node.comparators[0]
            if isinstance(op, (ast.Eq, ast.NotEq)):
                if not (isinstance(comp, ast.Constant) and isinstance(comp.value, str)):
                    raise ValueError(f"invalid when expression {expr!r}: compare against a string literal")
                check_literals([comp.value], var)
            elif isinstance(op, (ast.In, ast.NotIn)):
                if not isinstance(comp, (ast.List, ast.Tuple)):
                    raise ValueError(f"invalid when expression {expr!r}: 'in' needs a list of kinds")
                values = []
                for elt in comp.elts:
                    if not (isinstance(elt, ast.Constant) and isinstance(elt.value, str)):
                        raise ValueError(f"invalid when expression {expr!r}: list items must be string literals")
                    values.append(elt.value)
                check_literals(values, var)
            else:
                raise ValueError(f"invalid when expression {expr!r}: unsupported operator")
        else:
            raise ValueError(f"invalid when expression {expr!r}: unsupported syntax")

    walk(tree)
    return tree


def eval_when(expr: str, kind: str, risk: str = "unknown") -> bool:
    """Evaluate a previously validated `when`/`gate_if` expression."""
    import ast

    tree = _parse_when(expr)

    def ev(node) -> bool:
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.BoolOp):
            return all(ev(v) for v in node.values) if isinstance(node.op, ast.And) \
                else any(ev(v) for v in node.values)
        if isinstance(node, ast.UnaryOp):
            return not ev(node.operand)
        comp = node.comparators[0]
        op = node.ops[0]
        value = kind if node.left.id == "kind" else risk
        if isinstance(op, ast.Eq):
            return value == comp.value
        if isinstance(op, ast.NotEq):
            return value != comp.value
        values = [elt.value for elt in comp.elts]
        return value in values if isinstance(op, ast.In) else value not in values

    return ev(tree)


class StepDef(BaseModel):
    name: str = Field(min_length=1)
    uses: str = Field(min_length=1)
    phase: str = ""
    argv: list[str] = Field(default_factory=list)
    message: str = ""
    model: str | None = None
    retry: int | None = None
    retry_from: str | None = None
    verify: bool = False
    on_fail: Literal["abort", "retry_step"] = "abort"
    # Human approval gate: pause before this step until approve/reject.
    gate: bool = False
    gate_timeout: float = Field(default=0.0, ge=0)  # seconds; 0 = wait forever
    gate_on_timeout: Literal["abort", "approve"] = "abort"
    when: str = ""  # condition over task kind; "" = always run
    gate_if: str = ""  # conditional gate expression over kind/risk; "" = not conditional

    @field_validator("when", "gate_if")
    @classmethod
    def _valid_when(cls, v: str) -> str:
        if v and v.strip():
            _parse_when(v.strip())
        return v

    @field_validator("uses")
    @classmethod
    def _known_uses(cls, v: str) -> str:
        if v in ("command", "fail") or v.startswith("agent."):
            return v
        raise ValueError(f"unknown step target {v!r} (expected 'agent.<name>', 'command' or 'fail')")

    def agent_name(self) -> str | None:
        return self.uses[len("agent."):] if self.uses.startswith("agent.") else None


class DoneWhen(BaseModel):
    plan: bool = True
    tests_passed: bool = True
    approved: bool = True
    committed: bool = True

    def waived(self) -> list[str]:
        return [k for k, v in self.model_dump().items() if not v]


class ProjectConfig(BaseModel):
    """Per-project execution preferences declared in the pipeline TOML."""

    auto_merge_below: Literal["off", "low", "medium", "high"] = "off"


    worktree_supported: bool = True
    worktree_default: bool = False
    commit_to_base: bool = False  # integrator commits on the current branch; worktrees forbidden
    cleanup_on_failure: bool = False  # stash leftovers after non-DONE in-place runs (see orchestrator)
    pause_queue_on_failure: bool = False  # pause this workspace's queue after a FAILED run until resumed
    on_failure: list[str] = Field(default_factory=list)  # argv hook on non-DONE runs, before the queue advances
    coder_check: list[str] = Field(default_factory=list)  # optional argv the coder may run via run_check tool
    coder_write_tools: bool = False  # coder may write files incrementally via native write_file tool
    history_max_turns: int = Field(default=0, ge=0)  # within-call compaction bound; 0 = off (between-step trim falls back to 20)
    history_keep_recent: int = Field(default=5, ge=0)  # most recent turns kept uncompacted
    history_tool_result_limit: int = Field(default=1000, ge=0)  # older tool results above this many chars are truncated; 0 disables clearing
    history_tool_result_keep: int = Field(default=500, ge=0)  # chars kept from a truncated tool result
    history_compaction_strategy: Literal["lite", "window", "clear", "summarize", "native", "off"] = "lite"  # within-call strategy
    history_summary_refresh_turns: int = Field(default=10, ge=1)  # aged turns before a summary is rebuilt
    history_summary_max_chars: int = Field(default=30000, ge=0)  # summarizer input cap (0 = no total cap)
    history_summary_model: str | None = None  # summarizer model override (default: run model)
    reasoning_effort: Literal["low", "medium", "high", "xhigh", "max"] | None = None  # project default model setting
    base_branch: str = ""

    @field_validator("base_branch")
    @classmethod
    def _valid_branch(cls, v: str) -> str:
        v = (v or "").strip()
        if v and not __import__("re").fullmatch(r"[A-Za-z0-9][A-Za-z0-9/_.-]*", v):
            raise ValueError(f"invalid base_branch name: {v!r}")
        return v


def effective_base_branch(requested: str, pipeline: "PipelineConfig") -> str:
    """Effective starting branch: explicit request wins over the project default."""
    import re

    eff = (requested or pipeline.project.base_branch or "").strip()
    if eff and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9/_.-]*", eff):
        raise ValueError(f"invalid base branch name: {eff!r}")
    return eff


def effective_worktree(requested: bool, pipeline: "PipelineConfig") -> bool:
    """Resolve worktree use: explicit request OR project default; project can forbid."""
    eff = bool(requested or pipeline.project.worktree_default)
    if eff and pipeline.project.commit_to_base:
        raise ValueError(
            "project commits directly to its current branch (commit_to_base=true): "
            "worktree runs are forbidden")
    if eff and not pipeline.project.worktree_supported:
        raise ValueError(
            "project does not support worktrees (worktree_supported=false in pipeline config)"
        )
    return eff


class PipelineConfig(BaseModel):
    agents: list[AgentDef] = Field(default_factory=list)
    steps: list[StepDef] = Field(default_factory=list)
    done_when: DoneWhen = Field(default_factory=DoneWhen)
    mcp: MCPConfig = Field(default_factory=MCPConfig)
    project: ProjectConfig = Field(default_factory=ProjectConfig)
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_refs(self) -> PipelineConfig:
        if self.project.worktree_default and not self.project.worktree_supported:
            raise ValueError("[project] worktree_default=true requires worktree_supported=true")
        # Implicit default agents: a step may reference agent.<role> without
        # an [[agents]] block; synthesize the built-in default for that role.
        # An explicit block for the same name wins wholesale.
        defined = {a.name for a in self.agents}
        for step in self.steps:
            agent_name = step.agent_name()
            if agent_name and agent_name not in defined and agent_name in ROLES:
                self.agents.append(AgentDef(name=agent_name, role=agent_name))
                defined.add(agent_name)
        names = [a.name for a in self.agents]
        dupes = {n for n in names if names.count(n) > 1}
        if dupes:
            raise ValueError(f"duplicate agent name(s): {', '.join(sorted(dupes))}")
        for step in self.steps:
            agent = step.agent_name()
            if agent and agent not in names:
                raise ValueError(f"step {step.name!r} uses unknown agent {agent!r}")
            if step.retry_from and step.retry_from not in [s.name for s in self.steps]:
                raise ValueError(f"step {step.name!r} retries from unknown step {step.retry_from!r}")
            if step.uses == "command" and not step.argv:
                raise ValueError(f"command step {step.name!r} needs 'argv'")
        return self

    def agent(self, name: str) -> AgentDef:
        for a in self.agents:
            if a.name == name:
                return a
        raise KeyError(name)


def _default_warnings(agents: list[AgentDef]) -> list[str]:
    out = []
    for a in agents:
        tools = a.resolved_tools()
        if a.role in READ_ONLY_ROLES and any(t in tools for t in MUTATION_TOOLS):
            out.append(f"agent {a.name!r} ({a.role}) granted mutation tools {tools}: implementation stays read-only")
    return out


def _default_text() -> str:
    from importlib import resources

    return (resources.files("dev_swarm") / "default_pipeline.toml").read_text()


def _inline_file(base_dir: Path | None, ref: str, owner: str, kind: str) -> str:
    if base_dir is None:
        raise ValueError(f"{owner}: {kind} needs a config file or directory (got built-in default)")
    target = (base_dir / ref).resolve()
    try:
        target.relative_to(base_dir.resolve())
    except ValueError:
        raise ValueError(f"{owner}: {kind} escapes the config directory: {ref!r}")
    if not target.is_file():
        raise ValueError(f"{owner}: {kind} not found: {target}")
    return target.read_text()


PROJECT_FILENAME = "devswarm.toml"


import re as _re

PIPELINE_NAME_RE = _re.compile(r"^[A-Za-z0-9_-]+$")


def list_named_pipelines(workspace_dir: str | Path) -> list[str]:
    """Sorted names of named pipeline files discoverable in a workspace."""
    root = Path(workspace_dir).expanduser()
    names: set[str] = set()
    pipes_dir = root / ".devswarm" / "pipelines"
    if pipes_dir.is_dir():
        names.update(p.stem for p in pipes_dir.glob("*.toml") if p.is_file())
    if root.is_dir():
        names.update(p.name[: -len(".pipeline.toml")]
                     for p in root.glob("*.pipeline.toml") if p.is_file())
    return sorted(n for n in names if PIPELINE_NAME_RE.match(n))


def resolve_pipeline(
    explicit: str | Path | None, workspace_dir: str | Path | None = None,
    pipeline_name: str = "",
) -> tuple[PipelineConfig, str]:
    """Resolve which pipeline to run.

    Precedence: explicit flag > named pipeline > project dir > project
    file > default. Returns (config, source) with source like
    `explicit:<path>`, `named:<path>`, `project:<path>` or `default`.
    Raises ValueError (naming the file) for broken configs.
    """
    if explicit:
        path = str(Path(explicit).expanduser())
        return load_pipeline(path, source=path), f"explicit:{path}"
    if pipeline_name:
        if not PIPELINE_NAME_RE.match(pipeline_name):
            raise ValueError(
                f"invalid pipeline name {pipeline_name!r} (expected [A-Za-z0-9_-]+)")
        if workspace_dir is None:
            raise ValueError(f"pipeline {pipeline_name!r} requires a workspace directory")
        root = Path(workspace_dir).expanduser().resolve()
        candidates = [root / ".devswarm" / "pipelines" / f"{pipeline_name}.toml",
                      root / f"{pipeline_name}.pipeline.toml"]
        for cand in candidates:
            if cand.is_file():
                return load_pipeline(cand, source=str(cand)), f"named:{cand}"
        raise ValueError(
            f"unknown pipeline {pipeline_name!r}; searched: "
            + ", ".join(str(c) for c in candidates))
    if workspace_dir is not None:
        try:
            root = Path(workspace_dir).expanduser().resolve()
        except Exception:
            root = None
        if root is not None:
            project_dir = root / ".devswarm"
            if (project_dir / "pipeline.toml").is_file():
                toml = str(project_dir / "pipeline.toml")
                return load_pipeline(project_dir, source=toml), f"project:{toml}"
            candidate = root / PROJECT_FILENAME
            if candidate.is_file():
                return load_pipeline(candidate, source=str(candidate)), f"project:{candidate}"
    return load_pipeline(None), "default"


def load_pipeline(path: str | Path | None, source: str = "<config>") -> PipelineConfig:
    """Parse + validate a TOML pipeline file or a `.devswarm/` directory.

    Raises ValueError with actionable errors.
    """
    if path is None:
        return _parse(_default_text(), "<default>", None)
    p = Path(path).expanduser()
    if p.is_dir():
        toml = p / "pipeline.toml"
        if not toml.is_file():
            raise ValueError(f"{p}: directory config needs pipeline.toml inside it")
        return _parse(toml.read_text(), str(toml), p.resolve())
    return _parse(p.read_text(), source or str(p), p.parent.resolve())


def _parse(text: str, source: str, base_dir: Path | None) -> PipelineConfig:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{source}: invalid TOML: {exc}") from exc
    try:
        cfg = PipelineConfig.model_validate(data)
    except Exception as exc:
        raise ValueError(f"{source}: invalid pipeline config: {exc}") from exc
    # prompt files: inline content now so downstream only sees plain strings
    for a in cfg.agents:
        if a.system_prompt and a.system_prompt_file:
            raise ValueError(f"{source}: agent {a.name!r} sets both 'system_prompt' and 'system_prompt_file'")
        if a.system_prompt_file:
            a.system_prompt = _inline_file(base_dir, a.system_prompt_file, f"agent {a.name!r}", "system_prompt_file")
    known_servers = set(cfg.mcp.servers)
    for a in cfg.agents:
        for m in a.mcp:
            if m not in known_servers:
                raise ValueError(f"{source}: agent {a.name!r} uses unknown MCP server {m!r}")
    # skills: inline SKILL.md content now so downstream only sees plain strings
    skills_base = base_dir / "skills" if base_dir is not None else None
    for a in cfg.agents:
        docs: dict[str, str] = {}
        for s in a.skills:
            if skills_base is None:
                raise ValueError(f"{source}: agent {a.name!r} skill {s!r} needs a config file or directory")
            skill_file = (skills_base / s / "SKILL.md").resolve()
            try:
                skill_file.relative_to(base_dir.resolve())  # type: ignore[union-attr]
            except ValueError:
                raise ValueError(f"{source}: agent {a.name!r} skill {s!r} escapes the config directory")
            if not skill_file.is_file():
                raise ValueError(f"{source}: agent {a.name!r} skill {s!r} not found: {skill_file} "
                                 f"(expected .devswarm/skills/{s}/SKILL.md)")
            docs[s] = skill_file.read_text()
        a.skill_docs = docs
    cfg.warnings = [*_default_warnings(cfg.agents), *cfg.warnings]
    return cfg
