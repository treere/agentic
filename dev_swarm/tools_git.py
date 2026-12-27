"""Git tools: workspace-bound, policy-guarded (never push default branch)."""

from __future__ import annotations

import re
import shutil
import subprocess

from .observability import span
from .workspace import Workspace

DEFAULT_BRANCHES = ("main", "master")
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
DIFF_CAP = 100_000


class GitPolicyError(ValueError):
    pass


def _git(ws: Workspace, *args: str, timeout: float = 60.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=str(ws.root), capture_output=True, text=True, timeout=timeout
    )


def status(ws: Workspace) -> str:
    with span("tool.git_status"):
        return _git(ws, "status", "--short").stdout.strip()


def diff_stat(ws: Workspace) -> str:
    with span("tool.git_diff"):
        return _git(ws, "diff", "--stat").stdout.strip()


def current_branch(ws: Workspace) -> str:
    out = _git(ws, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    return out


def create_branch(ws: Workspace, name: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9/_.\-]+", name):
        raise GitPolicyError(f"invalid branch name: {name!r}")
    with span("tool.git_branch", name=name):
        proc = _git(ws, "checkout", "-b", name)
        if proc.returncode != 0 and "already exists" not in (proc.stderr or ""):
            raise RuntimeError(proc.stderr.strip() or f"cannot create branch {name}")
        if proc.returncode != 0:  # exists -> just switch
            sw = _git(ws, "checkout", name)
            if sw.returncode != 0:
                raise RuntimeError(sw.stderr.strip())


def commit_all(ws: Workspace, message: str) -> str:
    with span("tool.git_commit"):
        _git(ws, "add", "-A")
        proc = _git(ws, "commit", "-m", message)
        if proc.returncode != 0:
            combined = (proc.stdout or "") + (proc.stderr or "")
            if "nothing to commit" in combined:
                raise RuntimeError("nothing to commit")
            raise RuntimeError(combined.strip() or "git commit failed")
        return _git(ws, "rev-parse", "HEAD").stdout.strip()


def push(ws: Workspace, branch: str, *, allow_push: bool) -> None:
    if branch in DEFAULT_BRANCHES:
        raise GitPolicyError(f"refusing to push default branch {branch!r}")
    if not allow_push:
        raise GitPolicyError("push is disabled (set allow_push to enable)")
    with span("tool.git_push", branch=branch):
        proc = _git(ws, "push", "-u", "origin", branch)
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout).strip() or "git push failed")


def task_branch_name(run_id: str, task: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", task.lower()).strip("-")[:30] or "task"
    return f"agent/{run_id}-{slug}"


def has_remote(ws: Workspace, name: str = "origin") -> bool:
    return _git(ws, "remote", "get-url", name).returncode == 0


def _run_cli(argv: list[str], ws: Workspace, timeout: float = 120.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, cwd=str(ws.root), capture_output=True, text=True, timeout=timeout)


def find_pr_cli() -> tuple[str, str] | None:
    """(executable, kind) for PR creation: gh preferred, glab fallback."""
    if shutil.which("gh"):
        return "gh", "gh"
    if shutil.which("glab"):
        return "glab", "glab"
    return None


def create_pr(ws: Workspace, branch: str, title: str, body: str = "") -> str:
    """Open a PR/MR for *branch* via gh/glab. Returns the PR URL. Raises RuntimeError."""
    found = find_pr_cli()
    if found is None:
        raise RuntimeError("no PR CLI found (install gh or glab)")
    exe, kind = found
    with span("tool.git_pr_create", branch=branch, cli=exe):
        if kind == "gh":
            argv = [exe, "pr", "create", "--title", title, "--head", branch]
            argv += ["--body", body] if body.strip() else ["--fill"]
        else:
            argv = [exe, "mr", "create", "--title", title, "--source-branch", branch,
                    "--description", body or title, "--yes"]
        proc = _run_cli(argv, ws)
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout).strip()[:500] or f"{exe} failed")
        for token in (proc.stdout or "").split():
            if token.startswith("http"):
                return token.strip()
        return (proc.stdout or "").strip().splitlines()[-1] if proc.stdout.strip() else ""


