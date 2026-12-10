"""Module 2 vacancy catalog, source observations and candidate matching vectors.

Revision ID: 0002_module2
Revises: 0001_module1
"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002_module2"
down_revision = "0001_module1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE")),
        sa.Column("scope", sa.String(36), nullable=False),
        sa.Column("identity", sa.String(64), nullable=False),
        sa.Column("company", sa.String(255), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("location", sa.String(255)),
        sa.Column("workplace", sa.String(12)),
        sa.Column("employment_type", sa.String(255)),
        sa.Column("posted_on", sa.Date()),
        sa.Column("expires_on", sa.Date()),
        sa.Column("application_url", sa.Text()),
        sa.Column("application_method", sa.String(12), nullable=False),
        sa.Column("source_url", sa.Text()),
        sa.Column("requirements", JSONB(), nullable=False),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("embedding_key", sa.String(64)),
        sa.Column("embedding", Vector(768)),
        sa.UniqueConstraint("scope", "identity", name="uq_jobs_scope_identity"),
    )
    op.create_index("ix_jobs_owner_id", "jobs", ["owner_id"])
    op.create_table(
        "job_origins",
        sa.Column("board", sa.String(120), primary_key=True),
        sa.Column("external_id", sa.String(100), primary_key=True),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_available", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_job_origins_job_id", "job_origins", ["job_id"])
    op.create_table(
        "candidate_match_embeddings",
        sa.Column(
            "profile_id", sa.String(36),
            sa.ForeignKey("candidate_profiles.id", ondelete="CASCADE"), primary_key=True,
        ),
        sa.Column("embedding_key", sa.String(64), nullable=False),
        sa.Column("embedding", Vector(768), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("candidate_match_embeddings")
    op.drop_table("job_origins")
    op.drop_table("jobs")
