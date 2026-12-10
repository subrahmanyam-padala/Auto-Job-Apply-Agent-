from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from backend.app.db.base import Base
from backend.app.db.types import EmbeddingVector
from backend.app.models.candidate import new_uuid, utcnow

PUBLIC_SCOPE = "public"


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (UniqueConstraint("scope", "identity", name="uq_jobs_scope_identity"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    scope: Mapped[str] = mapped_column(String(36))
    identity: Mapped[str] = mapped_column(String(64))
    company: Mapped[str] = mapped_column(String(255))
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(255))
    workplace: Mapped[str | None] = mapped_column(String(12))
    employment_type: Mapped[str | None] = mapped_column(String(255))
    posted_on: Mapped[date | None] = mapped_column(Date)
    expires_on: Mapped[date | None] = mapped_column(Date)
    application_url: Mapped[str | None] = mapped_column(Text)
    application_method: Mapped[str] = mapped_column(String(12))
    source_url: Mapped[str | None] = mapped_column(Text)
    requirements: Mapped[dict] = mapped_column(JSON().with_variant(JSONB, "postgresql"))
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    embedding_key: Mapped[str | None] = mapped_column(String(64))
    embedding: Mapped[list[float] | None] = mapped_column(EmbeddingVector(768))

    origins: Mapped[list["JobOrigin"]] = relationship(
        cascade="all, delete-orphan", back_populates="job", order_by="JobOrigin.board"
    )


class JobOrigin(Base):
    __tablename__ = "job_origins"

    board: Mapped[str] = mapped_column(String(120), primary_key=True)
    external_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), index=True
    )
    source_url: Mapped[str] = mapped_column(Text)
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    is_available: Mapped[bool] = mapped_column(Boolean)

    job: Mapped[Job] = relationship(back_populates="origins")


class CandidateMatchEmbedding(Base):
    __tablename__ = "candidate_match_embeddings"

    profile_id: Mapped[str] = mapped_column(
        ForeignKey("candidate_profiles.id", ondelete="CASCADE"), primary_key=True
    )
    embedding_key: Mapped[str] = mapped_column(String(64))
    embedding: Mapped[list[float]] = mapped_column(EmbeddingVector(768))
