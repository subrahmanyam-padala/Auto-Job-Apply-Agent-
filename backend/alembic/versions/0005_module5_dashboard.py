"""Add durable upload storage, interview dates, and worker health.

Revision ID: 0005_module5
Revises: 0004_module4
"""

import sqlalchemy as sa
from alembic import op

revision = "0005_module5"
down_revision = "0004_module4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tracked_applications", sa.Column("interview_at", sa.DateTime(timezone=True)))
    op.add_column("resume_versions", sa.Column("pdf_content", sa.LargeBinary()))
    op.add_column("resume_versions", sa.Column("file_hash", sa.String(64)))
    op.create_index("ix_resume_versions_file_hash", "resume_versions", ["file_hash"])
    op.create_table(
        "background_runs",
        sa.Column("name", sa.String(40), primary_key=True),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    op.drop_table("background_runs")
    op.drop_index("ix_resume_versions_file_hash", table_name="resume_versions")
    op.drop_column("resume_versions", "file_hash")
    op.drop_column("resume_versions", "pdf_content")
    op.drop_column("tracked_applications", "interview_at")
