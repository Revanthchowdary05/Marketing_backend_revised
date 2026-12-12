"""Marketing task tracking, dependency DAG cycle detection, templates, workload, and overdue alerts."""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import timedelta
from typing import Any

from app.core.clock import parse_utc, utcnow_text
from app.core.errors import APIError, ValidationError
from app.core.ids import new_id
from app.db.connection import Database
from app.repositories.tasks import TaskRepository, task_dict
from app.schemas.validators import optional_str, require_choice, require_int, require_str

TASK_STATUSES = {"todo", "in_progress", "blocked", "done"}
TASK_PRIORITIES = {"low", "medium", "high", "urgent"}
repo = TaskRepository()


def _parse_due(raw: str | None, field: str = "due_date") -> str | None:
    if raw is None:
        return None
    try:
        dt = parse_utc(raw)
    except ValueError as exc:
        raise ValidationError(f"{field} must be a valid ISO-8601 date or timestamp", field) from exc
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _has_path_dfs(edges: list[tuple[str, str]], start: str, target: str) -> bool:
    """Return True if following outgoing dependency edges from `start` reaches `target`."""
    if start == target:
        return True
    adj: dict[str, list[str]] = defaultdict(list)
    for node, dep in edges:
        adj[node].append(dep)
    visited: set[str] = set()
    stack = [start]
    while stack:
        current = stack.pop()
        if current == target:
            return True
        if current in visited:
            continue
        visited.add(current)
        stack.extend(adj.get(current, ()))
    return False


