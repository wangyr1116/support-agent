import json
import sqlite3
from contextlib import closing
from pathlib import Path

DB_PATH = Path(__file__).with_name("agent_tasks.db")


def save_checkpoint(task_id, ticket, next_step):
    with closing(sqlite3.connect(DB_PATH)) as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS task_checkpoints (
                task_id TEXT PRIMARY KEY,
                ticket_json TEXT NOT NULL,
                next_step TEXT NOT NULL
            )
        """)
        connection.execute(
            "INSERT INTO task_checkpoints VALUES (?, ?, ?)",
            (task_id, json.dumps(ticket, ensure_ascii=False), next_step),
        )
        connection.commit()


def load_checkpoint(task_id):
    if not DB_PATH.exists():
        return None
    with closing(sqlite3.connect(DB_PATH.as_uri() + "?mode=ro", uri=True)) as connection:
        row = connection.execute(
            "SELECT task_id, ticket_json, next_step "
            "FROM task_checkpoints WHERE task_id = ?",
            (task_id,),
        ).fetchone()

    if row is None:
        return None

    return {
        "task_id": row[0],
        "ticket": json.loads(row[1]),
        "next_step": row[2],
    }


def mark_completed(task_id):
    with closing(sqlite3.connect(DB_PATH)) as connection:
        connection.execute(
            "UPDATE task_checkpoints SET next_step = ? WHERE task_id = ?",
            ("completed", task_id),
        )
        connection.commit()
