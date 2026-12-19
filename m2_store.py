"""Support Agent M2 排障会话与 run 的 SQLite 持久化。

门户拥有工单状态；这里只保存 Agent 自己的诊断过程、工具轨迹和回填重试状态。
"""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

DB_PATH = Path(
    os.getenv("M2_DB_PATH")
    or (Path(__file__).resolve().parent / "data" / "m2_diagnostic_runs.db")
)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _json_dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _json_load(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


@contextmanager
def db():
    connection = connect()
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init_db() -> None:
    with db() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS m2_sessions (
                task_id TEXT PRIMARY KEY,
                ticket_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_m2_sessions_ticket
                ON m2_sessions(ticket_id, created_at);

            CREATE TABLE IF NOT EXISTS m2_runs (
                run_id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                ticket_id TEXT NOT NULL,
                request_id TEXT,
                status TEXT NOT NULL,
                diagnosis TEXT,
                plan_json TEXT,
                tool_trace_json TEXT,
                replay_json TEXT,
                portal_start_json TEXT,
                portal_finalize_json TEXT,
                finalize_payload_json TEXT,
                callback_status TEXT NOT NULL DEFAULT 'pending',
                callback_error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_m2_runs_ticket
                ON m2_runs(ticket_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_m2_runs_callback
                ON m2_runs(callback_status, updated_at);
            """
        )


def create_session(ticket_id: str, task_id: str | None = None) -> str:
    task_id = task_id or f"task-{uuid.uuid4().hex}"
    now = _now()
    with db() as connection:
        connection.execute(
            """
            INSERT OR IGNORE INTO m2_sessions(task_id, ticket_id, created_at, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            (task_id, ticket_id, now, now),
        )
    return task_id


def latest_session(ticket_id: str) -> str | None:
    with db() as connection:
        row = connection.execute(
            """
            SELECT task_id FROM m2_sessions
            WHERE ticket_id=? ORDER BY created_at DESC, task_id DESC LIMIT 1
            """,
            (ticket_id,),
        ).fetchone()
    return row["task_id"] if row else None


def list_sessions(ticket_id: str) -> list[dict[str, Any]]:
    with db() as connection:
        rows = connection.execute(
            """
            SELECT task_id, ticket_id, created_at, updated_at
            FROM m2_sessions WHERE ticket_id=?
            ORDER BY created_at DESC, task_id DESC
            """,
            (ticket_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def create_run(
    *,
    ticket_id: str,
    task_id: str,
    run_id: str,
    request_id: str | None,
) -> dict[str, Any]:
    now = _now()
    with db() as connection:
        connection.execute(
            """
            INSERT OR IGNORE INTO m2_runs (
                run_id, task_id, ticket_id, request_id, status,
                tool_trace_json, callback_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'running', '[]', 'pending', ?, ?)
            """,
            (run_id, task_id, ticket_id, request_id, now, now),
        )
    return get_run(run_id)  # type: ignore[return-value]


def claim_run(ticket_id: str, task_id: str, run_id: str, mode: str) -> bool:
    now = _now()
    with db() as connection:
        cursor = connection.execute(
            """INSERT OR IGNORE INTO m2_runs
            (run_id, task_id, ticket_id, status, plan_json, tool_trace_json,
             callback_status, created_at, updated_at)
            VALUES (?, ?, ?, 'running', ?, '[]', 'pending', ?, ?)""",
            (run_id, task_id, ticket_id, _json_dump({"mode": mode}), now, now),
        )
        return cursor.rowcount == 1


def get_run(run_id: str) -> dict[str, Any] | None:
    with db() as connection:
        row = connection.execute(
            "SELECT * FROM m2_runs WHERE run_id=?", (run_id,)
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    for key in ("plan_json", "tool_trace_json", "replay_json",
                "portal_start_json", "portal_finalize_json", "finalize_payload_json"):
        result[key.removesuffix("_json")] = _json_load(result.pop(key), None)
    return result


def list_runs(ticket_id: str) -> list[dict[str, Any]]:
    with db() as connection:
        rows = connection.execute(
            "SELECT run_id FROM m2_runs WHERE ticket_id=? ORDER BY created_at ASC, run_id ASC",
            (ticket_id,),
        ).fetchall()
    return [get_run(row["run_id"]) for row in rows]  # type: ignore[list-item]


def save_run_progress(
    run_id: str,
    *,
    request_id: str | None = None,
    tool_trace: list[dict[str, Any]] | None = None,
    portal_start: dict[str, Any] | None = None,
) -> None:
    current = get_run(run_id)
    if current is None:
        return
    trace = tool_trace if tool_trace is not None else current.get("tool_trace") or []
    start = portal_start if portal_start is not None else current.get("portal_start")
    with db() as connection:
        connection.execute(
            """
            UPDATE m2_runs
            SET request_id=COALESCE(?, request_id),
                tool_trace_json=?,
                portal_start_json=?,
                updated_at=?
            WHERE run_id=?
            """,
            (request_id, _json_dump(trace), _json_dump(start), _now(), run_id),
        )


def complete_run(
    run_id: str,
    *,
    status: str,
    diagnosis: str,
    plan: dict[str, Any],
    tool_trace: list[dict[str, Any]],
    replay: dict[str, Any] | None,
    finalize_payload: dict[str, Any],
    portal_finalize: dict[str, Any] | None = None,
    callback_status: str = "pending",
    callback_error: str | None = None,
) -> dict[str, Any] | None:
    with db() as connection:
        connection.execute(
            """
            UPDATE m2_runs
            SET status=?,
                diagnosis=?,
                plan_json=?,
                tool_trace_json=?,
                replay_json=?,
                finalize_payload_json=?,
                portal_finalize_json=?,
                callback_status=?,
                callback_error=?,
                updated_at=?
            WHERE run_id=?
            """,
            (
                status,
                diagnosis,
                _json_dump(plan),
                _json_dump(tool_trace),
                _json_dump(replay),
                _json_dump(finalize_payload),
                _json_dump(portal_finalize),
                callback_status,
                callback_error,
                _now(),
                run_id,
            ),
        )
    return get_run(run_id)


def update_callback(
    run_id: str,
    *,
    callback_status: str,
    portal_finalize: dict[str, Any] | None = None,
    callback_error: str | None = None,
) -> dict[str, Any] | None:
    with db() as connection:
        connection.execute(
            """
            UPDATE m2_runs
            SET callback_status=?,
                portal_finalize_json=COALESCE(?, portal_finalize_json),
                callback_error=?,
                updated_at=?
            WHERE run_id=?
            """,
            (
                callback_status,
                _json_dump(portal_finalize) if portal_finalize is not None else None,
                callback_error,
                _now(),
                run_id,
            ),
        )
    return get_run(run_id)
