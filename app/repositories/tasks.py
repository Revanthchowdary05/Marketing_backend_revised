"""Task CRUD, dependency graph, activity log, templates, workload, and notifications SQL."""

from __future__ import annotations

import json
import sqlite3
from typing import Any


def task_dict(
    row: sqlite3.Row,
    dependencies: list[dict[str, Any]] | None = None,
    subtasks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": row["id"],
        "title": row["title"],
        "description": row["description"],
        "status": row["status"],
        "priority": row["priority"],
        "due_date": row["due_date"],
        "assignee_id": row["assignee_id"],
        "campaign_id": row["campaign_id"],
        "parent_task_id": row["parent_task_id"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if dependencies is not None:
        data["dependencies"] = dependencies
    if subtasks is not None:
        data["subtasks"] = subtasks
    return data


class TaskRepository:
    def insert_task(self, conn: sqlite3.Connection, row: dict[str, Any]) -> None:
        conn.execute(
            """
            INSERT INTO tasks (
                id, title, description, status, priority, due_date,
                assignee_id, campaign_id, parent_task_id, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                row["title"],
                row.get("description", ""),
                row.get("status", "todo"),
                row.get("priority", "medium"),
                row.get("due_date"),
                row.get("assignee_id"),
                row.get("campaign_id"),
                row.get("parent_task_id"),
                row.get("created_by"),
                row["created_at"],
                row["updated_at"],
            ),
        )

    def get_task(self, conn: sqlite3.Connection, task_id: str) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()

    def list_tasks(
        self,
        conn: sqlite3.Connection,
        *,
        assignee_id: str | None = None,
        status: str | None = None,
        campaign_id: str | None = None,
        parent_task_id: str | None = None,
    ) -> list[sqlite3.Row]:
        where = []
        params: list[Any] = []
        if assignee_id:
            where.append("assignee_id = ?")
            params.append(assignee_id)
        if status:
            where.append("status = ?")
            params.append(status)
        if campaign_id:
            where.append("campaign_id = ?")
            params.append(campaign_id)
        if parent_task_id:
            where.append("parent_task_id = ?")
            params.append(parent_task_id)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        return list(conn.execute(f"SELECT * FROM tasks {clause} ORDER BY created_at DESC, id DESC", params))

    def update_task(self, conn: sqlite3.Connection, task_id: str, fields: dict[str, Any]) -> int:
        assignments = [f"{k} = ?" for k in fields]
        params = list(fields.values()) + [task_id]
        cur = conn.execute(f"UPDATE tasks SET {', '.join(assignments)} WHERE id = ?", params)
        return cur.rowcount

    def delete_task(self, conn: sqlite3.Connection, task_id: str) -> int:
        cur = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        return cur.rowcount

    def list_subtasks(self, conn: sqlite3.Connection, parent_task_id: str) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM tasks WHERE parent_task_id = ? ORDER BY created_at ASC, id ASC",
            (parent_task_id,),
        )
        return [task_dict(r) for r in rows]

    def get_dependencies(self, conn: sqlite3.Connection, task_id: str) -> list[dict[str, Any]]:
        rows = conn.execute(
            """
            SELECT td.depends_on_id, t.title, t.status
            FROM task_dependencies td
            JOIN tasks t ON t.id = td.depends_on_id
            WHERE td.task_id = ?
            ORDER BY t.title ASC
            """,
            (task_id,),
        )
        return [dict(r) for r in rows]

    def list_dependency_edges(self, conn: sqlite3.Connection) -> list[tuple[str, str]]:
        rows = conn.execute("SELECT task_id, depends_on_id FROM task_dependencies")
        return [(str(r["task_id"]), str(r["depends_on_id"])) for r in rows]

    def insert_dependency(self, conn: sqlite3.Connection, task_id: str, depends_on_id: str) -> None:
        conn.execute(
            "INSERT OR IGNORE INTO task_dependencies (task_id, depends_on_id) VALUES (?, ?)",
            (task_id, depends_on_id),
        )

    def delete_dependency(self, conn: sqlite3.Connection, task_id: str, depends_on_id: str) -> int:
        cur = conn.execute(
            "DELETE FROM task_dependencies WHERE task_id = ? AND depends_on_id = ?",
            (task_id, depends_on_id),
        )
        return cur.rowcount

    def count_unfinished_dependencies(self, conn: sqlite3.Connection, task_id: str) -> int:
        row = conn.execute(
            """
            SELECT COUNT(*) AS n
            FROM task_dependencies td
            JOIN tasks dep ON dep.id = td.depends_on_id
            WHERE td.task_id = ? AND dep.status != 'done'
            """,
            (task_id,),
        ).fetchone()
        return int(row["n"]) if row else 0

    def insert_comment(
        self,
        conn: sqlite3.Connection,
        comment_id: str,
        task_id: str,
        author_id: str | None,
        body: str,
        created_at: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO task_comments (id, task_id, author_id, body, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (comment_id, task_id, author_id, body, created_at),
        )

    def list_comments(self, conn: sqlite3.Connection, task_id: str) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM task_comments WHERE task_id = ? ORDER BY created_at ASC, id ASC",
            (task_id,),
        )
        return [dict(r) for r in rows]

    def insert_activity(
        self,
        conn: sqlite3.Connection,
        activity_id: str,
        task_id: str,
        actor_id: str | None,
        field: str,
        old_value: str | None,
        new_value: str | None,
        created_at: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO task_activity (id, task_id, actor_id, field, old_value, new_value, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (activity_id, task_id, actor_id, field, old_value, new_value, created_at),
        )

    def list_activity(self, conn: sqlite3.Connection, task_id: str) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM task_activity WHERE task_id = ? ORDER BY created_at ASC, id ASC",
            (task_id,),
        )
        return [dict(r) for r in rows]

    def insert_template(self, conn: sqlite3.Connection, row: dict[str, Any]) -> None:
        conn.execute(
            """
            INSERT INTO task_templates (id, name, description, created_by, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (row["id"], row["name"], row["description"], row.get("created_by"), row["created_at"]),
        )

    def insert_template_item(self, conn: sqlite3.Connection, row: dict[str, Any]) -> None:
        conn.execute(
            """
            INSERT INTO task_template_items (
                id, template_id, item_key, title, description, priority,
                due_offset_days, parent_key, depends_on_keys
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                row["template_id"],
                row["item_key"],
                row["title"],
                row.get("description", ""),
                row.get("priority", "medium"),
                row.get("due_offset_days", 0),
                row.get("parent_key"),
                json.dumps(row.get("depends_on_keys", []), separators=(",", ":")),
            ),
        )

    def get_template(self, conn: sqlite3.Connection, template_id: str) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM task_templates WHERE id = ?", (template_id,)).fetchone()

    def list_templates(self, conn: sqlite3.Connection) -> list[sqlite3.Row]:
        return list(conn.execute("SELECT * FROM task_templates ORDER BY created_at DESC, id DESC"))

    def get_template_items(self, conn: sqlite3.Connection, template_id: str) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM task_template_items WHERE template_id = ? ORDER BY due_offset_days ASC, item_key ASC",
            (template_id,),
        )
        items = []
        for r in rows:
            item = dict(r)
            item["depends_on_keys"] = json.loads(item["depends_on_keys"] or "[]")
            items.append(item)
        return items

    def workload_per_assignee(self, conn: sqlite3.Connection) -> list[dict[str, Any]]:
        rows = conn.execute(
            """
            SELECT t.assignee_id, u.email AS assignee_email, t.status, COUNT(*) AS task_count
            FROM tasks t
            LEFT JOIN users u ON u.id = t.assignee_id
            GROUP BY t.assignee_id, u.email, t.status
            ORDER BY t.assignee_id ASC, t.status ASC
            """
        )
        return [dict(r) for r in rows]

    def find_overdue_tasks(self, conn: sqlite3.Connection, now_iso: str) -> list[sqlite3.Row]:
        return list(
            conn.execute(
                """
                SELECT * FROM tasks
                WHERE due_date IS NOT NULL
                  AND due_date < ?
                  AND status != 'done'
                  AND assignee_id IS NOT NULL
                """,
                (now_iso,),
            )
        )

    def insert_notification_idempotent(
        self,
        conn: sqlite3.Connection,
        *,
        notification_id: str,
        user_id: str,
        task_id: str,
        kind: str,
        ref: str,
        message: str,
        created_at: str,
    ) -> int:
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO notifications (id, user_id, task_id, kind, ref, message, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (notification_id, user_id, task_id, kind, ref, message, created_at),
        )
        return cur.rowcount

    def list_notifications(self, conn: sqlite3.Connection, user_id: str) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM notifications WHERE user_id = ? ORDER BY created_at DESC",
            (user_id,),
        )
        return [dict(r) for r in rows]

    def mark_notification_read(
        self, conn: sqlite3.Connection, notification_id: str, user_id: str, read_at: str
    ) -> int:
        cur = conn.execute(
            "UPDATE notifications SET read_at = COALESCE(read_at, ?) WHERE id = ? AND user_id = ?",
            (read_at, notification_id, user_id),
        )
        return cur.rowcount
