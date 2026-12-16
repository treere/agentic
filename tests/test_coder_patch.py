"""Coder patch edits: targeted find/replace keeps diffs minimal."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

import dev_swarm.agents.coder as coder_mod
from dev_swarm.agents.coder import PatchEdit, _CoderLLM, apply_changes, apply_patch
from dev_swarm.models import Plan, RunConfig
from dev_swarm.workspace import Workspace


def test_apply_patch_unique_only():
    assert apply_patch("aXbXc", "Xb", "Y") == "aYXc"
    with pytest.raises(RuntimeError, match="not found"):
        apply_patch("abc", "zzz", "Y")
    with pytest.raises(RuntimeError, match="not unique"):
        apply_patch("aXbXc", "X", "Y")


def test_coder_applies_edits_and_new_files(tmp_path: Path, monkeypatch):
    ws = Workspace(tmp_path)
    (tmp_path / "index.html").write_text("<html>\n<body>\n<h1>Hi</h1>\n</body>\n</html>\n")

    def fake_run(ctx, output_type, prompt, default):
        assert output_type is _CoderLLM
        assert "edits" in prompt and "find" in prompt
        return _CoderLLM(
            summary="patch + new test",
            files={"tests/test_new.py": "def test_x():\n    assert 1 == 1\n"},
            edits=[PatchEdit(path="index.html", find="<h1>Hi</h1>",
                             replace="<h1>Hi</h1>\n<p>patched</p>")],
        )

    monkeypatch.setattr(coder_mod, "run_agent_llm", fake_run)
    ctx = SimpleNamespace(ws=ws, config=RunConfig(), run_id="r1", task="t",
                          agent_def=None, step=None, mcp_servers={}, memory_digest="")
    change = apply_changes(ctx, Plan(summary="s"))  # type: ignore[arg-type]
    text = (tmp_path / "index.html").read_text()
    assert "<p>patched</p>" in text and "<h1>Hi</h1>" in text
    assert (tmp_path / "tests" / "test_new.py").is_file()
    assert set(change.changed_files) == {"index.html", "tests/test_new.py"}


def test_coder_missing_anchor_raises_for_retry(tmp_path: Path, monkeypatch):
    ws = Workspace(tmp_path)
    (tmp_path / "a.txt").write_text("hello\n")

    def fake_run(ctx, output_type, prompt, default):
        return _CoderLLM(summary="s", edits=[PatchEdit(path="a.txt", find="not-there", replace="x")])

    monkeypatch.setattr(coder_mod, "run_agent_llm", fake_run)
    ctx = SimpleNamespace(ws=ws, config=RunConfig(), run_id="r2", task="t",
                          agent_def=None, step=None, mcp_servers={}, memory_digest="")
    with pytest.raises(RuntimeError, match="not found"):
        apply_changes(ctx, Plan(summary="s"))  # type: ignore[arg-type]
    assert (tmp_path / "a.txt").read_text() == "hello\n"  # untouched on failure
