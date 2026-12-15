from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, ForeignKeyConstraint, Integer, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base
from backend.app.models.candidate import new_uuid, utcnow
from backend.app.models.preparations import json_type


class TrackedApplication(Base):
    __tablename__ = "tracked_applications"
    __table_args__ = (UniqueConstraint("user_id", "vacancy_key", name="uq_application_user_vacancy"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    vacancy_key: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32))
    draft_id: Mapped[str | None] = mapped_column(String(36))
    approved_draft_id: Mapped[str | None] = mapped_column(String(36))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submission_source: Mapped[str | None] = mapped_column(String(20))
    submission_reference: Mapped[str | None] = mapped_column(Text)
    interview_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DeliveryDraft(Base):
    __tablename__ = "delivery_drafts"
    __table_args__ = (ForeignKeyConstraint(
        ["preparation_id", "resume_version"], ["preparation_versions.preparation_id", "preparation_versions.number"],
        name="fk_delivery_draft_preparation_version", ondelete="CASCADE",
    ),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    application_id: Mapped[str] = mapped_column(ForeignKey("tracked_applications.id", ondelete="CASCADE"), index=True)
    preparation_id: Mapped[str] = mapped_column(String(36))
    resume_version: Mapped[int] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String(10))
    sender_subject: Mapped[str | None] = mapped_column(String(255))
    preview: Mapped[dict] = mapped_column(json_type)
    resume_pdf: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SubmissionAttempt(Base):
    __tablename__ = "submission_attempts"
    __table_args__ = (
        UniqueConstraint("application_id", "idempotency_key", name="uq_submission_idempotency"),
        UniqueConstraint("application_id", "number", name="uq_submission_attempt_number"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    application_id: Mapped[str] = mapped_column(ForeignKey("tracked_applications.id", ondelete="CASCADE"))
    draft_id: Mapped[str] = mapped_column(ForeignKey("delivery_drafts.id", ondelete="CASCADE"), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(100))
    number: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(16))
    error_code: Mapped[str | None] = mapped_column(String(50))
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    message_id: Mapped[str] = mapped_column(String(100))
    provider_message_id: Mapped[str | None] = mapped_column(String(255))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ApplicationAudit(Base):
    __tablename__ = "application_audit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    application_id: Mapped[str] = mapped_column(ForeignKey("tracked_applications.id", ondelete="CASCADE"), index=True)
    action: Mapped[str] = mapped_column(String(32))
    before: Mapped[str | None] = mapped_column(String(32))
    after: Mapped[str] = mapped_column(String(32))
    detail: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FollowUpReminder(Base):
    __tablename__ = "follow_up_reminders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    application_id: Mapped[str] = mapped_column(
        ForeignKey("tracked_applications.id", ondelete="CASCADE"), unique=True,
    )
    remind_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    note: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12))


class GmailConnection(Base):
    __tablename__ = "gmail_connections"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    subject: Mapped[str] = mapped_column(String(255))
    email: Mapped[str] = mapped_column(String(255))
    refresh_ciphertext: Mapped[str] = mapped_column(Text)
    rate_limited_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GmailGrant(Base):
    __tablename__ = "gmail_grants"

    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    verifier_ciphertext: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    confirmation_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    subject: Mapped[str | None] = mapped_column(String(255))
    email: Mapped[str | None] = mapped_column(String(255))
    refresh_ciphertext: Mapped[str | None] = mapped_column(Text)
