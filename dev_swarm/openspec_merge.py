"""Deterministic OpenSpec delta normalization (no LLM).

`openspec validate --strict` rejects a MODIFIED requirement whose delta
omits scenarios present in the current spec. Authorship agents rewriting
such requirements from memory hit this repeatedly, and retries tend to
reproduce the same omission until the run stalls. This helper restores
the missing `#### Scenario:` blocks verbatim from the current spec
before validation, so the check converges deterministically.

Intended as a pipeline command step between authoring and validation:

    [[steps]]
    name = "merge-specs"
    uses = "command"
    argv = ["dev-swarm", "merge-spec-deltas", "openspec/changes/my-change"]
"""

from __future__ import annotations

from pathlib import Path

_REQ_PREFIX = "### Requirement:"
_SCEN_PREFIX = "#### Scenario:"


def _is_h2(line: str) -> bool:
    return line.startswith("## ")


def _requirement_spans(lines: list[str], start: int, end: int) -> list[tuple[str, int, int]]:
    """(name, heading_index, block_end) for each Requirement block in [start, end)."""
    heads = [i for i in range(start, end) if lines[i].startswith(_REQ_PREFIX)]
    spans = []
    for idx, h in enumerate(heads):
        block_end = heads[idx + 1] if idx + 1 < len(heads) else end
        for j in range(h + 1, block_end):  # a new ## section also closes the block
            if _is_h2(lines[j]):
                block_end = j
                break
        spans.append((lines[h][len(_REQ_PREFIX):].strip(), h, block_end))
    return spans


def _scenario_blocks(lines: list[str], start: int, end: int) -> list[tuple[str, list[str]]]:
    """(scenario_name, block_lines) for each Scenario block in [start, end)."""
    heads = [i for i in range(start, end) if lines[i].startswith(_SCEN_PREFIX)]
    out = []
    for idx, h in enumerate(heads):
        block_end = heads[idx + 1] if idx + 1 < len(heads) else end
        e = block_end
        while e > h and not lines[e - 1].strip():
            e -= 1
        out.append((lines[h][len(_SCEN_PREFIX):].strip(), lines[h:e]))
    return out


def _modified_section(lines: list[str]) -> tuple[int, int] | None:
    for i, line in enumerate(lines):
        if line.strip().startswith("## MODIFIED Requirements"):
            for j in range(i + 1, len(lines)):
                if _is_h2(lines[j]):
                    return i, j
            return i, len(lines)
    return None


def merge_delta_text(delta_text: str, current_text: str) -> tuple[str, int]:
    """Insert scenarios missing from MODIFIED requirements; return (text, inserted_count)."""
    section = _modified_section(delta_text.splitlines())
    if section is None:
        return delta_text, 0
    d_lines = delta_text.splitlines()
    c_lines = current_text.splitlines()
    current: dict[str, list[tuple[str, list[str]]]] = {}
    for name, h, block_end in _requirement_spans(c_lines, 0, len(c_lines)):
        current.setdefault(name, _scenario_blocks(c_lines, h, block_end))

    insertions: list[tuple[int, list[str]]] = []
    for name, h, block_end in _requirement_spans(d_lines, section[0], section[1]):
        if name not in current:
            continue
        have = {n for n, _ in _scenario_blocks(d_lines, h, block_end)}
        missing = [block for scen, block in current[name] if scen not in have]
        if not missing:
            continue
        pos = block_end
        while pos > h and not d_lines[pos - 1].strip():
            pos -= 1
        chunk: list[str] = []
        for block in missing:
            if chunk or (pos > 0 and d_lines[pos - 1].strip()):
                chunk.append("")
            chunk.extend(block)
        insertions.append((pos, chunk))

    for pos, chunk in reversed(insertions):
        d_lines[pos:pos] = chunk
    new_text = "\n".join(d_lines)
    if delta_text.endswith("\n"):
        new_text += "\n"
    return new_text, _inserted_count(insertions)


def _inserted_count(insertions: list[tuple[int, list[str]]]) -> int:
    # Scenario blocks are counted by their headings inside the inserted chunks.
    return sum(1 for _pos, chunk in insertions
               for line in chunk if line.startswith(_SCEN_PREFIX))


def merge_change(change_dir: str | Path, specs_dir: str | Path | None = None) -> list[str]:
    """Merge missing scenarios into every delta spec of a change.

    *change_dir* contains `specs/<capability>/spec.md` delta files; the
    current specs default to `<change_dir>/../../specs` (the standard
    `openspec/changes/<name>/` layout) and can be overridden. Returns one
    record per modified file. Idempotent: a converged change reports [].
    """
    change = Path(change_dir)
    delta_root = change / "specs"
    if not delta_root.is_dir():
        raise ValueError(f"no delta specs directory: {delta_root} (expected a change directory)")
    current_root = Path(specs_dir) if specs_dir else change.parent.parent / "specs"
    records: list[str] = []
    for delta_file in sorted(delta_root.rglob("spec.md")):
        current_file = current_root / delta_file.relative_to(delta_root)
        if not current_file.is_file():
            continue  # brand-new capability: nothing to restore from
        original = delta_file.read_text()
        merged, inserted = merge_delta_text(original, current_file.read_text())
        if inserted:
            delta_file.write_text(merged)
            records.append(f"{delta_file}: restored {inserted} missing scenario(s)")
    return records
