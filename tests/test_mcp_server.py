"""MCP control server: ControlPlane handlers + in-process protocol client."""

from __future__ import annotations

import asyncio
import json
import subprocess
import time
from pathlib import Path

import pytest

from dev_swarm.cli import build_parser
from dev_swarm.config import load_pipeline
from dev_swarm.executor import Executor
from dev_swarm.mcp_server import ControlPlane, create_mcp_server
from dev_swarm.store import RunStore

PLAN_ONLY = """
[[agents]]
name = "planner"
role = "planner"

[[steps]]
name = "plan"
uses = "agent.planner"

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
"""


def _repo(tmp_path: Path) -> Path:
    d = tmp_path / "repo"
    d.mkdir()
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "R").write_text("x\n")
    cfg_dir = d / ".devswarm"
    cfg_dir.mkdir()
    (cfg_dir / "pipeline.toml").write_text(PLAN_ONLY)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


def _plane(tmp_path: Path, repo: Path) -> tuple[ControlPlane, RunStore]:
    store = RunStore(tmp_path / "mcp.db")
    ex = Executor(store, pipeline=load_pipeline(repo / ".devswarm" / "pipeline.toml"))
    return ControlPlane(store, ex, [str(tmp_path)]), store


def _wait_outcome(store: RunStore, run_id: str, timeout: float = 60.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        row = store.get_run(run_id)
        if row and row["outcome"] not in ("RUNNING", "QUEUED"):
            return row
        time.sleep(0.2)
    raise AssertionError(f"run {run_id} never finished")


def test_projects_and_submit_flow(tmp_path: Path):
    repo = _repo(tmp_path)
    plane, store = _plane(tmp_path, repo)
    projects = plane.projects_list()
    mine = [p for p in projects if p["path"] == str(repo.resolve())]
    assert mine and mine[0]["has_config"] is True and mine[0]["runs"] == 0

    submitted = plane.run_submit("hello plan", str(repo))
    row = _wait_outcome(store, submitted["run_id"])
    assert row["outcome"] == "DONE"
    status = plane.run_status(submitted["run_id"])
    assert status["outcome"] == "DONE" and status["active"] is False
    assert status["project_id"] == mine[0]["id"]
    events = plane.run_events(submitted["run_id"])
    assert events and events[0]["kind"] == "submitted"
    assert any(e["kind"] == "step" for e in events)
    runs = plane.project_runs(project_id=mine[0]["id"])
    assert [r["run_id"] for r in runs] == [submitted["run_id"]]
    stats = plane.stats_summary()
    assert stats["runs"] >= 1 and stats["by_outcome"].get("DONE", 0) >= 1


def test_control_plane_errors(tmp_path: Path):
    repo = _repo(tmp_path)
    plane, store = _plane(tmp_path, repo)
    none_root = tmp_path / "only"
    none_root.mkdir()
    store_none = RunStore(tmp_path / "none.db")
    plane_none = ControlPlane(store_none, plane.executor, [str(none_root)])
    with pytest.raises(ValueError, match="allowed roots"):
        plane_none.run_submit("x", str(repo))
    with pytest.raises(ValueError, match="not a git repository"):
        plane.run_submit("x", str(tmp_path))
    with pytest.raises(ValueError, match="unknown run id"):
        plane.run_status("nope123")
    with pytest.raises(ValueError, match="unknown project id"):
        plane.project_runs(project_id="deadbeefcafe")
    _seed_done(store)
    with pytest.raises(ValueError, match="no committed branch"):
        plane.run_diff("r-done")
    plane.executor.shutdown()


def _seed_done(store: RunStore) -> str:
    store.create_run("r-done", "t", "/somewhere")
    store.update_run("r-done", {"outcome": "DONE", "phase": "done"})
    return "r-done"


def test_retry_and_cancel(tmp_path: Path):
    repo = _repo(tmp_path)
    cfg = repo / ".devswarm" / "pipeline.toml"
    sleep_cfg = tmp_path / "sleep.toml"
    sleep_cfg.write_text(PLAN_ONLY.replace(
        'uses = "agent.planner"',
        'uses = "command"\nargv = ["sleep", "30"]\nname')
    )
    # simpler: build a one-step command pipeline for the cancel check
    sleep_cfg.write_text("""
[[steps]]
name = "wait"
uses = "command"
argv = ["sleep", "30"]
on_fail = "abort"

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
""")
    store = RunStore(tmp_path / "rc.db")
    ex = Executor(store, pipeline=load_pipeline(sleep_cfg))
    plane = ControlPlane(store, ex, [str(tmp_path)])
    slow = plane.run_submit("slow", str(repo))["run_id"]
    deadline = time.time() + 15
    while time.time() < deadline and not ex.is_active(slow):
        time.sleep(0.2)
    assert ex.is_active(slow)
    assert plane.run_cancel(slow)["status"] == "cancelling"
    row = _wait_outcome(store, slow)
    assert row["outcome"] == "CANCELLED"
    with pytest.raises(ValueError, match="already terminal"):
        plane.run_cancel(slow)
    ex.shutdown()

    # retry a finished plan-only run
    plane2, store2 = _plane(tmp_path, repo)
    first = plane2.run_submit("again", str(repo))["run_id"]
    _wait_outcome(store2, first)
    second = plane2.run_retry(first)["run_id"]
    assert second != first
    assert _wait_outcome(store2, second)["outcome"] == "DONE"
    plane2.executor.shutdown()


def test_mcp_protocol_roundtrip(tmp_path: Path):
    repo = _repo(tmp_path)
    cfg = repo / ".devswarm" / "pipeline.toml"
    server = create_mcp_server(tmp_path / "proto.db", allowed_roots=[str(tmp_path)],
                               config_path=str(cfg))

    async def main():
        from mcp.client._memory import InMemoryTransport
        from mcp.client.session import ClientSession

        async with InMemoryTransport(server) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                names = {t.name for t in tools.tools}
                assert {"projects_list", "run_submit", "run_status", "run_events",
                        "run_retry", "run_cancel", "run_diff", "stats_summary"} <= names
                def payload(res):
                    sc = getattr(res, "structured_content", None)
                    if sc is None:
                        sc = getattr(res, "structuredContent", None)
                    if sc is not None:
                        return sc.get("result", sc) if isinstance(sc, dict) else sc
                    return json.loads(res.content[0].text)

                projects = payload(await session.call_tool("projects_list", {}))
                assert any(p["path"] == str(repo.resolve()) for p in projects)
                submitted = payload(await session.call_tool(
                    "run_submit", {"task": "proto run", "workspace": str(repo)}))
                run_id = submitted["run_id"]
                deadline = time.time() + 60
                status = {}
                while time.time() < deadline:
                    status = payload(await session.call_tool("run_status", {"run_id": run_id}))
                    if status["outcome"] not in ("RUNNING", "QUEUED"):
                        break
                    await asyncio.sleep(0.3)
                assert status["outcome"] == "DONE"
                resources = await session.list_resources()
                uris = {str(r.uri) for r in resources.resources}
                assert "devswarm://projects" in uris

    asyncio.run(main())
    server._devswarm_plane.executor.shutdown()


def test_cli_mcp_parser_and_script_entry(tmp_path: Path):
    parser = build_parser()
    args = parser.parse_args(["mcp", "--db", "x.db", "--allowed-root", "/a",
                              "--allowed-root", "/b", "--transport", "http",
                              "--host", "0.0.0.0", "--port", "9999"])
    assert args.cmd == "mcp"
    assert args.db == "x.db" and args.allowed_root == ["/a", "/b"]
    assert args.transport == "http" and args.host == "0.0.0.0" and args.port == 9999
    import tomllib

    data = tomllib.loads(Path("pyproject.toml").read_text())
    assert data["project"]["scripts"]["dev-swarm-mcp"] == "dev_swarm.mcp_server:main"
    assert any(d.startswith("mcp") for d in data["project"]["dependencies"])
