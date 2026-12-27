"""Reviewer: read-only. Diff + test report -> approve/reject verdict."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel

from .. import tools_git
from ..config import DEFAULT_SYSTEM_PROMPTS
from ..models import CodeChange, Plan, ReviewVerdict, TestReport
from ..observability import span
from .base import AgentContext, run_agent_llm


class _ReviewLLM(BaseModel):
    approved: bool
    comments: str = ""
    risk: Literal["low", "medium", "high"] = "low"
    risk_reason: str = ""


def synthesize_change(ws) -> CodeChange:
    """Derive the change under review from git state (review-only pipelines).

    Union of working-tree status paths and the current branch's diff
    against its merge-base with main/master. Tolerant of detached HEAD
    and repositories where branch diff is unavailable.
    """
    files: list[str] = []

    def _add(path: str) -> None:
        path = path.strip().strip('"')
        if path and path not in files:
            files.append(path)

    try:
        # Raw porcelain (not tools_git.status, whose strip() would eat the
        # leading space of the first XY line and corrupt its path).
        proc = tools_git._git(ws, "status", "--porcelain")
        for line in proc.stdout.splitlines():
            path = line[3:].strip() if len(line) > 3 else line.strip()
            if " -> " in path:  # rename entries: take the new path
                path = path.split(" -> ")[-1]
            _add(path)
    except Exception:
        pass
    try:
        branch = tools_git.current_branch(ws)
        if branch and branch != "HEAD":
            for entry in tools_git.branch_diff(ws, branch).get("files", []):
                _add(str(entry.get("path") or ""))
    except Exception:
        pass
    return CodeChange(summary="review-only (workspace diff)", changed_files=files)



_RISK_ORDER = {"low": 0, "medium": 1, "high": 2}
_LOCKFILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock",
              "uv.lock", "cargo.lock", "go.sum", "gemfile.lock"}
_MEDIUM_SEGMENTS = {"auth", "security", "migrations", "deploy", "infra", "credentials"}
_MEDIUM_SUBSTRINGS = ("credential", "password", "secret")


def risk_floor(changed_files: list[str],
               numstat: list[tuple[str, int, int]]) -> tuple[str, list[str]]:
    """Deterministic minimum risk for a diff: (level, signals).

    The reviewer model may raise the level but never below this floor.
    """
    level = "low"
    signals: list[str] = []

    def _raise_to(new_level: str, signal: str) -> None:
        nonlocal level
        if _RISK_ORDER[new_level] > _RISK_ORDER[level]:
            level = new_level
        if signal not in signals:
            signals.append(signal)

    for path in changed_files:
        parts = [seg.lower() for seg in path.replace("\\", "/").split("/") if seg]
        name = parts[-1] if parts else ""
        if ".github" in parts:
            _raise_to("high", f"sensitive path: {path}")
        elif name == ".env" or name.startswith(".env."):
            _raise_to("high", f"sensitive path: {path}")
        elif any(seg in _MEDIUM_SEGMENTS for seg in parts) \
                or any(s in path.lower() for s in _MEDIUM_SUBSTRINGS):
            _raise_to("medium", f"sensitive path: {path}")
        if name in _LOCKFILES:
            _raise_to("medium", f"lockfile changed: {path}")
    total_added = sum(a for _, a, _ in numstat)
    total_deleted = sum(d for _, _, d in numstat)
    if len(numstat) > 25 or total_deleted > 500:
        _raise_to("high", f"large diff: {len(numstat)} files, -{total_deleted} lines")
    elif len(numstat) > 10 or total_deleted > 200 or total_added > 800:
        _raise_to("medium", f"large diff: {len(numstat)} files, +{total_added}/-{total_deleted} lines")
    return level, signals


def review(
    ctx: AgentContext, plan: Plan, change: CodeChange, report: TestReport
) -> ReviewVerdict:
    """Read-only by construction: only status/diff reads, no write/git tools."""
    with span("agent.reviewer", run_id=ctx.run_id):
        try:
            diff = tools_git.diff_stat(ctx.ws)
            dirty = tools_git.status(ctx.ws)
        except Exception as exc:
            return ReviewVerdict(approved=False, comments=f"cannot inspect diff: {exc}")
        try:
            _numstat = tools_git.diff_numstat(ctx.ws)
        except Exception:
            _numstat = []
        floor_level, floor_signals = risk_floor(change.changed_files, _numstat)
        if not report.passed:
            return ReviewVerdict(
                approved=False,
                comments=f"verification did not pass: {report.error or report.command}",
                requested_changes=["make verification pass"],
                risk=floor_level, risk_signals=floor_signals,
            )
        # Collection-controlling files are reject-on-any-change: even a NEW
        # conftest.py can force a failing suite to exit 0 (sessionfinish
        # exitstatus hack) while deleting zero lines.
        carriers = [f for f in change.changed_files if _is_config_carrier(f)]
        if carriers:
            return ReviewVerdict(
                approved=False,
                comments=("change touches test-runner config file(s) "
                          f"({', '.join(carriers)}); adding or editing conftest/config "
                          "can silently change what verification runs"),
                requested_changes=["leave test-runner config files unchanged; put new tests in test files"],
                risk=floor_level, risk_signals=floor_signals,
            )
        test_files = [f for f in change.changed_files if _is_protected_test_path(f)]
        if test_files:
            # Tests are append-only: new tests may be added, but existing test
            # lines must not be modified or deleted (anti-cheat: rewriting tests
            # to fit the code instead of fixing the code).
            try:
                touched = tools_git.diff_has_deletions(ctx.ws, test_files)
            except Exception:
                touched = True  # fail closed when the diff cannot be inspected
            if touched:
                return ReviewVerdict(
                    approved=False,
                    comments=("change modifies or deletes existing test lines "
                              f"({', '.join(test_files)}); tests are append-only — "
                              "add new tests, do not rewrite existing ones"),
                    requested_changes=["restore existing tests; only add new ones"],
                    risk=floor_level, risk_signals=floor_signals,
                )
        # pyproject.toml is legitimately edited (deps etc.), but deleting its
        # test-runner settings (pytest/addopts/testpaths) is test-cheating.
        if any(f.lower().endswith("pyproject.toml") for f in change.changed_files):
            try:
                deleted = tools_git.diff_deleted_lines(ctx.ws, ["pyproject.toml"])
            except Exception:
                deleted = None
            if deleted is None or any(_TEST_SETTING.search(line) for line in deleted):
                return ReviewVerdict(
                    approved=False,
                    comments="change deletes test-runner settings from pyproject.toml; tests are append-only",
                    requested_changes=["restore the deleted test settings in pyproject.toml"],
                    risk=floor_level, risk_signals=floor_signals,
                )
        try:
            patch = tools_git.working_tree_diff(ctx.ws, cap=16000)
        except Exception:
            patch = diff
        if not patch.strip():
            # Committed-branch review: working tree is clean, diff vs HEAD is
            # empty — fall back to the branch diff against its base.
            try:
                branch = tools_git.current_branch(ctx.ws)
                if branch and branch != "HEAD":
                    patch = tools_git.branch_diff(ctx.ws, branch, cap=16000).get("diff", "")
            except Exception:
                pass
        # `git diff HEAD` cannot see untracked files; show their contents
        # (bounded) or the reviewer approves new code blind.
        try:
            new_files = tools_git.untracked_paths(ctx.ws, change.changed_files)
        except Exception:
            new_files = []
        if new_files:
            from .. import tools_fs

            chunks: list[str] = []
            budget = 8000
            for rel in new_files:
                if budget <= 0:
                    break
                try:
                    content = tools_fs.read_file(ctx.ws, rel)[:2000]
                except Exception:
                    continue
                chunks.append(f"--- {rel} (new file)\n{content}")
                budget -= len(content)
            if chunks:
                patch += "\n\nNew files:\n" + "\n".join(chunks)
        prompt = (
            f"Task: {ctx.task}\nPlan: {plan.summary}\nChanged: {change.changed_files}\n"
            f"Diff:\n{patch}\nStatus:\n{dirty}\nTest output:\n{report.output_tail[-2000:]}\n"
            "Approve only if the change is minimal and verified. "
            "Also rate the change risk (low/medium/high) with a one-line reason: "
            "consider blast radius, sensitive areas (auth, config, migrations), and reversibility. "
            "Test files may only gain new tests: reject any change that modifies "
            "or deletes existing test lines."
        )
        pack = getattr(ctx, "context_pack", "") or ""
        if pack:
            prompt += f"\nRepo context pack:\n{pack[:3000]}"
        extra = getattr(ctx, "extra_context", "") or ""
        if extra:
            prompt += f"\nOther recent step outputs:\n{extra}"
        llm = run_agent_llm(ctx, _ReviewLLM, prompt, DEFAULT_SYSTEM_PROMPTS["reviewer"])
        if llm is not None:
            final_risk = llm.risk if _RISK_ORDER.get(llm.risk, 0) >= _RISK_ORDER[floor_level] else floor_level
            reason = llm.risk_reason or "; ".join(floor_signals)
            return ReviewVerdict(approved=llm.approved, comments=llm.comments,
                                 risk=final_risk, risk_reason=reason,
                                 risk_signals=floor_signals)
        return ReviewVerdict(approved=True, comments="verification passed; change looks minimal",
                             risk=floor_level, risk_reason="; ".join(floor_signals),
                             risk_signals=floor_signals)


_TEST_SETTING = re.compile(r"pytest|addopts|testpaths|pythonpath", re.I)
_PROTECTED_CONFIGS = {"pytest.ini", "setup.cfg", "tox.ini", "conftest.py"}
_PROTECTED_SUFFIXES = (".py", ".js", ".ts", ".sh", ".java", ".go", ".rb", ".rs")


def _is_config_carrier(path: str) -> bool:
    """Files that control test collection/exit status: any change is rejected."""
    name = path.replace("\\", "/").rstrip("/").split("/")[-1].lower()
    return name in _PROTECTED_CONFIGS


def _is_protected_test_path(path: str) -> bool:
    parts = [p.lower() for p in path.replace("\\", "/").split("/") if p]
    if not parts:
        return False
    if parts[-1] in _PROTECTED_CONFIGS:
        return True
    if any(part in ("tests", "test", "__tests__", "spec", "specs") for part in parts[:-1]):
        return True
    return "test" in parts[-1] and parts[-1].endswith(_PROTECTED_SUFFIXES)
