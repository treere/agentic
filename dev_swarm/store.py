"""Queryable run store (SQLite): run records + structured events.

stdlib sqlite3 only. One connection per call (threads share nothing).
"""

from __future__ import annotations

import json
import os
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
                    owner_pid INTEGER NOT NULL DEFAULT 0, started_at TEXT,
                    created_at TEXT NOT NULL, finished_at TEXT,
                    current_step TEXT NOT NULL DEFAULT '', current_step_started_at TEXT)"""
            )
            conn.execute(
                """CREATE TABLE IF NOT EXISTS events(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
                    kind TEXT NOT NULL, payload TEXT NOT NULL DEFAULT '{}', ts TEXT NOT NULL)"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_events_run ON events(run_id, id)")
            conn.execute(
                """CREATE TABLE IF NOT EXISTS memory_entries(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, workspace_dir TEXT NOT NULL,
                    content TEXT NOT NULL, tags TEXT NOT NULL DEFAULT '[]',
                    source_run TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL)"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_memory_ws ON memory_entries(workspace_dir, id)")
            conn.execute(
                """CREATE TABLE IF NOT EXISTS paused_workspaces(
                    workspace_dir TEXT PRIMARY KEY, paused_at TEXT NOT NULL)"""
            )
        self.migrate()

    def migrate(self) -> None:
        """Bring older databases up to the current schema (additive only)."""
        with self._connect() as conn:
            cols = [r["name"] for r in conn.execute("PRAGMA table_info(runs)").fetchall()]
            if "request" not in cols:
                conn.execute("ALTER TABLE runs ADD COLUMN request TEXT")
            if "pipeline_source" not in cols:
                conn.execute("ALTER TABLE runs ADD COLUMN pipeline_source TEXT NOT NULL DEFAULT ''")
            if "owner_pid" not in cols:
                conn.execute("ALTER TABLE runs ADD COLUMN owner_pid INTEGER NOT NULL DEFAULT 0")
            if "started_at" not in cols:
                conn.execute("ALTER TABLE runs ADD COLUMN started_at TEXT")
            if "current_step" not in cols:
                conn.execute("ALTER TABLE runs ADD COLUMN current_step TEXT NOT NULL DEFAULT ''")
            if "current_step_started_at" not in cols:
                conn.execute("ALTER TABLE runs ADD COLUMN current_step_started_at TEXT")

    # -- runs ------------------------------------------------------------
    def create_run(self, run_id: str, task: str, workspace_dir: str,
                     pipeline_source: str = "", owner_pid: int = 0,
                     outcome: str = "RUNNING") -> None:
        now = _now()
        with self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO runs(run_id, task, workspace_dir, created_at, pipeline_source, owner_pid, outcome, started_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (run_id, task, workspace_dir, now, pipeline_source, owner_pid, outcome,
                 now if outcome == "RUNNING" else None),
            )

    def interrupt_stale_runs(self, current_pid: int, started_before: str) -> int:
        """Mark RUNNING rows whose owner process is gone as INTERRUPTED.

        QUEUED rows are deliberately excluded: the Executor re-enqueues
        them at startup (see Executor._resume_queued).

        A row is stale when its recorded owner pid differs from *current_pid*
        and that pid is no longer alive, or (legacy rows with no pid) it was
        created before this process started. Rows owned by a live pid (e.g.
        a second process sharing the DB) are left alone. Returns the count.
        """
        def _alive(pid: int) -> bool:
            try:
                os.kill(pid, 0)
                return True
            except ProcessLookupError:
                return False
            except PermissionError:
                return True
            except OSError:
                return False

        with self._connect() as conn:
            rows = conn.execute(
                "SELECT run_id, owner_pid, created_at FROM runs WHERE outcome = 'RUNNING'"
            ).fetchall()
            stale = [r["run_id"] for r in rows
                     if (r["owner_pid"] and r["owner_pid"] != current_pid and not _alive(r["owner_pid"]))
                     or (not r["owner_pid"] and (r["created_at"] or "") < started_before)]
            for rid in stale:
                conn.execute(
                    "UPDATE runs SET outcome = 'INTERRUPTED', phase = 'failed', "
                    "error = 'interrupted: owner process gone (restart)', finished_at = ? "
                    "WHERE run_id = ?",
                    (_now(), rid),
                )
                conn.execute(
                    "INSERT INTO events(run_id, kind, payload, ts) VALUES(?, 'interrupted', ?, ?)",
                    (rid, json.dumps({"note": "owner process gone (restart)"}), _now()),
                )
            return len(stale)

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
            "current_step": "",
            "current_step_started_at": None,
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

    def list_runs_filtered(self, outcome: str | None = None, workspace_like: str | None = None,
                           task_like: str | None = None, since: str | None = None,
                           until: str | None = None, limit: int = 200,
                           workspace_exact: str | None = None, light: bool = False) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if outcome:
            clauses.append("outcome = ?")
            params.append(outcome)
        if workspace_like:
            clauses.append("workspace_dir LIKE ?")
            params.append(f"%{workspace_like}%")
        if workspace_exact:
            clauses.append("workspace_dir = ?")
            params.append(workspace_exact)
        if task_like:
            clauses.append("task LIKE ?")
            params.append(f"%{task_like}%")
        if since:
            clauses.append("created_at >= ?")
            params.append(since)
        if until:
            clauses.append("created_at <= ?")
            params.append(until)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        columns = ("run_id, workspace_dir, outcome, phase, iterations, created_at, finished_at, started_at,"
                   " error, task, owner_pid, current_step, current_step_started_at" if light else "*")
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {columns} FROM runs {where} ORDER BY created_at DESC, rowid DESC LIMIT ?", (*params, limit)
            ).fetchall()
            return [dict(r) for r in rows]

    def workspace_stats(self) -> dict[str, dict[str, Any]]:
        """Per-workspace run count / last activity from light columns only.

        Rows arrive newest-first, so the first row seen per workspace is its
        most recent run. Avoids loading full run blobs for project listings.
        """
        out: dict[str, dict[str, Any]] = {}
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT workspace_dir, outcome, created_at FROM runs "
                "WHERE workspace_dir != '' ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        for r in rows:
            entry = out.get(r["workspace_dir"])
            if entry is None:
                out[r["workspace_dir"]] = {
                    "runs": 1, "active": r["outcome"] == "RUNNING",
                    "last_outcome": r["outcome"], "last_at": r["created_at"],
                }
            else:
                entry["runs"] += 1
                entry["active"] = entry["active"] or r["outcome"] == "RUNNING"
        return out

    def step_signal_totals(self, workspace_like: str | None = None, since: str | None = None,
                           until: str | None = None) -> list[tuple[Any, ...]]:
        """Aggregated step signals: (workspace_dir, step, ok, model, count, tokens_in, tokens_out).

        One joined GROUP BY query with JSON extraction — aggregation happens
        in SQLite, so cost scales with distinct groups, not total events.
        Token sums are None for groups whose events reported no usage.
        """
        clauses: list[str] = ["e.kind = 'step'"]
        params: list[Any] = []
        if workspace_like:
            clauses.append("r.workspace_dir LIKE ?")
            params.append(f"%{workspace_like}%")
        if since:
            clauses.append("r.created_at >= ?")
            params.append(since)
        if until:
            clauses.append("r.created_at <= ?")
            params.append(until)
        where = " AND ".join(clauses)
        with self._connect() as conn:
            return conn.execute(
                "SELECT r.workspace_dir AS ws, "
                "json_extract(e.payload, '$.step') AS step, "
                "json_extract(e.payload, '$.ok') AS ok, "
                "json_extract(e.payload, '$.model') AS model, "
                "COUNT(*), "
                "SUM(json_extract(e.payload, '$.tokens_in')), "
                "SUM(json_extract(e.payload, '$.tokens_out')) "
                f"FROM events e JOIN runs r ON r.run_id = e.run_id WHERE {where} "
                "GROUP BY ws, step, ok, model",
                params,
            ).fetchall()

    def all_events(self, run_id: str) -> list[dict[str, Any]]:
        """All stored events for a run, in order (for export)."""
        out, after, chunk = [], 0, 500
        while True:
            batch = self.get_events(run_id, after_id=after, limit=chunk)
            if not batch:
                return out
            out.extend(batch)
            after = batch[-1]["id"]

    def delete_runs_older_than(self, cutoff_iso: str) -> tuple[int, int]:
        """Delete terminal runs older than cutoff (created or finished). Returns (runs, events)."""
        with self._connect() as conn:
            old = conn.execute(
                """SELECT run_id FROM runs WHERE outcome NOT IN ('RUNNING', 'QUEUED')
                   AND COALESCE(NULLIF(finished_at, ''), created_at) < ?""",
                (cutoff_iso,),
            ).fetchall()
            ids = [r["run_id"] for r in old]
            ev_total = 0
            for rid in ids:
                ev_total += conn.execute("DELETE FROM events WHERE run_id = ?", (rid,)).rowcount or 0
                conn.execute("DELETE FROM runs WHERE run_id = ?", (rid,))
        # VACUUM cannot run inside a transaction: separate connection.
        with self._connect() as conn:
            conn.isolation_level = None
            conn.execute("VACUUM")
        return len(ids), ev_total

    # -- paused workspaces (queue pause-on-failure, durable) ------------

    def pause_workspace(self, workspace_dir: str) -> None:
        with self._connect() as conn:
            conn.execute("INSERT OR IGNORE INTO paused_workspaces(workspace_dir, paused_at) VALUES(?, ?)",
                         (workspace_dir, _now()))

    def resume_workspace(self, workspace_dir: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM paused_workspaces WHERE workspace_dir = ?", (workspace_dir,))
            return bool(cur.rowcount)

    def clear_paused_workspaces(self) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM paused_workspaces")
            return int(cur.rowcount or 0)

    def list_paused_workspaces(self) -> set[str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT workspace_dir FROM paused_workspaces").fetchall()
            return {r["workspace_dir"] for r in rows}

    # -- events ----------------------------------------------------------
    def append_event(self, run_id: str, kind: str, payload: dict[str, Any]) -> None:
        # No placeholder run row: events for unknown runs stay invisible
        # orphans instead of surfacing as blank ghost runs in listings.
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO events(run_id, kind, payload, ts) VALUES(?,?,?,?)",
                (run_id, kind, json.dumps(payload), _now()),
            )
            if kind == "phase" and isinstance(payload, dict):
                # Live phase projection: keep runs.phase/iterations current
                # while executing (the row would otherwise stay at the
                # create-time defaults until save_result at the end).
                phase = str(payload.get("phase") or "")
                iteration = payload.get("iteration")
                if phase:
                    conn.execute(
                        "UPDATE runs SET phase = ?, "
                        "iterations = COALESCE(?, iterations) "
                        "WHERE run_id = ? AND outcome IN ('RUNNING', 'QUEUED')",
                        (phase, int(iteration) if isinstance(iteration, int) else None, run_id),
                    )
            if kind == "step_started" and isinstance(payload, dict):
                conn.execute(
                    "UPDATE runs SET current_step = ?, current_step_started_at = ? "
                    "WHERE run_id = ? AND outcome IN ('RUNNING', 'QUEUED')",
                    (str(payload.get("step") or ""),
                     str(payload.get("started_at") or "") or None, run_id))
            elif kind in ("step", "step_skipped"):
                conn.execute(
                    "UPDATE runs SET current_step = '', current_step_started_at = NULL "
                    "WHERE run_id = ?", (run_id,))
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

    # -- project memory -----------------------------------------------------
    def add_memory(self, workspace_dir: str, content: str, tags: list[str] | None = None,
                   source_run: str = "") -> int:
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO memory_entries(workspace_dir, content, tags, source_run, created_at) "
                "VALUES(?,?,?,?,?)",
                (workspace_dir, content, json.dumps(list(tags or [])), source_run, _now()),
            )
            # Retention cap: keep newest 200 entries per workspace.
            conn.execute(
                "DELETE FROM memory_entries WHERE workspace_dir = ? AND id NOT IN "
                "(SELECT id FROM memory_entries WHERE workspace_dir = ? ORDER BY id DESC LIMIT 200)",
                (workspace_dir, workspace_dir))
            return int(cur.lastrowid or 0)

    def delete_memory(self, entry_id: int, workspace_dir: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM memory_entries WHERE id = ? AND workspace_dir = ?",
                (entry_id, workspace_dir))
            return bool(cur.rowcount)

    def clear_memory(self, workspace_dir: str) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM memory_entries WHERE workspace_dir = ?", (workspace_dir,))
            return int(cur.rowcount or 0)

    def list_memory(self, workspace_dir: str, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM memory_entries WHERE workspace_dir = ? ORDER BY id DESC LIMIT ?",
                (workspace_dir, limit),
            ).fetchall()
        return [self._memory_row(r) for r in rows]

    def search_memory(self, workspace_dir: str, query: str, limit: int = 5) -> list[dict[str, Any]]:
        """Keyword-ranked recall over the newest 200 entries for one workspace."""
        import re as _re

        terms = [w for w in _re.findall(r"[a-z0-9_]+", (query or "").lower()) if len(w) >= 3]
        if not terms:
            return self.list_memory(workspace_dir, limit=limit)
        scored: list[tuple[int, int, dict[str, Any]]] = []
        for entry in self.list_memory(workspace_dir, limit=200):
            haystack = f"{entry['content']} {' '.join(entry['tags'])}".lower()
            score = sum(haystack.count(term) for term in terms)
            if score > 0:
                scored.append((score, entry["id"], entry))
        scored.sort(key=lambda item: (-item[0], -item[1]))
        return [entry for _, _, entry in scored[:limit]]

    @staticmethod
    def _memory_row(row: Any) -> dict[str, Any]:
        out = dict(row)
        try:
            out["tags"] = json.loads(out.get("tags") or "[]")
        except Exception:
            out["tags"] = []
        return out

    def tokens_today(self, workspace_dir: str) -> int:
        """Tokens recorded today (UTC) for one workspace, from step events."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(COALESCE(json_extract(e.payload, '$.tokens_in'), 0) "
                "+ COALESCE(json_extract(e.payload, '$.tokens_out'), 0)), 0) "
                "FROM events e JOIN runs r ON r.run_id = e.run_id "
                "WHERE r.workspace_dir = ? AND substr(e.ts, 1, 10) = strftime('%Y-%m-%d', 'now')",
                (workspace_dir,),
            ).fetchone()
        return int(row[0] or 0)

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
