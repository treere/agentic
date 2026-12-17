"""Config directory + MCP (P+)."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from dev_swarm.agents.base import run_agent_llm
from dev_swarm.cli import main as cli_main
from dev_swarm.config import MCPServerDef, load_pipeline, resolve_pipeline
from dev_swarm.mcp import MCPServerFactory

DIR_MIN = """
[[agents]]
name = "doer"
role = "tester"
system_prompt_file = "agents/custom.md"

[[steps]]
name = "{step}"
uses = "agent.doer"
argv = ["true"]

[done_when]
plan = false
tests_passed = true
approved = false
committed = false
"""


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    d = tmp_path / "repo"
    d.mkdir()
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "README.md").write_text("hi\n")
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


def write_dir_config(ws: Path, step: str = "step-dir", prompt: str = "from file") -> Path:
    d = ws / ".devswarm"
    (d / "agents").mkdir(parents=True)
    (d / "agents" / "custom.md").write_text(prompt + "\n")
    (d / "pipeline.toml").write_text(DIR_MIN.format(step=step))
    return d


def test_dir_beats_file_beats_default(git_repo: Path, tmp_path: Path):
    (git_repo / "devswarm.toml").write_text(
        '[[agents]]\nname = "f"\nrole = "tester"\n\n'
        '[[steps]]\nname = "step-file"\nuses = "agent.f"\nargv = ["true"]\n\n'
        "[done_when]\nplan = false\ntests_passed = true\napproved = false\ncommitted = false\n"
    )
    write_dir_config(git_repo, step="step-dir")
    pipeline, source = resolve_pipeline(None, str(git_repo))
    assert source.startswith("project:") and ".devswarm/pipeline.toml" in source
    assert pipeline.steps[0].name == "step-dir"
    # explicit beats dir
    exp = tmp_path / "exp.toml"
    exp.write_text(
        '[[agents]]\nname = "e"\nrole = "tester"\n\n'
        '[[steps]]\nname = "step-exp"\nuses = "agent.e"\nargv = ["true"]\n\n'
        "[done_when]\nplan = false\ntests_passed = true\napproved = false\ncommitted = false\n"
    )
    pipeline2, source2 = resolve_pipeline(str(exp), str(git_repo))
    assert source2.startswith("explicit:")
    assert pipeline2.steps[0].name == "step-exp"


def test_prompt_file_conflict_and_missing(git_repo: Path):
    d = git_repo / ".devswarm"
    (d / "agents").mkdir(parents=True)
    bad = d / "pipeline.toml"
    bad.write_text(
        '[[agents]]\nname = "a"\nrole = "tester"\n'
        'system_prompt = "inline"\nsystem_prompt_file = "agents/x.md"\n'
    )
    with pytest.raises(ValueError, match="both"):
        load_pipeline(d)
    bad.write_text(
        '[[agents]]\nname = "a"\nrole = "tester"\nsystem_prompt_file = "agents/nope.md"\n'
    )
    with pytest.raises(ValueError, match="not found"):
        load_pipeline(d)
    bad.write_text(
        '[[agents]]\nname = "a"\nrole = "tester"\nsystem_prompt_file = "../escape.md"\n'
    )
    with pytest.raises(ValueError, match="escapes"):
        load_pipeline(d)


def test_mcp_validation(tmp_path: Path):
    good = tmp_path / "mcp.toml"
    good.write_text(
        '[[agents]]\nname = "coder"\nrole = "coder"\nmcp = ["gh"]\n\n'
        '[mcp.servers.gh]\nurl = "http://localhost:9999/mcp"\ntools = ["list_issues"]\n'
    )
    cfg = load_pipeline(good)
    assert cfg.mcp.servers["gh"].url == "http://localhost:9999/mcp"
    bad = tmp_path / "mcp-bad.toml"
    bad.write_text('[[agents]]\nname = "coder"\nrole = "coder"\nmcp = ["ghost"]\n')
    with pytest.raises(ValueError, match="unknown MCP server"):
        load_pipeline(bad)
    neither = tmp_path / "mcp-neither.toml"
    neither.write_text('[mcp.servers.x]\n')
    with pytest.raises(ValueError, match="exactly one"):
        load_pipeline(neither)


class FakeToolset:
    def __init__(self):
        self.pred = None

    def filtered(self, fn):
        self.pred = fn
        return self


def test_allowlist_enforced_at_seam():
    ts = MCPServerFactory.apply_allowlist(FakeToolset(), MCPServerDef(url="http://x", tools=["a", "b"]))
    assert ts.pred(None, SimpleNamespace(name="a")) is True
    assert ts.pred(None, SimpleNamespace(name="evil")) is False
    plain = FakeToolset()
    assert MCPServerFactory.apply_allowlist(plain, MCPServerDef(url="http://x")) is plain


def test_mcp_skipped_without_model_records_warning():
    from dev_swarm.models import RunConfig
    from dev_swarm.workspace import Workspace
    import tempfile

    ctx = SimpleNamespace(
        step=None, agent_def=SimpleNamespace(mcp=["gh"], model=None, system_prompt=""),
        config=RunConfig(model=None), runtime_warnings=[],
    )
    out = run_agent_llm(ctx, SimpleNamespace, "hi", "default")  # type: ignore[arg-type]
    assert out is None
    assert any("mcp" in w.lower() for w in ctx.runtime_warnings)


def test_step_model_reaches_mcp_servers():
    """Step model is honored on the MCP path (fake factory, no network)."""
    calls = {}

    class RecFactory(MCPServerFactory):
        def build_transport(self, name, definition):
            calls["server"] = name
            raise _NoLive("stop before network")

    class _NoLive(Exception):
        pass

    import dev_swarm.agents.base as base_mod

    real = base_mod.MCP_FACTORY
    base_mod.MCP_FACTORY = RecFactory()
    try:
        ctx = SimpleNamespace(
            step=SimpleNamespace(model="step-model"),
            agent_def=SimpleNamespace(mcp=["gh"], model="agent-model", system_prompt=""),
            config=SimpleNamespace(model="run-model"),
            runtime_warnings=[],
            mcp_servers={"gh": SimpleNamespace(url="http://x", tools=[])},
        )
        with pytest.raises(Exception, match="stop before network"):
            run_agent_llm(ctx, SimpleNamespace, "hi", "default")  # type: ignore[arg-type]
    finally:
        base_mod.MCP_FACTORY = real
    assert calls.get("server") == "gh"


def test_init_scaffolds_directory(git_repo: Path):
    assert cli_main(["init", "--dir", str(git_repo)]) == 0
    d = git_repo / ".devswarm"
    assert (d / "pipeline.toml").is_file()
    # minimal default: single file, implicit agents (no prompt copies)
    assert sorted(p.name for p in d.rglob("*") if p.is_file()) == ["pipeline.toml"]
    assert cli_main(["validate-config", str(d)]) == 0
    assert cli_main(["init", "--dir", str(git_repo)]) == 1  # refuse overwrite
    assert cli_main(["init", "--dir", str(git_repo), "--force"]) == 0


def test_init_refuses_when_single_file_exists(git_repo: Path):
    (git_repo / "devswarm.toml").write_text("# legacy\n")
    assert cli_main(["init", "--dir", str(git_repo)]) == 1


def test_skill_attached_and_injected(git_repo: Path):
    from dev_swarm.agents.base import run_agent_llm

    d = git_repo / ".devswarm"
    (d / "skills" / "ponytail").mkdir(parents=True)
    (d / "skills" / "ponytail" / "SKILL.md").write_text("# Ponytail\nBe lazy.\n")
    (d / "pipeline.toml").write_text(
        '[[agents]]\nname = "coder"\nrole = "coder"\nskills = ["ponytail"]\n'
    )
    cfg = load_pipeline(d)
    assert cfg.agents[0].skill_docs == {"ponytail": "# Ponytail\nBe lazy.\n"}
    # injection happens on the LLM path; capture the final system prompt
    import dev_swarm.agents.base as base_mod

    seen = {}
    real_try = base_mod.try_llm

    def fake_try(output_type, system, prompt, model, session_id=None, usage_sink=None, **kwargs):
        seen["system"] = system
        return None

    base_mod.try_llm = fake_try  # type: ignore[assignment]
    try:
        ctx = SimpleNamespace(
            step=SimpleNamespace(model="m", mcp=None),
            agent_def=cfg.agents[0], config=SimpleNamespace(model="m"),
            runtime_warnings=[], mcp_servers={},
        )
        assert run_agent_llm(ctx, SimpleNamespace, "do it", "base prompt") is None
    finally:
        base_mod.try_llm = real_try
    assert "# Skills" in seen["system"]
    assert "## Skill: ponytail" in seen["system"]
    assert "Be lazy." in seen["system"]
    assert seen["system"].startswith("base prompt")


def test_skill_missing_rejected(git_repo: Path):
    d = git_repo / ".devswarm"
    d.mkdir(parents=True)
    (d / "pipeline.toml").write_text(
        '[[agents]]\nname = "coder"\nrole = "coder"\nskills = ["ghost"]\n'
    )
    with pytest.raises(ValueError, match="ghost"):
        load_pipeline(d)
