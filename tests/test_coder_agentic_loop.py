"""Coder write tools (opt-in): bounded writes, git-derived change set."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic_ai import ModelRetry

from dev_swarm import agent_tools
from dev_swarm.agents import coder as coder_mod
from dev_swarm.agents.base import AgentContext
from dev_swarm.models import Plan, RunConfig
from dev_swarm.workspace import Workspace


def _repo(tmp_path: Path) -> Path:
    d = tmp_path / "r"
    d.mkdir()
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "app.py").write_text("VALUE = 1\n")
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


def test_write_tool_present_only_when_enabled(tmp_path: Path):
    assert "write_file" not in agent_tools.build_read_toolset().tools
    with_write = agent_tools.build_read_toolset(write_tools=True)
    assert "write_file" in with_write.tools


def test_write_tool_bounds_and_git_rejection(tmp_path: Path):
    ws = Workspace(str(_repo(tmp_path)))
    ctx = SimpleNamespace(deps=ws)
    out = agent_tools.write_file(ctx, "app.py", "VALUE = 2\n")  # type: ignore[arg-type]
    assert out.startswith("wrote app.py")
    assert (tmp_path / "r" / "app.py").read_text() == "VALUE = 2\n"
    with pytest.raises(ModelRetry):
        agent_tools.write_file(ctx, ".git/config", "x")  # type: ignore[arg-type]
    with pytest.raises(ModelRetry):
        agent_tools.write_file(ctx, "big.py", "x" * 100_001)  # type: ignore[arg-type]


def test_apply_changes_tool_mode_derives_changed_from_git(tmp_path: Path, monkeypatch):
    d = _repo(tmp_path)
    ws = Workspace(str(d))

    def fake_run_agent_llm(ctx, output_type, prompt, default_system):
        # simulate the model writing incrementally via the native tool
        agent_tools.write_file(SimpleNamespace(deps=ws), "app.py", "VALUE = 2\n")
        return coder_mod._CoderLLM(summary="done via tools", edits=[], files={})

    monkeypatch.setattr(coder_mod, "run_agent_llm", fake_run_agent_llm)
    ctx = AgentContext(ws=ws, config=RunConfig(), run_id="r1", task="t",
                       coder_write_tools=True)
    change = coder_mod.apply_changes(ctx, Plan(summary="p"))
    assert change.changed_files == ["app.py"]
    assert change.summary == "done via tools"
    assert not (d / "AGENT_RUN.md").exists()  # no heuristic fallback pollution
