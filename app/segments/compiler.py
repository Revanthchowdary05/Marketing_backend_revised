"""Compile whitelisted segment rule trees into SQLAlchemy 2.x expressions and parameterized SQL."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import ColumnElement, and_, exists, func, not_, or_, select
from sqlalchemy.dialects import sqlite as sqlite_dialect

from app.core.errors import ValidationError
from app.db.models import Consent, Customer, CustomerTag, Tag

DIRECT_COLUMNS: dict[str, Any] = {
    "email": Customer.email,
    "first_name": Customer.first_name,
    "last_name": Customer.last_name,
    "phone": Customer.phone,
    "created_at": Customer.created_at,
    "updated_at": Customer.updated_at,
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


def _compile_column_expr(col: Any, op: str, value: Any) -> ColumnElement[bool]:
    if op == "eq":
        return col == _validate_scalar(value, op)
    if op == "neq":
        val = _validate_scalar(value, op)
        return or_(col.is_(None), col != val)
    if op == "contains":
        return col.like(f"%{_validate_scalar(value, op)}%")
    if op == "starts_with":
        return col.like(f"{_validate_scalar(value, op)}%")
    if op == "gt":
        return col > _validate_scalar(value, op)
    if op == "gte":
        return col >= _validate_scalar(value, op)
    if op == "lt":
        return col < _validate_scalar(value, op)
    if op == "lte":
        return col <= _validate_scalar(value, op)
    if op == "in":
        return col.in_(_validate_list(value, op))
    if op == "not_in":
        return col.not_in(_validate_list(value, op))
    if op == "is_null":
        return col.is_(None)
    if op == "not_null":
        return col.is_not(None)
    raise ValidationError(f"Unsupported operator '{op}'", "rules")


def _compile_tag_expr(op: str, value: Any) -> ColumnElement[bool]:
    if op in ("eq", "neq"):
        val = str(_validate_scalar(value, op)).strip().lower()
        sub = (
            select(1)
            .select_from(CustomerTag.__table__.join(Tag.__table__, Tag.id == CustomerTag.tag_id))
            .where(and_(CustomerTag.customer_id == Customer.id, Tag.name == val))
        )
        return exists(sub) if op == "eq" else not_(exists(sub))
    if op in ("in", "not_in"):
        items = [str(item).strip().lower() for item in _validate_list(value, op)]
        sub = (
            select(1)
            .select_from(CustomerTag.__table__.join(Tag.__table__, Tag.id == CustomerTag.tag_id))
            .where(and_(CustomerTag.customer_id == Customer.id, Tag.name.in_(items)))
        )
        return exists(sub) if op == "in" else not_(exists(sub))
    raise ValidationError(f"Operator '{op}' is not supported on field 'tag'", "rules")


def _compile_consent_expr(channel: str, op: str, value: Any) -> ColumnElement[bool]:
    if op not in ("eq", "neq"):
        raise ValidationError(f"Operator '{op}' is not supported on consent fields", "rules")
    val = str(_validate_scalar(value, op))
    if val not in ("opted_in", "opted_out"):
        raise ValidationError("consent value must be 'opted_in' or 'opted_out'", "rules")
    sub = select(1).where(
        and_(Consent.customer_id == Customer.id, Consent.channel == channel, Consent.status == val)
    )
    return exists(sub) if op == "eq" else not_(exists(sub))


def _compile_node(node: Any, depth: int = 0) -> ColumnElement[bool]:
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
        compiled_children = [_compile_node(child, depth + 1) for child in children]
        return and_(*compiled_children) if logic.upper() == "AND" else or_(*compiled_children)

    field = node.get("field")
    operator = node.get("operator")
    if not isinstance(field, str) or not isinstance(operator, str):
        raise ValidationError("Leaf condition must specify string 'field' and 'operator'", "rules")
    if operator not in ALL_OPS:
        raise ValidationError(f"Unsupported operator '{operator}'", "rules")
    value = node.get("value")

    if field in DIRECT_COLUMNS:
        return _compile_column_expr(DIRECT_COLUMNS[field], operator, value)
    if field == "tag":
        return _compile_tag_expr(operator, value)
    if field.startswith("consent."):
        channel = field.split(".", 1)[1]
        if channel not in CHANNELS:
            raise ValidationError("consent field must be consent.email, consent.sms, or consent.push", "rules")
        return _compile_consent_expr(channel, operator, value)
    if field.startswith("attr."):
        key = field.split(".", 1)[1]
        if not ATTR_KEY_RE.match(key):
            raise ValidationError("Attribute key must be a valid short identifier", "rules")
        return _compile_column_expr(func.json_extract(Customer.attributes, f"$.{key}"), operator, value)

    raise ValidationError(f"Unsupported segment field '{field}'", "rules")


def compile_segment_expr(rules: Any) -> ColumnElement[bool]:
    """Validate and compile a segment rule tree into a SQLAlchemy 2.x ColumnElement."""
    return _compile_node(rules, depth=0)


def compile_segment_rules(rules: Any) -> tuple[str, list[Any]]:
    """Compile a segment rule tree via SQLAlchemy into (where_sql, positional_params)."""
    expr = compile_segment_expr(rules)
    compiled = expr.compile(dialect=sqlite_dialect.dialect())
    params_dict = compiled.params
    ordered_params = [params_dict[name] for name in (compiled.positiontup or ())]
    # Match table alias `c` used in SegmentRepository/CampaignRepository queries.
    sql_text = str(compiled).replace("customers.", "c.")
    return sql_text, ordered_params
