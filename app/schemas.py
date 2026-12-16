import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator


class Category(StrEnum):
    SHIPPING = "配送"
    RETURNS = "返品・交換"
    PAYMENT = "決済"
    PRODUCT = "商品"
    ACCOUNT = "アカウント"
    OTHER = "その他"


class Urgency(StrEnum):
    HIGH = "高"
    MEDIUM = "中"
    LOW = "低"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, hide_input_in_errors=True)


class InquiryInput(StrictModel):
    source: Literal["gmail"] = "gmail"
    source_message_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_-]+$")
    received_at: AwareDatetime
    subject: str = Field(default="", max_length=200)
    body: str = Field(min_length=1, max_length=10_000)

    @field_validator("received_at", mode="before")
    @classmethod
    def rfc3339_only(cls, value):
        if isinstance(value, datetime):
            return value
        pattern = r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})"
        if not isinstance(value, str) or not re.fullmatch(pattern, value):
            raise ValueError("received_at must be an RFC 3339 timestamp")
        return value

    @field_validator("subject", "body", mode="before")
    @classmethod
    def line_endings(cls, value):
        if isinstance(value, str):
            return value.replace("\r\n", "\n").replace("\r", "\n")
        return value

    @field_validator("body")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("body must not be blank")
        return value

    @field_validator("received_at")
    @classmethod
    def utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)


Probability = Annotated[float, Field(ge=0, le=1, strict=True)]


class Classification(StrictModel):
    provider: Literal["mock", "jev"]
    model_version: str | None = None
    category: Category
    urgency: Urgency
    category_probability: Probability
    urgency_probability: Probability
    category_confidence: Probability | None = None
    urgency_confidence: Probability | None = None


class ProcessingView(StrictModel):
    id: UUID
    status: Literal["processing"] = "processing"
    revision: int


class ResultView(StrictModel):
    id: UUID
    status: Literal["classified", "review_required", "reviewed"]
    received_at: datetime
    provider: Literal["mock", "jev", "unavailable"]
    model_version: str | None
    rule_version: str
    category: Category | None
    urgency: Urgency | None
    category_probability: float | None
    urgency_probability: float | None
    category_confidence: float | None
    urgency_confidence: float | None
    suggested_department: str | None
    department: str
    requires_review: bool
    review_reasons: list[str]
    final_category: Category | None
    final_urgency: Urgency | None
    reviewed_at: datetime | None
    revision: int

    @field_validator("received_at", "reviewed_at")
    @classmethod
    def utc_response(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC) if value else None


class ReviewInput(StrictModel):
    revision: int = Field(ge=1, strict=True)
    final_category: Category
    final_urgency: Urgency


InquiryView = ProcessingView | ResultView