class TaskService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create(self, data: dict[str, Any], actor_id: str | None = None) -> dict[str, Any]:
        title = require_str(data, "title", max_len=200)
        description = optional_str(data, "description", max_len=2000) or ""
        status = require_choice(data, "status", TASK_STATUSES) if "status" in data and data["status"] is not None else "todo"
        if status == "done":
            # New task has no dependencies yet, allowed unless blocked.
            pass
        priority = (
            require_choice(data, "priority", TASK_PRIORITIES)
            if "priority" in data and data["priority"] is not None
            else "medium"
        )
        due_date = _parse_due(optional_str(data, "due_date", max_len=64))
        assignee_id = optional_str(data, "assignee_id", max_len=64)
        campaign_id = optional_str(data, "campaign_id", max_len=64)
        parent_task_id = optional_str(data, "parent_task_id", max_len=64)
        task_id = new_id()
        now = utcnow_text()
        try:
            with self.db.transaction() as conn:
                if parent_task_id and repo.get_task(conn, parent_task_id) is None:
                    raise ValidationError("parent_task_id not found", "parent_task_id")
                repo.insert_task(
                    conn,
                    {
                        "id": task_id,
                        "title": title,
                        "description": description,
                        "status": status,
                        "priority": priority,
                        "due_date": due_date,
                        "assignee_id": assignee_id,
                        "campaign_id": campaign_id,
                        "parent_task_id": parent_task_id,
                        "created_by": actor_id,
                        "created_at": now,
                        "updated_at": now,
                    },
                )
                repo.insert_activity(conn, new_id(), task_id, actor_id, "status", None, status, now)
        except sqlite3.IntegrityError as exc:
            raise ValidationError("Invalid assignee_id or campaign_id reference", "task") from exc
        return self.get(task_id)

    def get(self, task_id: str) -> dict[str, Any]:
        with self.db.connection() as conn:
            row = repo.get_task(conn, task_id)
            if row is None:
                raise APIError(404, "not_found", "Task not found")
            deps = repo.get_dependencies(conn, task_id)
            subs = repo.list_subtasks(conn, task_id)
            return task_dict(row, dependencies=deps, subtasks=subs)

    def list_tasks(
        self,
        *,
        assignee_id: str | None = None,
        status: str | None = None,
        campaign_id: str | None = None,
        parent_task_id: str | None = None,
    ) -> list[dict[str, Any]]:
        if status and status not in TASK_STATUSES:
            raise APIError(400, "bad_request", "Invalid task status filter")
        with self.db.connection() as conn:
            rows = repo.list_tasks(
                conn,
                assignee_id=assignee_id,
                status=status,
                campaign_id=campaign_id,
                parent_task_id=parent_task_id,
            )
            return [task_dict(r, dependencies=repo.get_dependencies(conn, r["id"])) for r in rows]

    def update(self, task_id: str, data: dict[str, Any], actor_id: str | None = None) -> dict[str, Any]:
        fields: dict[str, Any] = {}
        if "title" in data:
            fields["title"] = require_str(data, "title", max_len=200)
        if "description" in data:
            fields["description"] = optional_str(data, "description", max_len=2000) or ""
        if "status" in data:
            fields["status"] = require_choice(data, "status", TASK_STATUSES)
        if "priority" in data:
            fields["priority"] = require_choice(data, "priority", TASK_PRIORITIES)
        if "due_date" in data:
            fields["due_date"] = _parse_due(optional_str(data, "due_date", max_len=64))
        if "assignee_id" in data:
            fields["assignee_id"] = optional_str(data, "assignee_id", max_len=64)
        if "campaign_id" in data:
            fields["campaign_id"] = optional_str(data, "campaign_id", max_len=64)
        if not fields:
            raise APIError(400, "bad_request", "No fields to update")
        now = utcnow_text()
        fields["updated_at"] = now

        try:
            with self.db.transaction() as conn:
                current = repo.get_task(conn, task_id)
                if current is None:
                    raise APIError(404, "not_found", "Task not found")
                if fields.get("status") == "done" and current["status"] != "done":
                    if repo.count_unfinished_dependencies(conn, task_id) > 0:
                        raise APIError(409, "conflict", "Cannot complete task with unfinished dependencies")
                repo.update_task(conn, task_id, fields)
                for key, new_val in fields.items():
                    if key == "updated_at":
                        continue
                    old_val = current[key]
                    if old_val != new_val:
                        repo.insert_activity(
                            conn,
                            new_id(),
                            task_id,
                            actor_id,
                            key,
                            None if old_val is None else str(old_val),
                            None if new_val is None else str(new_val),
                            now,
                        )
        except sqlite3.IntegrityError as exc:
            raise ValidationError("Invalid assignee_id or campaign_id reference", "task") from exc
        return self.get(task_id)

    def delete(self, task_id: str) -> dict[str, Any]:
        with self.db.transaction() as conn:
            if repo.delete_task(conn, task_id) == 0:
                raise APIError(404, "not_found", "Task not found")
        return {"id": task_id, "deleted": True}

    def add_dependency(self, task_id: str, data: dict[str, Any], actor_id: str | None = None) -> dict[str, Any]:
        depends_on_id = require_str(data, "depends_on_id", max_len=64)
        now = utcnow_text()
        with self.db.transaction() as conn:
            if repo.get_task(conn, task_id) is None:
                raise APIError(404, "not_found", "Task not found")
            if repo.get_task(conn, depends_on_id) is None:
                raise APIError(404, "not_found", "Dependency task not found")
            edges = repo.list_dependency_edges(conn)
            if _has_path_dfs(edges, depends_on_id, task_id):
                raise APIError(409, "conflict", "Adding this dependency creates a cycle")
            repo.insert_dependency(conn, task_id, depends_on_id)
            repo.insert_activity(conn, new_id(), task_id, actor_id, "dependency_added", None, depends_on_id, now)
        return self.get(task_id)

    def remove_dependency(self, task_id: str, depends_on_id: str, actor_id: str | None = None) -> dict[str, Any]:
        now = utcnow_text()
        with self.db.transaction() as conn:
            if repo.get_task(conn, task_id) is None:
                raise APIError(404, "not_found", "Task not found")
            if repo.delete_dependency(conn, task_id, depends_on_id) == 0:
                raise APIError(404, "not_found", "Dependency link not found")
            repo.insert_activity(conn, new_id(), task_id, actor_id, "dependency_removed", depends_on_id, None, now)
        return self.get(task_id)

    def add_comment(self, task_id: str, data: dict[str, Any], actor_id: str | None = None) -> dict[str, Any]:
        body = require_str(data, "body", max_len=4000)
        now = utcnow_text()
        comment_id = new_id()
        with self.db.transaction() as conn:
            if repo.get_task(conn, task_id) is None:
                raise APIError(404, "not_found", "Task not found")
            repo.insert_comment(conn, comment_id, task_id, actor_id, body, now)
            repo.insert_activity(conn, new_id(), task_id, actor_id, "comment", None, comment_id, now)
        return {"id": comment_id, "task_id": task_id, "author_id": actor_id, "body": body, "created_at": now}

    def list_comments(self, task_id: str) -> list[dict[str, Any]]:
        with self.db.connection() as conn:
            if repo.get_task(conn, task_id) is None:
                raise APIError(404, "not_found", "Task not found")
            return repo.list_comments(conn, task_id)

    def list_activity(self, task_id: str) -> list[dict[str, Any]]:
        with self.db.connection() as conn:
            if repo.get_task(conn, task_id) is None:
                raise APIError(404, "not_found", "Task not found")
            return repo.list_activity(conn, task_id)

    def create_template(self, data: dict[str, Any], actor_id: str | None = None) -> dict[str, Any]:
        name = require_str(data, "name", max_len=140)
        description = optional_str(data, "description", max_len=1000) or ""
        raw_items = data.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            raise ValidationError("items must be a non-empty list", "items")

        parsed_items: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        for item in raw_items:
            if not isinstance(item, dict):
                raise ValidationError("each template item must be an object", "items")
            item_key = require_str(item, "key", max_len=64)
            if item_key in seen_keys:
                raise ValidationError(f"Duplicate item key '{item_key}'", "items")
            seen_keys.add(item_key)
            title = require_str(item, "title", max_len=200)
            item_desc = optional_str(item, "description", max_len=2000) or ""
            priority = (
                require_choice(item, "priority", TASK_PRIORITIES)
                if "priority" in item and item["priority"] is not None
                else "medium"
            )
            offset = require_int(item, "due_offset_days", minimum=-365, maximum=365) if "due_offset_days" in item else 0
            parent_key = optional_str(item, "parent_key", max_len=64)
            deps = item.get("depends_on_keys") or []
            if not isinstance(deps, list) or not all(isinstance(d, str) for d in deps):
                raise ValidationError("depends_on_keys must be a list of item keys", "items")
            parsed_items.append(
                {
                    "id": new_id(),
                    "item_key": item_key,
                    "title": title,
                    "description": item_desc,
                    "priority": priority,
                    "due_offset_days": offset,
                    "parent_key": parent_key,
                    "depends_on_keys": deps,
                }
            )

        edges: list[tuple[str, str]] = []
        for item in parsed_items:
            if item["parent_key"] and item["parent_key"] not in seen_keys:
                raise ValidationError(f"Unknown parent_key '{item['parent_key']}'", "items")
            for dep_key in item["depends_on_keys"]:
                if dep_key not in seen_keys:
                    raise ValidationError(f"Unknown depends_on_key '{dep_key}'", "items")
                if _has_path_dfs(edges, dep_key, item["item_key"]):
                    raise APIError(409, "conflict", "Template dependency graph contains a cycle")
                edges.append((item["item_key"], dep_key))

        template_id = new_id()
        now = utcnow_text()
        try:
            with self.db.transaction() as conn:
                repo.insert_template(
                    conn,
                    {
                        "id": template_id,
                        "name": name,
                        "description": description,
                        "created_by": actor_id,
                        "created_at": now,
                    },
                )
                for item in parsed_items:
                    item["template_id"] = template_id
                    repo.insert_template_item(conn, item)
        except sqlite3.IntegrityError as exc:
            raise APIError(409, "conflict", "A task template with this name already exists") from exc
        return self.get_template(template_id)

    def list_templates(self) -> list[dict[str, Any]]:
        with self.db.connection() as conn:
            rows = repo.list_templates(conn)
            return [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "description": r["description"],
                    "created_by": r["created_by"],
                    "created_at": r["created_at"],
                    "items": repo.get_template_items(conn, r["id"]),
                }
                for r in rows
            ]

    def get_template(self, template_id: str) -> dict[str, Any]:
        with self.db.connection() as conn:
            row = repo.get_template(conn, template_id)
            if row is None:
                raise APIError(404, "not_found", "Task template not found")
            items = repo.get_template_items(conn, template_id)
        return {
            "id": row["id"],
            "name": row["name"],
            "description": row["description"],
            "created_by": row["created_by"],
            "created_at": row["created_at"],
            "items": items,
        }

    def instantiate_template(
        self, template_id: str, data: dict[str, Any], actor_id: str | None = None
    ) -> dict[str, Any]:
        anchor_raw = require_str(data, "anchor_date", max_len=64)
        try:
            anchor_dt = parse_utc(anchor_raw)
        except ValueError as exc:
            raise ValidationError("anchor_date must be an ISO-8601 date or timestamp", "anchor_date") from exc
        campaign_id = optional_str(data, "campaign_id", max_len=64)
        assignee_id = optional_str(data, "assignee_id", max_len=64)
        now = utcnow_text()

        with self.db.transaction() as conn:
            tpl = repo.get_template(conn, template_id)
            if tpl is None:
                raise APIError(404, "not_found", "Task template not found")
            items = repo.get_template_items(conn, template_id)
            key_to_id = {item["item_key"]: new_id() for item in items}

            # Insert parents before children when possible; SQLite checks FK at statement end,
            # so topological order for parent_key ensures parent tasks exist first.
            remaining = list(items)
            created_keys: set[str] = set()
            ordered_items: list[dict[str, Any]] = []
            while remaining:
                progressed = False
                for item in list(remaining):
                    pk = item["parent_key"]
                    if pk is None or pk in created_keys:
                        ordered_items.append(item)
                        created_keys.add(item["item_key"])
                        remaining.remove(item)
                        progressed = True
                if not progressed:
                    raise APIError(409, "conflict", "Template parent_key hierarchy contains a cycle")

            created_ids: list[str] = []
            for item in ordered_items:
                tid = key_to_id[item["item_key"]]
                due_iso = (anchor_dt + timedelta(days=int(item["due_offset_days"]))).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                parent_id = key_to_id[item["parent_key"]] if item["parent_key"] else None
                repo.insert_task(
                    conn,
                    {
                        "id": tid,
                        "title": item["title"],
                        "description": item["description"],
                        "status": "todo",
                        "priority": item["priority"],
                        "due_date": due_iso,
                        "assignee_id": assignee_id,
                        "campaign_id": campaign_id,
                        "parent_task_id": parent_id,
                        "created_by": actor_id,
                        "created_at": now,
                        "updated_at": now,
                    },
                )
                repo.insert_activity(conn, new_id(), tid, actor_id, "status", None, "todo", now)
                created_ids.append(tid)

            for item in ordered_items:
                tid = key_to_id[item["item_key"]]
                for dep_key in item["depends_on_keys"]:
                    dep_id = key_to_id[dep_key]
                    repo.insert_dependency(conn, tid, dep_id)
                    repo.insert_activity(conn, new_id(), tid, actor_id, "dependency_added", None, dep_id, now)

            tasks_out = [
                task_dict(
                    repo.get_task(conn, tid),  # type: ignore[arg-type]
                    dependencies=repo.get_dependencies(conn, tid),
                    subtasks=repo.list_subtasks(conn, tid),
                )
                for tid in created_ids
            ]

        return {"template_id": template_id, "tasks": tasks_out}

    def workload(self) -> list[dict[str, Any]]:
        with self.db.connection() as conn:
            return repo.workload_per_assignee(conn)

    def check_overdue_tasks(self) -> int:
        now = utcnow_text()
        created = 0
        with self.db.transaction() as conn:
            overdue = repo.find_overdue_tasks(conn, now)
            for task in overdue:
                due_ref = str(task["due_date"])[:10]
                created += repo.insert_notification_idempotent(
                    conn,
                    notification_id=new_id(),
                    user_id=str(task["assignee_id"]),
                    task_id=str(task["id"]),
                    kind="task_overdue",
                    ref=due_ref,
                    message=f"Task '{task['title']}' is overdue (due {task['due_date']})",
                    created_at=now,
                )
        return created

    def list_notifications(self, user_id: str) -> list[dict[str, Any]]:
        with self.db.connection() as conn:
            return repo.list_notifications(conn, user_id)

    def mark_notification_read(self, notification_id: str, user_id: str) -> dict[str, Any]:
        with self.db.transaction() as conn:
            if repo.mark_notification_read(conn, notification_id, user_id, utcnow_text()) == 0:
                raise APIError(404, "not_found", "Notification not found")
        return {"id": notification_id, "read": True}
