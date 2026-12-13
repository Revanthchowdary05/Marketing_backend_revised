"""Customer CRUD, tags, consents, and keyset pagination FastAPI routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from app.api.deps import ALL_ROLES, WRITER_ROLES, get_customers_service, require_role
from app.schemas.api_models import (
    ConsentUpdateRequest,
    CustomerCreateRequest,
    CustomerUpdateRequest,
    TagAddRequest,
)
from app.services.customers import CustomerService


def build_customer_router() -> APIRouter:
    router = APIRouter(prefix="/customers", tags=["customers"])

    @router.post("", status_code=201)
    def create_customer(
        payload: CustomerCreateRequest,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        customers: CustomerService = Depends(get_customers_service),
    ) -> dict[str, Any]:
        return customers.create(payload.model_dump(), actor_id=user["id"])

    @router.get("")
    def list_customers(
        limit: int = Query(default=50),
        sort: str = Query(default="created_at"),
        direction: str = Query(default="desc"),
        cursor: str | None = Query(default=None),
        email: str | None = Query(default=None),
        q: str | None = Query(default=None),
        tag: str | None = Query(default=None),
        created_after: str | None = Query(default=None),
        created_before: str | None = Query(default=None),
        consent_channel: str | None = Query(default=None),
        consent_status: str | None = Query(default=None),
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        customers: CustomerService = Depends(get_customers_service),
    ) -> dict[str, Any]:
        return customers.list_customers(
            limit=limit,
            sort=sort,
            direction=direction,
            cursor=cursor,
            email=email,
            q=q,
            tag=tag,
            created_after=created_after,
            created_before=created_before,
            consent_channel=consent_channel,
            consent_status=consent_status,
        )

    @router.get("/{customer_id}")
    def get_customer(
        customer_id: str,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        customers: CustomerService = Depends(get_customers_service),
    ) -> dict[str, Any]:
        return customers.get(customer_id)

    @router.patch("/{customer_id}")
    def update_customer(
        customer_id: str,
        payload: CustomerUpdateRequest,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        customers: CustomerService = Depends(get_customers_service),
    ) -> dict[str, Any]:
        return customers.update(customer_id, payload.model_dump(exclude_unset=True), actor_id=user["id"])

    @router.delete("/{customer_id}")
    def delete_customer(
        customer_id: str,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        customers: CustomerService = Depends(get_customers_service),
    ) -> dict[str, Any]:
        return customers.delete(customer_id, actor_id=user["id"])

    @router.post("/{customer_id}/tags")
    def add_tag(
        customer_id: str,
        payload: TagAddRequest,
        _user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        customers: CustomerService = Depends(get_customers_service),
    ) -> dict[str, Any]:
        return customers.add_tag(customer_id, payload.model_dump())

    @router.delete("/{customer_id}/tags/{name}")
    def remove_tag(
        customer_id: str,
        name: str,
        _user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        customers: CustomerService = Depends(get_customers_service),
    ) -> dict[str, Any]:
        return customers.remove_tag(customer_id, name)

    @router.put("/{customer_id}/consents/{channel}")
    def set_consent(
        customer_id: str,
        channel: str,
        payload: ConsentUpdateRequest,
        _user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        customers: CustomerService = Depends(get_customers_service),
    ) -> dict[str, Any]:
        return customers.set_consent(customer_id, channel, payload.model_dump())

    return router
