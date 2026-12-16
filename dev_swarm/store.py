"""Queryable run store (SQLite): run records + structured events.

stdlib sqlite3 only. One connection per call (threads share nothing).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_MAX_EVENTS_PER_RUN = 2000


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RunStore:
    def __init__(self, path: str | Path = ".dev_swarm.db", max_events_per_run: int = DEFAULT_MAX_EVENTS_PER_RUN):
        self.path = Path(path)
        self.max_events = max_events_per_run
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS runs(
                    run_id TEXT PRIMARY KEY, task TEXT NOT NULL, workspace_dir TEXT NOT NULL,
                    outcome TEXT NOT NULL DEFAULT 'RUNNING', phase TEXT NOT NULL DEFAULT 'plan',
                    iterations INTEGER NOT NULL DEFAULT 0, phase_history TEXT NOT NULL DEFAULT '[]',
                    plan TEXT, test_report TEXT, review TEXT, integration TEXT,
                    error TEXT NOT NULL DEFAULT '', truncated INTEGER NOT NULL DEFAULT 0,
                    request TEXT, pipeline_source TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL, finished_at TEXT)"""
            )
            conn.execute(
                """CREATE TABLE IF NOT EXISTS events(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
                    kind TEXT NOT NULL, payload TEXT NOT NULL DEFAULT '{}', ts TEXT NOT NULL)"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_events_run ON events(run_id, id)")
        self.migrate()

    def migrate(self) -> None:
        """Bring older databases up to the current schema (additive only)."""
        with self._connect() as conn:
            cols = [r["name"] for r in conn.execute("PRAGMA table_info(runs)").fetchall()]
            if "request" not in cols:
                conn.execute("ALTER TABLE runs ADD COLUMN request TEXT")
            if "pipeline_source" not in cols:
                conn.execute("ALTER TABLE runs ADD COLUMN pipeline_source TEXT NOT NULL DEFAULT ''")

    # -- runs ------------------------------------------------------------
    def create_run(self, run_id: str, task: str, workspace_dir: str,
                     pipeline_source: str = "") -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO runs(run_id, task, workspace_dir, created_at, pipeline_source) VALUES(?,?,?,?,?)",
                (run_id, task, workspace_dir, _now(), pipeline_source),
            )

    def update_run(self, run_id: str, fields: dict[str, Any]) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self._connect() as conn:
            conn.execute(f"UPDATE runs SET {cols} WHERE run_id = ?", (*fields.values(), run_id))

    def save_result(self, result: Any) -> None:
        """Persist a RunResult (pydantic model or mapping)."""
        d = result.model_dump() if hasattr(result, "model_dump") else dict(result)
        self.create_run(d["run_id"], d.get("task", ""), d.get("workspace_dir", ""))
        self.update_run(d["run_id"], {
            "outcome": d.get("outcome", "FAILED"),
            "phase": d.get("phase", "failed"),
            "iterations": d.get("iterations", 0),
            "phase_history": json.dumps(d.get("phase_history", [])),
            "plan": json.dumps(d.get("plan")) if d.get("plan") else None,
            "test_report": json.dumps(d.get("test_report")) if d.get("test_report") else None,
            "review": json.dumps(d.get("review")) if d.get("review") else None,
            "integration": json.dumps(d.get("integration")) if d.get("integration") else None,
            "error": d.get("error", ""),
            "finished_at": d.get("finished_at") or _now(),
        })

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            return dict(row) if row else None

    def list_runs(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM runs ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    # -- events ----------------------------------------------------------
    def append_event(self, run_id: str, kind: str, payload: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute("INSERT OR IGNORE INTO runs(run_id, task, workspace_dir, created_at) VALUES(?, '', '', ?)",
                         (run_id, _now()))
            conn.execute(
                "INSERT INTO events(run_id, kind, payload, ts) VALUES(?,?,?,?)",
                (run_id, kind, json.dumps(payload), _now()),
            )
            # tail cap: keep most recent N per run.
            n = conn.execute("SELECT COUNT(*) FROM events WHERE run_id = ?", (run_id,)).fetchone()[0]
            if n > self.max_events:
                conn.execute(
                    """DELETE FROM events WHERE run_id = ? AND id NOT IN
                       (SELECT id FROM events WHERE run_id = ? ORDER BY id DESC LIMIT ?)""",
                    (run_id, run_id, self.max_events),
                )
                conn.execute("UPDATE runs SET truncated = 1 WHERE run_id = ?", (run_id,))

    def save_request(self, run_id: str, request: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE runs SET request = ? WHERE run_id = ?",
                         (json.dumps(request), run_id))

    def get_request(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT request FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None or not row["request"]:
                return None
            try:
                return json.loads(row["request"])
            except Exception:
                return None

    def get_events(self, run_id: str, after_id: int = 0, limit: int = 500) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, kind, payload, ts FROM events WHERE run_id = ? AND id > ? ORDER BY id LIMIT ?",
                (run_id, after_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]