def diff_numstat(ws: Workspace) -> list[tuple[str, int, int]]:
    """(path, added, deleted) per file for the working tree vs HEAD."""
    proc = _git(ws, "diff", "--numstat", "HEAD")
    if proc.returncode != 0:
        proc = _git(ws, "diff", "--numstat")
    out: list[tuple[str, int, int]] = []
    if proc.returncode != 0:
        return out
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        added = int(parts[0]) if parts[0].isdigit() else 0
        deleted = int(parts[1]) if parts[1].isdigit() else 0
        out.append((parts[2], added, deleted))
    return out


def stash_leftovers(ws: Workspace, label: str) -> str:
    """Stash a dirty workspace (untracked included) under *label*.

    Returns the label when a stash was created, "" when the tree was
    already clean. Raises RuntimeError when the stash fails or the tree
    is still dirty afterwards. Never creates/changes branches or commits.
    """
    if not status(ws):
        return ""
    proc = _git(ws, "stash", "push", "--include-untracked", "-m", label)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout).strip()[:500] or "git stash failed")
    if status(ws):
        raise RuntimeError("workspace still dirty after stash")
    return label


def merge_branch(ws: Workspace, branch: str, into: str, message: str) -> str:
    """Merge *branch* into *into* (ff-only, else no-ff merge commit).

    Requires a clean tree. On conflict the merge is aborted and a
    RuntimeError raised, leaving the branch untouched. Returns the
    resulting HEAD commit.
    """
    if status(ws):
        raise RuntimeError("cannot auto-merge: workspace has uncommitted changes")
    checkout_branch(ws, into)
    proc = _git(ws, "merge", "--ff-only", branch)
    if proc.returncode != 0:
        proc = _git(ws, "merge", "--no-ff", "-m", message, branch)
        if proc.returncode != 0:
            _git(ws, "merge", "--abort")
            raise RuntimeError((proc.stderr or proc.stdout).strip()[:500] or "merge conflict")
    return _git(ws, "rev-parse", "HEAD").stdout.strip()


def branch_exists(ws: Workspace, name: str) -> bool:
    return _git(ws, "rev-parse", "--verify", f"refs/heads/{name}").returncode == 0


def checkout_branch(ws: Workspace, name: str) -> None:
    with span("tool.git_checkout", branch=name):
        proc = _git(ws, "checkout", name)
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout).strip()[:500] or f"cannot checkout {name}")


def worktree_add(ws: Workspace, branch: str, path: str, start_point: str = "HEAD") -> None:
    """Create a linked worktree at *path* on a fresh *branch* from *start_point*."""
    with span("tool.git_worktree_add", branch=branch, path=path, start_point=start_point):
        proc = _git(ws, "worktree", "add", "-b", branch, path, start_point)
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout).strip()[:500] or "worktree add failed")
        return


def worktree_remove(ws: Workspace, path: str) -> None:
    """Remove a linked worktree (force: failed runs may leave it dirty)."""
    with span("tool.git_worktree_remove", path=path):
        proc = _git(ws, "worktree", "remove", "--force", path)
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout).strip()[:500] or "worktree remove failed")


def list_agent_branches(ws: Workspace, merged_only: bool = True) -> list[str]:
    """Local `agent/*` branches, optionally only those merged into HEAD."""
    args = ["branch", "--list", "agent/*"]
    if merged_only:
        args = ["branch", "--merged", "HEAD", "--list", "agent/*"]
    proc = _git(ws, *args)
    if proc.returncode != 0:
        return []
    out = []
    for line in proc.stdout.splitlines():
        name = line.strip().lstrip("*").strip()
        if name.startswith("agent/"):
            out.append(name)
    return sorted(out)


def delete_branch(ws: Workspace, name: str) -> None:
    with span("tool.git_branch_delete", branch=name):
        proc = _git(ws, "branch", "-D", name)
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout).strip() or f"cannot delete {name}")


