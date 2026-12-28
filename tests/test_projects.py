"""Project workspace UI backend: discovery + workspace filter."""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient

from dev_swarm.service import _project_id, _runs_feed, create_app
from dev_swarm.store import RunStore


def _repo(path: Path, config: bool = False) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    (path / ".git").mkdir(exist_ok=True)
    if config:
        d = path / ".devswarm"
        d.mkdir(exist_ok=True)
        (d / "pipeline.toml").write_text("# cfg\n")
    return path


def _root_with_repos(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    _repo(root / "repoA", config=True)
    _repo(root / "sub" / "repoB")
    _repo(root / "deep" / "deeper" / "repoC")  # depth 3: beyond scan bound
    (root / "plain").mkdir(parents=True)
    return root


def _seed(store: RunStore, run_id: str, ws: str, outcome: str = "DONE") -> None:
    store.create_run(run_id, f"task {run_id}", ws)
    store.update_run(run_id, {"outcome": outcome, "phase": "done" if outcome == "DONE" else "failed",
                              "finished_at": "2026-01-01T00:00:00+00:00"})


def test_projects_merges_scan_and_history(tmp_path: Path):
    root = _root_with_repos(tmp_path)
    client = TestClient(create_app(tmp_path / "p.db", allowed_roots=[str(root)]))
    store: RunStore = client.app.state.store
    _seed(store, "r-old", "/outside/oldproj")

    resp = client.get("/projects")
    assert resp.status_code == 200, resp.text
    projects = {p["path"]: p for p in resp.json()}
    a_path = str((root / "repoA").resolve())
    b_path = str((root / "sub" / "repoB").resolve())
    assert a_path in projects and b_path in projects
    assert str((root / "plain").resolve()) not in projects
    assert not any("repoC" in p for p in projects)

    a = projects[a_path]
    assert a["id"] == hashlib.sha1(a_path.encode()).hexdigest()[:12] == _project_id(a_path)
    assert a["has_config"] is True and a["config_source"].endswith(".devswarm/pipeline.toml")
    assert a["runs"] == 0 and a["last_outcome"] is None and a["in_allowlist"] is True

    old = projects["/outside/oldproj"]
    assert old["runs"] == 1 and old["last_outcome"] == "DONE"
    assert old["missing"] is True and old["in_allowlist"] is False
    # projects with runs sort before zero-run projects
    names = [p["name"] for p in resp.json()]
    assert names[0] == "oldproj"


def test_projects_history_only_without_roots(tmp_path: Path):
    root = _root_with_repos(tmp_path)
    client = TestClient(create_app(tmp_path / "p2.db"))  # no allowed roots
    store: RunStore = client.app.state.store
    _seed(store, "r-hist", str((root / "repoB").resolve()))
    projects = client.get("/projects").json()
    paths = [p["path"] for p in projects]
    assert str((root / "repoB").resolve()) in paths
    assert str((root / "repoA").resolve()) not in paths  # no scan without roots


def test_runs_workspace_filter_is_exact(tmp_path: Path):
    root = _root_with_repos(tmp_path)
    client = TestClient(create_app(tmp_path / "p3.db", allowed_roots=[str(root)]))
    store: RunStore = client.app.state.store
    a_path = str((root / "repoA").resolve())
    b_path = str((root / "sub" / "repoB").resolve())
    _seed(store, "ra", a_path)
    _seed(store, "rb", b_path, outcome="FAILED")

    all_runs = client.get("/runs").json()
    assert {r["run_id"] for r in all_runs} == {"ra", "rb"}
    only_a = client.get("/runs", params={"workspace": a_path}).json()
    assert [r["run_id"] for r in only_a] == ["ra"]
    assert only_a[0]["project_id"] == _project_id(a_path)
    # partial path must not substring-match (exact semantics)
    assert client.get("/runs", params={"workspace": a_path[:20]}).json() == []
    detail = client.get("/runs/ra").json()
    assert detail["project_id"] == _project_id(a_path)


def test_runs_feed_workspace_filter(tmp_path: Path):
    root = _root_with_repos(tmp_path)
    store = RunStore(tmp_path / "p4.db")
    a_path = str((root / "repoA").resolve())
    b_path = str((root / "sub" / "repoB").resolve())
    _seed(store, "ra", a_path)
    _seed(store, "rb", b_path, outcome="FAILED")

    async def first_chunk() -> str:
        gen = _runs_feed(store, poll_interval=0.01, workspace=a_path)
        return await gen.__anext__()

    body = asyncio.run(first_chunk())
    payload = json.loads(body.removeprefix("data: ").strip())
    assert [r["run_id"] for r in payload["runs"]] == ["ra"]


def test_ui_project_hooks(tmp_path: Path):
    client = TestClient(create_app(tmp_path / "p5.db"))
    html = client.get("/").text
    assert 'id="navProjects"' in html and 'id="fProject"' in html and 'id="projectChip"' in html
    assert 'id="fModel"' in html and 'id="fTaskKind"' in html  # submit parity: model/task-kind overrides exposed
    js = client.get("/app.js").text
    assert "showProjects" in js and "showProject" in js
    assert "newTaskBtn" in js and "openSubmit" in js
    assert "/projects" in js and "workspace=" in js
