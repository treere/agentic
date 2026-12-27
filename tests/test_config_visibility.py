"""Configuration visibility: effective-config endpoint, CLI show, dashboard card."""

from __future__ import annotations

import subprocess
from pathlib import Path

from dev_swarm.cli import main as cli_main

PIPELINE = """
[[agents]]
name = "planner"
role = "planner"
system_prompt_file = "agents/planner.md"
skills = ["demo"]

[[steps]]
name = "plan"
uses = "agent.planner"

[done_when]
plan = true
tests_passed = false
approved = false
committed = false
"""

NAMED = """
[[steps]]
name = "named-plan"
uses = "agent.planner"

[done_when]
plan = true
tests_passed = false
approved = false
committed = false
"""


def _repo(tmp_path: Path) -> Path:
    d = tmp_path / "r"
    (d / ".devswarm" / "agents").mkdir(parents=True)
    (d / ".devswarm" / "skills" / "demo").mkdir(parents=True)
    (d / ".devswarm" / "pipelines").mkdir(parents=True)
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "f.txt").write_text("x\n")
    (d / ".devswarm" / "pipeline.toml").write_text(PIPELINE)
    (d / ".devswarm" / "agents" / "planner.md").write_text(
        "Be concise and careful.\napi_key = sk-secretvalue123\n")
    (d / ".devswarm" / "skills" / "demo" / "SKILL.md").write_text("# Demo skill\nmarker-skill-content\n")
    (d / ".devswarm" / "pipelines" / "bugfix.toml").write_text(NAMED)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


def _project_id(client, repo: Path) -> str:
    projects = client.get("/projects").json()
    mine = [p for p in projects if p["path"] == str(repo.resolve())]
    assert mine
    return mine[0]["id"]


def test_service_config_endpoint_redacts_and_lists_files(tmp_path: Path):
    from fastapi.testclient import TestClient

    from dev_swarm.service import create_app

    repo = _repo(tmp_path)
    app = create_app(tmp_path / "db.sqlite", allowed_roots=[str(tmp_path)])
    client = TestClient(app, raise_server_exceptions=False)
    try:
        pid = _project_id(client, repo)
        resp = client.get(f"/projects/{pid}/config")
        assert resp.status_code == 200
        body = resp.json()
        assert body["source"].startswith("project:")
        assert body["config"]["agents"][0]["name"] == "planner"
        assert "Be concise" in body["config"]["agents"][0]["system_prompt"]
        raw = resp.text
        assert "sk-secretvalue123" not in raw  # prompt secret redacted everywhere
        paths = [f["path"] for f in body["files"]]
        assert ".devswarm/pipeline.toml" in paths
        assert ".devswarm/agents/planner.md" in paths
        assert ".devswarm/skills/demo/SKILL.md" in paths
        named = client.get(f"/projects/{pid}/config?pipeline_name=bugfix")
        assert named.status_code == 200
        assert named.json()["source"].startswith("named:")
        assert named.json()["config"]["steps"][0]["name"] == "named-plan"
        assert client.get(f"/projects/{pid}/config?pipeline_name=nope").status_code == 422
    finally:
        app.state.executor.shutdown()


def test_service_config_endpoint_token_gated(tmp_path: Path):
    from fastapi.testclient import TestClient

    from dev_swarm.service import create_app

    repo = _repo(tmp_path)
    app = create_app(tmp_path / "db2.sqlite", allowed_roots=[str(tmp_path)], auth_token="sekrit")
    client = TestClient(app, raise_server_exceptions=False)
    try:
        # obtain id via authenticated list first
        projects = client.get("/projects", headers={"X-DevSwarm-Token": "sekrit"}).json()
        pid = [p for p in projects if p["path"] == str(repo.resolve())][0]["id"]
        assert client.get(f"/projects/{pid}/config").status_code == 401
        assert client.get(f"/projects/{pid}/config",
                          headers={"X-DevSwarm-Token": "sekrit"}).status_code == 200
    finally:
        app.state.executor.shutdown()


def test_cli_config_summary_and_raw(tmp_path: Path, capsys):
    repo = _repo(tmp_path)
    assert cli_main(["config", "--dir", str(repo)]) == 0
    out = capsys.readouterr().out
    assert "Source: project:" in out
    assert "planner (planner)" in out
    assert "Component files" in out and ".devswarm/agents/planner.md" in out
    assert "sk-secretvalue123" not in out  # summary redacts prompt lines

    assert cli_main(["config", "--dir", str(repo), "--raw"]) == 0
    raw = capsys.readouterr().out
    assert "===== .devswarm/agents/planner.md =====" in raw
    assert "marker-skill-content" in raw
    assert "sk-secretvalue123" not in raw


def test_ui_config_card_present():
    app_js = Path("dev_swarm/ui/app.js").read_text()
    assert "loadConfig" in app_js and "configBody" in app_js
    assert "configPipeline" in app_js