def diff_has_deletions(ws: Workspace, paths: list[str]) -> bool:
    """True when the working-tree diff touches *paths* with removed lines.

    Used to enforce the tests-are-append-only rule: new tests may be added,
    but existing test lines must not be modified or deleted.
    """
    return bool(diff_deleted_lines(ws, paths))


def diff_deleted_lines(ws: Workspace, paths: list[str]) -> list[str]:
    """Removed lines (working tree vs HEAD) for *paths*, without the `---` headers."""
    if not paths:
        return []
    with span("tool.git_diff_check"):
        proc = _git(ws, "diff", "-U0", "HEAD", "--", *paths)
        if proc.returncode != 0:
            # No HEAD yet (fresh repo): fall back to worktree-vs-index diff.
            proc = _git(ws, "diff", "-U0", "--", *paths)
    if proc.returncode != 0:
        return []
    return [line[1:] for line in proc.stdout.splitlines()
            if line.startswith("-") and not line.startswith("---")]


def head_subject(ws: Workspace) -> str:
    return _git(ws, "log", "-1", "--format=%s").stdout.strip()


def head_commit(ws: Workspace) -> str:
    return _git(ws, "rev-parse", "HEAD").stdout.strip()


def parent_commit(ws: Workspace, rev: str) -> str:
    proc = _git(ws, "rev-parse", f"{rev}^")
    return proc.stdout.strip() if proc.returncode == 0 else ""


def merge_base(ws: Workspace, a: str, b: str) -> str:
    proc = _git(ws, "merge-base", a, b)
    return proc.stdout.strip() if proc.returncode == 0 else ""


def untracked_paths(ws: Workspace, paths: list[str]) -> list[str]:
    """Subset of *paths* that are currently untracked (new files, not in HEAD)."""
    if not paths:
        return []
    proc = _git(ws, "ls-files", "--others", "--exclude-standard", "--", *paths)
    if proc.returncode != 0:
        return []
    return [line for line in proc.stdout.splitlines() if line]


def working_tree_diff(ws: Workspace, cap: int = 20_000) -> str:
    """Bounded `git diff HEAD` patch (tracked changes, staged or not)."""
    with span("tool.git_diff_head"):
        proc = _git(ws, "diff", "HEAD")
    return (proc.stdout or "")[:cap]


def branch_diff(ws: Workspace, branch: str, cap: int = DIFF_CAP, base_ref: str = "") -> dict:
    """Unified diff of *branch* against its base. Read-only. Truncated over *cap* bytes.

    *base_ref* (a commit the branch started from, recorded at integration
    time) wins over the main/master merge-base heuristic.
    """
    if _git(ws, "rev-parse", "--verify", branch).returncode != 0:
        raise ValueError(f"unknown branch {branch!r}")
    commit = _git(ws, "rev-parse", branch).stdout.strip()
    base: str | None = None
    if base_ref and _git(ws, "rev-parse", "--verify", f"{base_ref}^{{commit}}").returncode == 0:
        base = base_ref
    if base is None:
        for ref in DEFAULT_BRANCHES:
            if _git(ws, "rev-parse", "--verify", ref).returncode == 0:
                mb = merge_base(ws, ref, branch)
                if mb:
                    base = mb
                    break
    if base is None:
        parent = _git(ws, "rev-parse", f"{commit}^")
        base = parent.stdout.strip() if parent.returncode == 0 else EMPTY_TREE
    files: list[dict] = []
    stat = _git(ws, "diff", "--numstat", base, branch)
    if stat.returncode == 0:
        for line in stat.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) == 3:
                try:
                    added = int(parts[0]) if parts[0] != "-" else 0
                    deleted = int(parts[1]) if parts[1] != "-" else 0
                except ValueError:
                    added = deleted = 0
                files.append({"path": parts[2], "additions": added, "deletions": deleted})
    patch = _git(ws, "diff", base, branch).stdout or ""
    truncated = len(patch) > cap
    return {"base": base, "commit": commit, "branch": branch,
            "files": files, "diff": patch[:cap], "truncated": truncated}
