from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from backend.app.db.base import Base
from backend.app.models.candidate import new_uuid, utcnow

json_type = JSON().with_variant(JSONB, "postgresql")


class ApplicationPreparation(Base):
    __tablename__ = "application_preparations"
    __table_args__ = (UniqueConstraint("user_id", "job_id", name="uq_preparations_user_job"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20))
    options: Mapped[dict] = mapped_column(json_type)
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    analysis: Mapped[dict | None] = mapped_column(json_type)
    eligibility: Mapped[dict | None] = mapped_column(json_type)
    error: Mapped[str | None] = mapped_column(Text)
    approved_version: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    versions: Mapped[list["PreparationVersion"]] = relationship(
        cascade="all, delete-orphan", order_by="PreparationVersion.number"
    )
    events: Mapped[list["PreparationEvent"]] = relationship(
        cascade="all, delete-orphan", order_by="PreparationEvent.id"
    )


class PreparationVersion(Base):
    __tablename__ = "preparation_versions"

    preparation_id: Mapped[str] = mapped_column(
        ForeignKey("application_preparations.id", ondelete="CASCADE"), primary_key=True
    )
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    origin: Mapped[str] = mapped_column(String(10))
    reused_standard_resume: Mapped[bool] = mapped_column(Boolean)
    input_key: Mapped[str] = mapped_column(String(64))
    plan: Mapped[dict] = mapped_column(json_type)
    materials: Mapped[dict] = mapped_column(json_type)
    standard_resume: Mapped[dict] = mapped_column(json_type)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PreparationEvent(Base):
    __tablename__ = "preparation_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    preparation_id: Mapped[str] = mapped_column(
        ForeignKey("application_preparations.id", ondelete="CASCADE"), index=True
    )
    attempt: Mapped[int] = mapped_column(Integer)
    step: Mapped[str] = mapped_column(String(32))
    outcome: Mapped[str] = mapped_column(String(20))
    detail: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
