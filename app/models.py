import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Inquiry(Base):
    __tablename__ = "inquiries"
    __table_args__ = (
        UniqueConstraint("source", "source_message_id", name="uq_inquiry_source_message"),
        CheckConstraint(
            "status IN ('processing','classified','review_required','reviewed')",
            name="ck_inquiry_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source: Mapped[str] = mapped_column(String(20))
    source_message_id: Mapped[str] = mapped_column(String(128))
    payload_hash: Mapped[str] = mapped_column(String(64))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="processing")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    revision: Mapped[int] = mapped_column(default=1)
    result: Mapped["ClassificationResult | None"] = relationship(
        back_populates="inquiry", uselist=False, cascade="all, delete-orphan"
    )


class ClassificationResult(Base):
    __tablename__ = "classification_results"
    __table_args__ = (
        CheckConstraint(
            "category_probability IS NULL OR category_probability BETWEEN 0 AND 1",
            name="ck_category_probability",
        ),
        CheckConstraint(
            "urgency_probability IS NULL OR urgency_probability BETWEEN 0 AND 1",
            name="ck_urgency_probability",
        ),
    )

    inquiry_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("inquiries.id", ondelete="CASCADE"), primary_key=True
    )
    inquiry: Mapped[Inquiry] = relationship(back_populates="result")
    provider: Mapped[str] = mapped_column(String(20))
    model_version: Mapped[str | None] = mapped_column(String(100))
    rule_version: Mapped[str] = mapped_column(String(30))
    category: Mapped[str | None] = mapped_column(String(20))
    urgency: Mapped[str | None] = mapped_column(String(10))
    category_probability: Mapped[float | None] = mapped_column(Float)
    urgency_probability: Mapped[float | None] = mapped_column(Float)
    category_confidence: Mapped[float | None] = mapped_column(Float)
    urgency_confidence: Mapped[float | None] = mapped_column(Float)
    suggested_department: Mapped[str | None] = mapped_column(String(80))
    department: Mapped[str] = mapped_column(String(80))
    requires_review: Mapped[bool] = mapped_column(Boolean)
    review_reasons: Mapped[list[str]] = mapped_column(JSON)
    final_category: Mapped[str | None] = mapped_column(String(20))
    final_urgency: Mapped[str | None] = mapped_column(String(10))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
