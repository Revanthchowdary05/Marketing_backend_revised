"""Pydantic v2 request schemas for FastAPI validation and OpenAPI/Swagger UI."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class RegisterRequest(BaseModel):
    email: str = Field(..., examples=["admin@marketing.local"])
    password: str = Field(..., examples=["Password123!"])
    full_name: str | None = Field(default="", examples=["Admin User"])
    role: str | None = Field(default=None, examples=["admin"])


class LoginRequest(BaseModel):
    email: str = Field(..., examples=["admin@marketing.local"])
    password: str = Field(..., examples=["Password123!"])


class RefreshRequest(BaseModel):
    refresh_token: str


class RoleUpdateRequest(BaseModel):
    role: str = Field(..., examples=["marketer"])


class ApiKeyCreateRequest(BaseModel):
    name: str = Field(..., examples=["ci-sync"])


class CustomerCreateRequest(BaseModel):
    email: str = Field(..., examples=["ada@example.com"])
    first_name: str = Field(..., examples=["Ada"])
    last_name: str = Field(..., examples=["Lovelace"])
    phone: str | None = Field(default=None, examples=["+15551234567"])
    attributes: dict[str, Any] = Field(default_factory=dict, examples=[{"plan": "pro", "city": "London"}])
    tags: list[str] = Field(default_factory=list, examples=[["vip", "newsletter"]])


class CustomerUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    email: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    phone: str | None = None
    attributes: dict[str, Any] | None = None
    tags: list[str] | None = None


class TagAddRequest(BaseModel):
    name: str = Field(..., examples=["vip"])


class ConsentUpdateRequest(BaseModel):
    status: str = Field(..., examples=["opted_in"])


class SegmentCreateRequest(BaseModel):
    name: str = Field(..., examples=["VIP Pro"])
    description: str | None = Field(default="", examples=["Active VIP users on pro plan"])
    rules: dict[str, Any] = Field(
        ...,
        examples=[
            {
                "op": "AND",
                "conditions": [
                    {"field": "tag", "operator": "eq", "value": "vip"},
                    {"field": "attr.plan", "operator": "eq", "value": "pro"},
                ],
            }
        ],
    )


class SegmentUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    rules: dict[str, Any] | None = None


class TemplateCreateRequest(BaseModel):
    name: str = Field(..., examples=["Spring Welcome"])
    channel: str = Field(..., examples=["email"])
    subject: str | None = Field(default="", examples=["Hi {{first_name}}"])
    body: str = Field(..., examples=["Welcome {{first_name}} ({{attr.plan}})!"])


class TemplateUpdateRequest(BaseModel):
    name: str | None = None
    subject: str | None = None
    body: str | None = None


class TemplatePreviewRequest(BaseModel):
    customer_id: str
    version: int | None = None
    strict: bool | None = False
    variables: dict[str, Any] | None = None


class CampaignVariantInput(BaseModel):
    name: str | None = Field(default=None, examples=["A"])
    template_id: str | None = None
    template_version_id: str | None = None
    traffic_pct: int = Field(..., examples=[100])


class CampaignCreateRequest(BaseModel):
    name: str = Field(..., examples=["Spring Launch"])
    channel: str = Field(..., examples=["email"])
    scheduled_at: str | None = None
    budget: float | None = Field(default=0.0, examples=[500.0])
    owner_id: str | None = None
    include_segment_ids: list[str]
    exclude_segment_ids: list[str] | None = None
    variants: list[CampaignVariantInput]


class CampaignUpdateRequest(BaseModel):
    name: str | None = None
    scheduled_at: str | None = None
    budget: float | None = None
    owner_id: str | None = None
    include_segment_ids: list[str] | None = None
    exclude_segment_ids: list[str] | None = None
    variants: list[CampaignVariantInput] | None = None


class CampaignLaunchRequest(BaseModel):
    version: int | None = None
