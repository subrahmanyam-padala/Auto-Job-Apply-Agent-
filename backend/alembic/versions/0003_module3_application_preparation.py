"""Persist application preparation, immutable drafts and workflow history.

Revision ID: 0003_module3
Revises: 0002_module2
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003_module3"
down_revision = "0002_module2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "application_preparations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("options", JSONB(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("analysis", JSONB()),
        sa.Column("eligibility", JSONB()),
        sa.Column("error", sa.Text()),
        sa.Column("approved_version", sa.Integer()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "job_id", name="uq_preparations_user_job"),
    )
    op.create_index("ix_application_preparations_job_id", "application_preparations", ["job_id"])
    op.create_table(
        "preparation_versions",
        sa.Column("preparation_id", sa.String(36),
                  sa.ForeignKey("application_preparations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("number", sa.Integer(), primary_key=True),
        sa.Column("origin", sa.String(10), nullable=False),
        sa.Column("reused_standard_resume", sa.Boolean(), nullable=False),
        sa.Column("input_key", sa.String(64), nullable=False),
        sa.Column("plan", JSONB(), nullable=False),
        sa.Column("materials", JSONB(), nullable=False),
        sa.Column("standard_resume", JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "preparation_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("preparation_id", sa.String(36), sa.ForeignKey(
            "application_preparations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("step", sa.String(32), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_preparation_events_preparation_id", "preparation_events", ["preparation_id"])


def downgrade() -> None:
    op.drop_table("preparation_events")
    op.drop_table("preparation_versions")
    op.drop_table("application_preparations")
