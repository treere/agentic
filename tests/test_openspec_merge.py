"""Built-in OpenSpec delta normalization: restore missing MODIFIED scenarios."""

from __future__ import annotations

from pathlib import Path

from dev_swarm.cli import main
from dev_swarm.openspec_merge import merge_change, merge_delta_text

CURRENT = """# cap1 Specification

## Requirements

### Requirement: The system does a thing
The system SHALL do the thing.

#### Scenario: Happy path
- **WHEN** the thing is done
- **THEN** it worked

#### Scenario: Edge case
- **WHEN** input is empty
- **THEN** it still works

#### Scenario: Error path
- **WHEN** it fails
- **THEN** an error is reported
"""

DELTA = """## MODIFIED Requirements

### Requirement: The system does a thing
The system SHALL do the thing (now with more detail).

#### Scenario: Happy path
- **WHEN** the thing is done
- **THEN** it worked

## ADDED Requirements

### Requirement: New thing
The system SHALL also do a new thing.
"""


def _change(tmp_path: Path) -> Path:
    root = tmp_path / "openspec"
    (root / "specs" / "cap1").mkdir(parents=True)
    (root / "specs" / "cap1" / "spec.md").write_text(CURRENT)
    change = root / "changes" / "ch1"
    (change / "specs" / "cap1").mkdir(parents=True)
    (change / "specs" / "cap1" / "spec.md").write_text(DELTA)
    # brand-new capability without a current spec: must be skipped untouched
    (change / "specs" / "cap2").mkdir(parents=True)
    (change / "specs" / "cap2" / "spec.md").write_text("## ADDED Requirements\n\n### Requirement: Brand new\nBody.\n")
    return change


def test_merge_restores_missing_scenarios_verbatim(tmp_path: Path):
    change = _change(tmp_path)
    records = merge_change(change)
    assert len(records) == 1 and "restored 2" in records[0]
    merged = (change / "specs" / "cap1" / "spec.md").read_text()
    assert "(now with more detail)" in merged  # author's delta text preserved
    for block in (
        "#### Scenario: Edge case\n- **WHEN** input is empty\n- **THEN** it still works",
        "#### Scenario: Error path\n- **WHEN** it fails\n- **THEN** an error is reported",
    ):
        assert block in merged  # restored byte-identical
    # ADDED section untouched, order: restored scenarios inside the MODIFIED requirement
    assert merged.index("#### Scenario: Error path") < merged.index("## ADDED Requirements")
    assert (change / "specs" / "cap2" / "spec.md").read_text().endswith("Body.\n")


def test_merge_is_idempotent(tmp_path: Path):
    change = _change(tmp_path)
    assert merge_change(change)
    after_first = (change / "specs" / "cap1" / "spec.md").read_text()
    assert merge_change(change) == []
    assert (change / "specs" / "cap1" / "spec.md").read_text() == after_first


def test_no_modified_section_is_unchanged():
    text = "## ADDED Requirements\n\n### Requirement: X\nBody.\n"
    merged, inserted = merge_delta_text(text, CURRENT)
    assert inserted == 0 and merged == text


def test_cli_merge_spec_deltas(tmp_path: Path, capsys):
    change = _change(tmp_path)
    assert main(["merge-spec-deltas", str(change)]) == 0
    out = capsys.readouterr().out
    assert "restored 2 missing scenario(s)" in out
    assert main(["merge-spec-deltas", str(change)]) == 0
    assert "no missing scenarios" in capsys.readouterr().out
    assert main(["merge-spec-deltas", str(tmp_path / "nope")]) == 2
