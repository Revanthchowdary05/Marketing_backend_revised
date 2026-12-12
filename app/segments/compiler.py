"""Compile whitelisted segment rule trees into parameterized SQL WHERE clauses."""

from __future__ import annotations

import re
from typing import Any

from app.core.errors import ValidationError

DIRECT_FIELDS: dict[str, str] = {
    "email": "c.email",
    "first_name": "c.first_name",
    "last_name": "c.last_name",
    "phone": "c.phone",
    "created_at": "c.created_at",
    "updated_at": "c.updated_at",
}

ATTR_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
CHANNELS = ("email", "sms", "push")
SCALAR_OPS = ("eq", "neq", "contains", "starts_with", "gt", "gte", "lt", "lte")
LIST_OPS = ("in", "not_in")
NULL_OPS = ("is_null", "not_null")
ALL_OPS = set(SCALAR_OPS) | set(LIST_OPS) | set(NULL_OPS)
MAX_DEPTH = 6


def _validate_scalar(value: Any, operator: str) -> str | int | float | bool:
    if isinstance(value, (dict, list)) or value is None:
        raise ValidationError(f"value for operator '{operator}' must be a scalar", "rules")
    return value


def _validate_list(value: Any, operator: str) -> list[Any]:
    if not isinstance(value, list) or not value:
        raise ValidationError(f"value for operator '{operator}' must be a non-empty list", "rules")
    for item in value:
        if isinstance(item, (dict, list)) or item is None:
            raise ValidationError(f"list items for '{operator}' must be scalars", "rules")
    return value


def _compile_column_condition(expr: str, op: str, value: Any, prefix_params: list[Any] | None = None) -> tuple[str, list[Any]]:
    params = list(prefix_params or [])
    if op == "eq":
        val = _validate_scalar(value, op)
        return f"{expr} = ?", params + [val]
    if op == "neq":
        val = _validate_scalar(value, op)
        return f"({expr} IS NULL OR {expr} != ?)", params + [val]
    if op == "contains":
        val = _validate_scalar(value, op)
        return f"{expr} LIKE ?", params + [f"%{val}%"]
    if op == "starts_with":
        val = _validate_scalar(value, op)
        return f"{expr} LIKE ?", params + [f"{val}%"]
    if op == "gt":
        return f"{expr} > ?", params + [_validate_scalar(value, op)]
    if op == "gte":
        return f"{expr} >= ?", params + [_validate_scalar(value, op)]
    if op == "lt":
        return f"{expr} < ?", params + [_validate_scalar(value, op)]
    if op == "lte":
        return f"{expr} <= ?", params + [_validate_scalar(value, op)]
    if op in ("in", "not_in"):
        items = _validate_list(value, op)
        placeholders = ",".join("?" for _ in items)
        sql_op = "IN" if op == "in" else "NOT IN"
        return f"{expr} {sql_op} ({placeholders})", params + items
    if op == "is_null":
        return f"{expr} IS NULL", params
    if op == "not_null":
        return f"{expr} IS NOT NULL", params
    raise ValidationError(f"Unsupported operator '{op}'", "rules")


def _compile_tag(op: str, value: Any) -> tuple[str, list[Any]]:
    if op == "eq":
        val = str(_validate_scalar(value, op)).strip().lower()
        return (
            "EXISTS (SELECT 1 FROM customer_tags ct JOIN tags t ON t.id = ct.tag_id "
            "WHERE ct.customer_id = c.id AND t.name = ?)",
            [val],
        )
    if op == "neq":
        val = str(_validate_scalar(value, op)).strip().lower()
        return (
            "NOT EXISTS (SELECT 1 FROM customer_tags ct JOIN tags t ON t.id = ct.tag_id "
            "WHERE ct.customer_id = c.id AND t.name = ?)",
            [val],
        )
    if op in ("in", "not_in"):
        items = [str(item).strip().lower() for item in _validate_list(value, op)]
        placeholders = ",".join("?" for _ in items)
        prefix = "EXISTS" if op == "in" else "NOT EXISTS"
        return (
            f"{prefix} (SELECT 1 FROM customer_tags ct JOIN tags t ON t.id = ct.tag_id "
            f"WHERE ct.customer_id = c.id AND t.name IN ({placeholders}))",
            items,
        )
    raise ValidationError(f"Operator '{op}' is not supported on field 'tag'", "rules")


def _compile_consent(channel: str, op: str, value: Any) -> tuple[str, list[Any]]:
    if op not in ("eq", "neq"):
        raise ValidationError(f"Operator '{op}' is not supported on consent fields", "rules")
    val = str(_validate_scalar(value, op))
    if val not in ("opted_in", "opted_out"):
        raise ValidationError("consent value must be 'opted_in' or 'opted_out'", "rules")
    prefix = "EXISTS" if op == "eq" else "NOT EXISTS"
    return (
        f"{prefix} (SELECT 1 FROM consents cs WHERE cs.customer_id = c.id AND cs.channel = ? AND cs.status = ?)",
        [channel, val],
    )


def _compile_node(node: Any, depth: int = 0) -> tuple[str, list[Any]]:
    if depth > MAX_DEPTH:
        raise ValidationError(f"Segment rule nesting exceeds maximum depth of {MAX_DEPTH}", "rules")
    if not isinstance(node, dict):
        raise ValidationError("Each segment rule node must be an object", "rules")

    if "op" in node:
        logic = node.get("op")
        if not isinstance(logic, str) or logic.upper() not in ("AND", "OR"):
            raise ValidationError("Group 'op' must be AND or OR", "rules")
        children = node.get("conditions")
        if not isinstance(children, list) or not children:
            raise ValidationError("Group 'conditions' must be a non-empty list", "rules")
        parts: list[str] = []
        params: list[Any] = []
        for child in children:
            sql, child_params = _compile_node(child, depth + 1)
            parts.append(f"({sql})")
            params.extend(child_params)
        joiner = f" {logic.upper()} "
        return joiner.join(parts), params

    field = node.get("field")
    operator = node.get("operator")
    if not isinstance(field, str) or not isinstance(operator, str):
        raise ValidationError("Leaf condition must specify string 'field' and 'operator'", "rules")
    if operator not in ALL_OPS:
        raise ValidationError(f"Unsupported operator '{operator}'", "rules")
    value = node.get("value")

    if field in DIRECT_FIELDS:
        return _compile_column_condition(DIRECT_FIELDS[field], operator, value)
    if field == "tag":
        return _compile_tag(operator, value)
    if field.startswith("consent."):
        channel = field.split(".", 1)[1]
        if channel not in CHANNELS:
            raise ValidationError("consent field must be consent.email, consent.sms, or consent.push", "rules")
        return _compile_consent(channel, operator, value)
    if field.startswith("attr."):
        key = field.split(".", 1)[1]
        if not ATTR_KEY_RE.match(key):
            raise ValidationError("Attribute key must be a valid short identifier", "rules")
        # Bind JSON path as a SQL parameter so user input never becomes SQL text.
        return _compile_column_condition("json_extract(c.attributes, ?)", operator, value, prefix_params=[f"$.{key}"])

    raise ValidationError(f"Unsupported segment field '{field}'", "rules")


def compile_segment_rules(rules: Any) -> tuple[str, list[Any]]:
    """Validate and compile a segment rule tree into (where_sql, bound_params)."""
    return _compile_node(rules, depth=0)
