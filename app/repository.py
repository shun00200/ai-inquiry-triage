import hashlib
from datetime import timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from app.models import ClassificationResult, Inquiry, now
from app.rules import DEPARTMENTS, decision_values
from app.schemas import InquiryInput, InquiryView, ProcessingView, ResultView, ReviewInput


class DomainError(Exception):
    def __init__(self, code: str, status: int):
        self.code, self.status = code, status
        super().__init__(code)


def input_hash(payload: InquiryInput) -> str:
    return hashlib.sha256(payload.model_dump_json().encode()).hexdigest()


class Repository:
    def __init__(self, sessions: sessionmaker[Session]):
        self.sessions = sessions

    @staticmethod
    def view(row: Inquiry) -> InquiryView:
        if row.status == "processing":
            return ProcessingView(id=row.id, revision=row.revision)
        result = row.result
        fields = {
            field: getattr(result, field)
            for field in ResultView.model_fields
            if field not in {"id", "status", "received_at", "revision"}
        }
        return ResultView(
            id=row.id,
            status=row.status,
            received_at=row.received_at,
            revision=row.revision,
            **fields,
        )

    @staticmethod
    def expire_interrupted(row: Inquiry):
        # The caller holds the row lock. A late worker must obtain the same lock.
        if row.status == "processing" and row.updated_at < now() - timedelta(seconds=60):
            row.result = ClassificationResult(
                **decision_values(None, 0.80, "processing_interrupted")
            )
            row.status = "review_required"
            row.revision += 1
            row.updated_at = now()

    def reserve(self, payload: InquiryInput) -> tuple[bool, InquiryView]:
        digest = input_hash(payload)
        with self.sessions.begin() as session:
            new_id = session.scalar(
                insert(Inquiry)
                .values(**payload.model_dump(), payload_hash=digest)
                .on_conflict_do_nothing(constraint="uq_inquiry_source_message")
                .returning(Inquiry.id)
            )
            row = session.scalar(
                select(Inquiry)
                .where(
                    Inquiry.source == payload.source,
                    Inquiry.source_message_id == payload.source_message_id,
                )
                .with_for_update()
            )
            if row.payload_hash != digest:
                raise DomainError("duplicate_payload_conflict", 409)
            if new_id is None:
                self.expire_interrupted(row)
            return new_id is not None, self.view(row)

    def get(self, inquiry_id: UUID) -> InquiryView:
        with self.sessions.begin() as session:
            row = session.scalar(select(Inquiry).where(Inquiry.id == inquiry_id).with_for_update())
            if row is None:
                raise DomainError("inquiry_not_found", 404)
            self.expire_interrupted(row)
            return self.view(row)

    def finish(self, inquiry_id: UUID, values: dict) -> InquiryView:
        with self.sessions.begin() as session:
            row = session.scalar(select(Inquiry).where(Inquiry.id == inquiry_id).with_for_update())
            if row is None:
                raise DomainError("inquiry_not_found", 404)
            self.expire_interrupted(row)
            if row.status == "processing":
                row.result = ClassificationResult(**values)
                row.status = "review_required" if values["requires_review"] else "classified"
                row.updated_at = now()
            return self.view(row)

    def review(self, inquiry_id: UUID, payload: ReviewInput) -> ResultView:
        with self.sessions.begin() as session:
            row = session.scalar(select(Inquiry).where(Inquiry.id == inquiry_id).with_for_update())
            if row is None:
                raise DomainError("inquiry_not_found", 404)
            if row.revision != payload.revision:
                raise DomainError("revision_conflict", 409)
            if row.status != "review_required":
                raise DomainError("invalid_status", 409)
            row.result.final_category = payload.final_category
            row.result.final_urgency = payload.final_urgency
            row.result.department = DEPARTMENTS[payload.final_category]
            row.result.requires_review = False
            row.result.reviewed_at = now()
            row.status = "reviewed"
            row.revision += 1
            row.updated_at = now()
            return self.view(row)
