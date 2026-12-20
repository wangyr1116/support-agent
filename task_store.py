import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

DB_PATH = Path(os.getenv("TASK_DB_PATH", str(Path(__file__).with_name("agent_tasks.db"))))


def save_request_validation_log(record):
    with closing(sqlite3.connect(DB_PATH)) as connection, connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS request_validation_logs (
                request_id TEXT PRIMARY KEY,
                ticket_id TEXT NOT NULL,
                record_json TEXT NOT NULL
            )
        """)
        connection.execute(
            "INSERT INTO request_validation_logs VALUES (?, ?, ?)",
            (record["request_id"], record["ticket_id"], json.dumps(record, ensure_ascii=False)),
        )


def load_request_validation_log(request_id, ticket_id=None):
    if not DB_PATH.exists():
        return None

    with closing(sqlite3.connect(DB_PATH.as_uri() + "?mode=ro", uri=True)) as connection:
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'request_validation_logs'"
        ).fetchone()
        if table is None:
            return None
        row = connection.execute(
            "SELECT record_json FROM request_validation_logs "
            "WHERE request_id = ? AND (? IS NULL OR ticket_id = ?)",
            (request_id, ticket_id, ticket_id),
        ).fetchone()
    return json.loads(row[0]) if row else None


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
def save_ticket_detail(task_id,ticket,detail):
     updated_ticket = {**ticket, "detail": detail}
     with closing(sqlite3.connect(DB_PATH)) as connection:
        cursor = connection.execute(
            """
            UPDATE task_checkpoints
            SET ticket_json = ?, next_step = ?
            WHERE task_id = ? AND next_step = 'waiting_for_detail'
            """,
            (json.dumps(updated_ticket, ensure_ascii=False), "search_docs", task_id),
        )
        connection.commit()
        return cursor.rowcount == 1

def save_search_result(task_id, search_data):
    with closing(sqlite3.connect(DB_PATH)) as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS task_search_results (
                task_id TEXT PRIMARY KEY,
                result_json TEXT NOT NULL
            )
        """)
        with connection:
            cursor = connection.execute(
                """
                UPDATE task_checkpoints
                SET next_step = 'completed'
                WHERE task_id = ? AND next_step = 'search_docs'
                """,
                (task_id,),
            )
            if cursor.rowcount != 1:
                return False

            connection.execute(
                """
                INSERT INTO task_search_results (task_id, result_json)
                VALUES (?, ?)
                """,
                (task_id, json.dumps(search_data, ensure_ascii=False)),
            )
        return True
def load_search_result(task_id):
    if not DB_PATH.exists():
        return None

    with closing(sqlite3.connect(DB_PATH.as_uri() + "?mode=ro", uri=True)) as connection:
        table = connection.execute(
            """
            SELECT 1 FROM sqlite_master
            WHERE type = 'table' AND name = 'task_search_results'
            """
        ).fetchone()
        if table is None:
            return None

        row = connection.execute(
            "SELECT result_json FROM task_search_results WHERE task_id = ?",
            (task_id,),
        ).fetchone()

    if row is None:
        return None
    return json.loads(row[0])  # 把 row[0] 里的 JSON 文本转回 Python 字典

def save_ticket_advice(task_id, advice):
    with closing(sqlite3.connect(DB_PATH)) as connection, connection:
        cursor = connection.execute(
            """
            UPDATE task_search_results
            SET result_json = json_set(result_json, '$.advice', ?)
            WHERE task_id = ?
              AND EXISTS (
                  SELECT 1 FROM task_checkpoints
                  WHERE task_id = ? AND next_step = 'completed'
              )
            """,
            (advice, task_id, task_id),
        )
        return cursor.rowcount == 1


def resolve_ticket_task(task_id):
    with closing(sqlite3.connect(DB_PATH)) as connection, connection:
        cursor = connection.execute(
            "UPDATE task_checkpoints SET next_step = 'resolved' "
            "WHERE task_id = ? AND next_step IN ('completed', 'resolved')",
            (task_id,),
        )
        return cursor.rowcount == 1


def request_ticket_retest(task_id):
    with closing(sqlite3.connect(DB_PATH)) as connection, connection:
        cursor = connection.execute(
            "UPDATE task_checkpoints SET next_step = 'waiting_for_retest' "
            "WHERE task_id = ? AND next_step IN ('completed', 'waiting_for_retest')",
            (task_id,),
        )
        return cursor.rowcount == 1


def save_ticket_retest(task_id, observation):
    with closing(sqlite3.connect(DB_PATH)) as connection, connection:
        cursor = connection.execute(
            "UPDATE task_checkpoints SET next_step = 'search_docs' "
            "WHERE task_id = ? AND next_step = 'waiting_for_retest'",
            (task_id,),
        )
        if cursor.rowcount != 1:
            return False
        ticket_json, result_json = connection.execute(
            """
            SELECT c.ticket_json, r.result_json
            FROM task_checkpoints AS c JOIN task_search_results AS r USING (task_id)
            WHERE c.task_id = ?
            """,
            (task_id,),
        ).fetchone()
        ticket = json.loads(ticket_json)
        ticket.setdefault("round_history", []).append({
            "search": json.loads(result_json),
            "retest": observation,
        })
        ticket["retest"] = observation
        connection.execute(
            "UPDATE task_checkpoints SET ticket_json = ? WHERE task_id = ?",
            (json.dumps(ticket, ensure_ascii=False), task_id),
        )
        connection.execute("DELETE FROM task_search_results WHERE task_id = ?", (task_id,))
        return True


def save_ticket_auto_retest(task_id, retest_result):
    with closing(sqlite3.connect(DB_PATH)) as connection, connection:
        row = connection.execute(
            "SELECT ticket_json FROM task_checkpoints WHERE task_id = ?",
            (task_id,),
        ).fetchone()
        if row is None:
            return False

        ticket = json.loads(row[0])
        ticket["auto_retest"] = retest_result
        ticket.setdefault("auto_retest_history", []).append(retest_result)
        connection.execute(
            "UPDATE task_checkpoints SET ticket_json = ? WHERE task_id = ?",
            (json.dumps(ticket, ensure_ascii=False), task_id),
        )
        return True


def list_ticket_tasks():
    if not DB_PATH.exists():
        return []

    with closing(sqlite3.connect(DB_PATH.as_uri() + "?mode=ro", uri=True)) as connection:
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'task_checkpoints'"
        ).fetchone()
        if table is None:
            return []

        has_results = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'task_search_results'"
        ).fetchone()
        if has_results:
            rows = connection.execute("""
                SELECT c.task_id, c.ticket_json, c.next_step,
                       json_extract(r.result_json, '$.advice') IS NOT NULL
                FROM task_checkpoints AS c
                LEFT JOIN task_search_results AS r ON c.task_id = r.task_id
                ORDER BY c.rowid DESC
            """).fetchall()
        else:
            rows = connection.execute(
                "SELECT task_id, ticket_json, next_step, 0 "
                "FROM task_checkpoints ORDER BY rowid DESC"
            ).fetchall()

    tasks = []
    for task_id, ticket_json, next_step, has_advice in rows:
        ticket = json.loads(ticket_json)
        tasks.append({
            "task_id": task_id,
            "ticket_id": ticket.get("ticket_id") or "未知工单",
            "title": ticket.get("title") or "未记录标题",
            "next_step": next_step,
            "has_advice": bool(has_advice),
        })
    return tasks
