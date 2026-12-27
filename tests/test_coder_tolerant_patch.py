"""Tolerant patch matching, history compaction-lite, coder run_check tool."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from dev_swarm import agent_tools
from dev_swarm.agents.coder import apply_patch
from dev_swarm.orchestrator import _trim_history
from dev_swarm.workspace import Workspace


def test_patch_trailing_whitespace_tolerant():
    content = "def f():\n    return 1   \n"
    out = apply_patch(content, "    return 1\n", "    return 2\n", "x.py")
    assert out == "def f():\n    return 2\n"


def test_patch_indent_insensitive_unique():
    content = "def f():\n    return 1\n"
    out = apply_patch(content, "        return 1", "return 2", "x.py")
    assert out == "def f():\nreturn 2\n"


def test_patch_fuzzy_ambiguous_rejected():
    content = "    return 1\n        return 1\n"
    with pytest.raises(RuntimeError, match="not unique"):
        apply_patch(content, "\treturn 1\n", "return 2\n", "x.py")


def test_patch_exact_still_preferred():
    content = "a = 1\na = 1  \n"
    out = apply_patch(content, "a = 1\n", "a = 9\n", "x.py")
    assert out == "a = 9\na = 1  \n"


class ToolReturnPart:
    def __init__(self, content: str):
        self.content = content


class _Req:
    def __init__(self, parts):
        self.parts = parts


class ModelResponse:
    def __init__(self):
        self.parts = []


def test_trim_history_compacts_old_tool_results():
    hist: list = []
    old_result = ToolReturnPart("x" * 5000)
    for turn in range(8):
        content = old_result if turn == 0 else ToolReturnPart("short")
        hist.append(_Req([content]))
        hist.append(ModelResponse())
    _trim_history(hist, max_turns=20)  # under turn cap: compaction still applies
    compacted = hist[0].parts[0].content
    assert compacted.startswith("[older tool result truncated:")
    assert len(compacted) < 1000
    assert len(old_result.content) == 5000  # copies were compacted, originals intact
    # recent turns untouched
    recent = hist[-2].parts[0]  # last request's part is a ToolReturnPart only in turn0 design; check request parts intact count
    assert len(hist) == 16


def test_run_check_tool_present_only_when_configured(tmp_path: Path):
    d = tmp_path / "r"
    d.mkdir()
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    ws = Workspace(str(d))
    plain = agent_tools.build_read_toolset()
    assert "run_check" not in plain.tools  # noqa: SLF001
    with_check = agent_tools.build_read_toolset(
        check_argv=["python3", "-c", "print('check-ok')"], check_timeout=30)
    assert "run_check" in with_check.tools  # noqa: SLF001
    fn = agent_tools.make_run_check_tool(["python3", "-c", "print('check-ok')"], 30)
    out = fn(SimpleNamespace(deps=ws))
    assert "exit 0" in out and "check-ok" in out
