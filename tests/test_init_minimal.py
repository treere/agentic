"""Minimal init scaffold + implicit default agents."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from dev_swarm.cli import main as cli_main
from dev_swarm.config import load_pipeline
from dev_swarm.models import RunConfig
from dev_swarm.orchestrator import run_pipeline


def _repo(tmp_path: Path) -> Path:
    d = tmp_path / "repo"
    d.mkdir()
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "test_ok.py").write_text("def test_ok():\n    assert True\n")
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


def test_init_defaults_to_cwd_minimal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    repo = _repo(tmp_path)
    monkeypatch.chdir(repo)
    assert cli_main(["init"]) == 0
    dest = repo / ".devswarm"
    assert sorted(p.name for p in dest.rglob("*") if p.is_file()) == ["pipeline.toml"]
    assert cli_main(["validate-config", str(dest)]) == 0


def test_init_full_restores_verbose_scaffold(tmp_path: Path):
    repo = _repo(tmp_path)
    assert cli_main(["init", "--dir", str(repo), "--full"]) == 0
    dest = repo / ".devswarm"
    assert sorted(p.stem for p in (dest / "agents").glob("*.md")) == [
        "coder", "integrator", "planner", "reviewer", "tester"]
    assert (dest / "skills" / "example" / "SKILL.md").is_file()
    assert cli_main(["validate-config", str(dest)]) == 0


def test_implicit_agents_and_explicit_override(tmp_path: Path):
    cfg = tmp_path / "pipe.toml"
    cfg.write_text("""
[[steps]]
name = "plan"
uses = "agent.planner"

[[steps]]
name = "implement"
uses = "agent.coder"
""")
    loaded = load_pipeline(cfg)
    assert {a.name for a in loaded.agents} == {"planner", "coder"}
    assert {a.role for a in loaded.agents} == {"planner", "coder"}

    cfg.write_text("""
[[agents]]
name = "coder"
role = "coder"
model = "openai:gpt-4o-mini"

[[steps]]
name = "plan"
uses = "agent.planner"

[[steps]]
name = "implement"
uses = "agent.coder"
""")
    loaded = load_pipeline(cfg)
    coder = loaded.agent("coder")
    assert coder.model == "openai:gpt-4o-mini"
    assert loaded.agent("planner").model is None  # implicit default untouched


def test_unknown_nonrole_agent_still_rejected(tmp_path: Path):
    cfg = tmp_path / "pipe.toml"
    cfg.write_text("""
[[steps]]
name = "plan"
uses = "agent.planer"
""")
    with pytest.raises(ValueError, match="unknown agent"):
        load_pipeline(cfg)


def test_minimal_scaffold_runs_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    repo = _repo(tmp_path)
    monkeypatch.chdir(repo)
    assert cli_main(["init"]) == 0
    pipeline = load_pipeline(repo / ".devswarm")
    result = run_pipeline("smoke the minimal setup", str(repo), RunConfig(), pipeline)
    assert result.outcome == "DONE", result.error
    assert result.integration and result.integration.committed
    assert result.plan is not None
