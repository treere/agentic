"""Project memory layer + production hardening (redaction, trim, budget, health)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from dev_swarm import agent_tools
from dev_swarm.memory import build_digest
from dev_swarm.observability import add_secret
from dev_swarm.orchestrator import _trim_history
from dev_swarm.store import RunStore
from dev_swarm.workspace import Workspace


def _repo(tmp_path: Path, name: str = "r") -> Path:
    d = tmp_path / name
    d.mkdir(parents=True)
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "f.txt").write_text("x\n")
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


# -- memory store -----------------------------------------------------------------

def test_memory_crud_isolation_and_search(tmp_path: Path):
    store = RunStore(tmp_path / "db.sqlite")
    ws1, ws2 = "/tmp/proj-one", "/tmp/proj-two"
    store.add_memory(ws1, "parser must handle CRLF line endings", ["parser"], "run1")
    store.add_memory(ws1, "deploy uses blue/green", ["ops"], "run2")
    store.add_memory(ws2, "parser secrets do not leak", ["parser"], "run3")

    mine = store.list_memory(ws1)
    assert len(mine) == 2 and all(e["workspace_dir"] == ws1 for e in mine)
    assert mine[0]["content"].startswith("deploy")  # newest first

    hits = store.search_memory(ws1, "fix the parser CRLF handling")
    assert hits and hits[0]["content"].startswith("parser must handle CRLF")
    assert store.search_memory(ws1, "unrelated zebra quantum") == []


def test_digest_recalls_relevant_memory_only(tmp_path: Path):
    repo = _repo(tmp_path)
    store = RunStore(tmp_path / "db.sqlite")
    ws = str(repo.resolve())
    store.add_memory(ws, "RELEVANTMEMO always run parser tests with -x", ["parser"])
    for i in range(5):
        store.add_memory(ws, f"filler entry number {i} about cooking recipes", ["misc"])
    digest = build_digest(store, ws, task="fix the parser bug")
    assert "RELEVANTMEMO" in digest
    assert "cooking recipes" not in digest


def test_remember_tool_records_via_writer(tmp_path: Path):
    captured: dict = {}

    def writer(content, tags):
        captured["content"] = content
        captured["tags"] = tags
        return 7

    remember = agent_tools.make_remember_tool(writer)
    ctx = SimpleNamespace(deps=Workspace(str(_repo(tmp_path))))
    assert remember(ctx, "  use pytest -x for parser  ", "parser, fast") == "remembered (entry 7)"
    assert captured == {"content": "use pytest -x for parser", "tags": ["parser", "fast"]}
    with pytest.raises(ValueError, match="must not be empty"):
        remember(ctx, "   ")


# -- hardening ------------------------------------------------------------------------

def test_read_tools_redact_secrets(tmp_path: Path):
    ws_dir = _repo(tmp_path)
    secret = "supersecretvalue99"
    add_secret(secret)
    (ws_dir / "notes.txt").write_text(f"the key is {secret} ok\n")
    ctx = SimpleNamespace(deps=Workspace(str(ws_dir)))
    out = agent_tools.read_file(ctx, "notes.txt")  # type: ignore[arg-type]
    assert secret not in out and "***REDACTED***" in out
    ghits = agent_tools.grep(ctx, "supersecretvalue99")  # type: ignore[arg-type]
    assert secret not in ghits


class ModelRequest:
    def __init__(self, tag: int):
        self.tag = tag


class ModelResponse:
    def __init__(self, tag: int):
        self.tag = tag


def test_trim_history_keeps_first_and_recent_turns_intact():
    hist: list = []
    for turn in range(30):
        hist.append(ModelRequest(turn))
        hist.append(ModelResponse(turn))
    _trim_history(hist, max_turns=20)
    assert len(hist) == 40  # first turn + 19 most recent
    assert hist[0].tag == 0 and isinstance(hist[0], ModelRequest)
    assert hist[-2].tag == 29 and isinstance(hist[-1], ModelResponse)
    # pairing intact: requests/responses alternate
    for i in range(0, len(hist), 2):
        assert isinstance(hist[i], ModelRequest) and isinstance(hist[i + 1], ModelResponse)
        assert hist[i].tag == hist[i + 1].tag


def test_daily_token_budget_blocks_submit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from dev_swarm.config import load_pipeline
    from dev_swarm.executor import Executor

    repo = _repo(tmp_path)
    store = RunStore(tmp_path / "db.sqlite")
    ws = str(repo.resolve())
    store.create_run("seed", "t", ws)
    store.append_event("seed", "step", {"step": "x", "ok": True,
                                        "tokens_in": 500, "tokens_out": 400})
    assert store.tokens_today(ws) == 900

    monkeypatch.setenv("DEV_SWARM_DAILY_TOKEN_BUDGET", "100")
    ex = Executor(store, pipeline=load_pipeline(None))
    try:
        with pytest.raises(ValueError, match="daily token budget"):
            ex.submit("another", str(repo))
    finally:
        ex.shutdown()

    monkeypatch.delenv("DEV_SWARM_DAILY_TOKEN_BUDGET")
    ex2 = Executor(store, pipeline=load_pipeline(None))
    try:
        run_id = ex2.submit("another", str(repo))  # no budget env -> allowed
        assert run_id
    finally:
        ex2.shutdown()


def test_health_endpoint(tmp_path: Path):
    from fastapi.testclient import TestClient

    from dev_swarm.service import create_app

    app = create_app(tmp_path / "db.sqlite", auth_token="sekrit")
    client = TestClient(app, raise_server_exceptions=False)
    resp = client.get("/health")  # open even with token configured
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok" and body["version"] and "active_runs" in body
    app.state.executor.shutdown()


def test_mcp_memory_list_isolation(tmp_path: Path):
    from dev_swarm.executor import Executor
    from dev_swarm.mcp_server import ControlPlane

    repo = _repo(tmp_path)
    store = RunStore(tmp_path / "db.sqlite")
    plane = ControlPlane(store, Executor(store), [str(tmp_path)])
    try:
        store.add_memory(str(repo.resolve()), "note for this repo", [], "r1")
        store.add_memory("/tmp/other-repo", "foreign note", [], "r2")
        entries = plane.memory_list(workspace=str(repo))
        assert [e["content"] for e in entries] == ["note for this repo"]
    finally:
        plane.executor.shutdown()
