"""Coder: plan + feedback -> applies changes via workspace tools.

Two output modes from the model:
- `files`: full new/updated file contents (new files, small files).
- `edits`: targeted find/replace patches on existing files. Preferred for
  existing files: preserves untouched content byte-for-byte, so diffs stay
  minimal even when the model would otherwise re-emit (and reformat) a file.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from .. import tools_fs
from ..config import DEFAULT_SYSTEM_PROMPTS
from ..models import CodeChange, Plan
from ..observability import span
from .base import AgentContext, run_agent_llm


class PatchEdit(BaseModel):
    path: str
    find: str = Field(min_length=1)
    replace: str = ""


class _CoderLLM(BaseModel):
    summary: str
    files: dict[str, str] = Field(default_factory=dict)
    edits: list[PatchEdit] = Field(default_factory=list)


def apply_patch(content: str, find: str, replace: str, path: str = "?") -> str:
    """Replace the single occurrence of *find*; raise when missing or ambiguous.

    Falls back to whitespace-tolerant matching when the exact text is not
    found: first trailing-whitespace-insensitive, then fully
    whitespace-insensitive line matching. A tolerant match must still be
    unique, otherwise the patch is rejected as ambiguous.
    """
    count = content.count(find)
    if count == 1:
        return content.replace(find, replace, 1)
    if count > 1:
        raise RuntimeError(f"patch target is not unique in {path} ({count} matches): {find[:80]!r}")
    segments = content.splitlines(keepends=True)
    find_lines = find.splitlines()
    if not find_lines:
        raise RuntimeError(f"patch target not found in {path}: {find[:80]!r}")
    for normalize in (lambda s: s.rstrip(), lambda s: s.strip()):
        wanted = [normalize(line) for line in find_lines]
        keys = [normalize(seg.rstrip("\r\n")) for seg in segments]
        starts = [i for i in range(len(keys) - len(wanted) + 1)
                  if keys[i:i + len(wanted)] == wanted]
        if len(starts) > 1:
            raise RuntimeError(
                f"patch target is not unique in {path} ({len(starts)} matches): {find[:80]!r}")
        if starts:
            i = starts[0]
            j = i + len(wanted)
            middle = replace
            if middle and not middle.endswith("\n") and (
                    j < len(segments) or segments[j - 1].endswith("\n")):
                middle += "\n"
            return "".join(segments[:i]) + middle + "".join(segments[j:])
    raise RuntimeError(f"patch target not found in {path}: {find[:80]!r}")


def apply_changes(ctx: AgentContext, plan: Plan, feedback: str = "") -> CodeChange:
    with span("agent.coder", run_id=ctx.run_id, feedback=bool(feedback)):
        prompt = (
            f"Task: {ctx.task}\nPlan: {plan.summary}\nSteps: {plan.steps}\n"
            f"Feedback from previous attempt: {feedback or 'none'}\n"
            "Return changes as JSON with: summary (string), files (mapping of NEW file "
            "paths to full contents, only for new files), edits (list of {path, find, replace} "
            "for EXISTING files: find must be an exact snippet copied verbatim from the "
            "current file content and occurring exactly once; replace is its replacement). "
            "Prefer edits for existing files so untouched content stays byte-identical; "
            "use files only for brand-new files."
        )
        llm = run_agent_llm(ctx, _CoderLLM, prompt, DEFAULT_SYSTEM_PROMPTS["coder"])
        if llm is not None and (llm.files or llm.edits):
            # Validate every edit in memory first: a bad anchor late in the
            # list must not leave earlier files half-patched on disk.
            pending: dict[str, str] = {}
            order: list[str] = []
            for edit in llm.edits:
                current = pending.get(edit.path)
                if current is None:
                    current = tools_fs.read_file(ctx.ws, edit.path)
                pending[edit.path] = apply_patch(current, edit.find, edit.replace, edit.path)
                if edit.path not in order:
                    order.append(edit.path)
            for path, content in llm.files.items():
                pending[path] = content
                if path not in order:
                    order.append(path)
            # Pre-validate every target (escapes, .git) before writing any:
            # files-mode paths otherwise fail mid-write-loop, half-applied.
            for path in order:
                tools_fs.validate_write_path(ctx.ws, path)
            changed = [tools_fs.write_file(ctx.ws, path, pending[path]) for path in order]
        else:
            changed = []
        if getattr(ctx, "coder_write_tools", False):
            # Tool-mode: the model may already have written files natively;
            # derive the change set from git (union with structured edits).
            from .reviewer import synthesize_change

            tool_changed = synthesize_change(ctx.ws).changed_files
            merged = changed + [p for p in tool_changed if p not in changed]
            if merged:
                summary = llm.summary if llm is not None and llm.summary else "applied via write tools"
                return CodeChange(summary=summary, changed_files=merged)
        if llm is not None and changed:
            return CodeChange(summary=llm.summary, changed_files=changed)
        # Fallback without a model: record the task trail so the run is observable.
        rel = "AGENT_RUN.md"
        previous = ""
        if (ctx.ws.root / rel).exists():
            try:
                previous = tools_fs.read_file(ctx.ws, rel)
            except Exception:
                previous = ""
        entry = f"\n\n## {ctx.run_id}\nTask: {ctx.task}\nPlan: {plan.summary}\n"
        if feedback:
            entry += f"Feedback addressed: {feedback[:500]}\n"
        changed = [tools_fs.write_file(ctx.ws, rel, (previous + entry).lstrip())]
        return CodeChange(summary=f"Recorded run {ctx.run_id}", changed_files=changed)
