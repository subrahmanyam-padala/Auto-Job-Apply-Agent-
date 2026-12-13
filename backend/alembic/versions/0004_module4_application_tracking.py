"""Store application lifecycle, delivery drafts, reminders and Gmail authorization.

Revision ID: 0004_module4
Revises: 0003_module3
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004_module4"
down_revision = "0003_module3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tracked_applications",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("vacancy_key", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("draft_id", sa.String(36)),
        sa.Column("approved_draft_id", sa.String(36)),
        sa.Column("submitted_at", sa.DateTime(timezone=True)),
        sa.Column("submission_source", sa.String(20)),
        sa.Column("submission_reference", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "vacancy_key", name="uq_application_user_vacancy"),
    )
    op.create_index("ix_tracked_applications_job_id", "tracked_applications", ["job_id"])
    op.create_table(
        "delivery_drafts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("application_id", sa.String(36),
                  sa.ForeignKey("tracked_applications.id", ondelete="CASCADE"), nullable=False),
        sa.Column("preparation_id", sa.String(36), nullable=False),
        sa.Column("resume_version", sa.Integer(), nullable=False),
        sa.Column("channel", sa.String(10), nullable=False),
        sa.Column("sender_subject", sa.String(255)),
        sa.Column("preview", JSONB(), nullable=False),
        sa.Column("resume_pdf", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["preparation_id", "resume_version"], ["preparation_versions.preparation_id", "preparation_versions.number"],
            name="fk_delivery_draft_preparation_version", ondelete="CASCADE",
        ),
    )
    op.create_index("ix_delivery_drafts_application_id", "delivery_drafts", ["application_id"])
    op.create_table(
        "submission_attempts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("application_id", sa.String(36),
                  sa.ForeignKey("tracked_applications.id", ondelete="CASCADE"), nullable=False),
        sa.Column("draft_id", sa.String(36), sa.ForeignKey("delivery_drafts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("error_code", sa.String(50)),
        sa.Column("retry_at", sa.DateTime(timezone=True)),
        sa.Column("message_id", sa.String(100), nullable=False),
        sa.Column("provider_message_id", sa.String(255)),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("application_id", "idempotency_key", name="uq_submission_idempotency"),
        sa.UniqueConstraint("application_id", "number", name="uq_submission_attempt_number"),
    )
    op.create_index("ix_submission_attempts_draft_id", "submission_attempts", ["draft_id"])
    op.create_table(
        "application_audit",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("application_id", sa.String(36),
                  sa.ForeignKey("tracked_applications.id", ondelete="CASCADE"), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("before", sa.String(32)),
        sa.Column("after", sa.String(32), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_application_audit_application_id", "application_audit", ["application_id"])
    op.create_table(
        "follow_up_reminders",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("application_id", sa.String(36), sa.ForeignKey("tracked_applications.id", ondelete="CASCADE"),
                  unique=True, nullable=False),
        sa.Column("remind_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
    )
    op.create_index("ix_follow_up_reminders_remind_at", "follow_up_reminders", ["remind_at"])
    op.create_table(
        "gmail_connections",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("refresh_ciphertext", sa.Text(), nullable=False),
        sa.Column("rate_limited_until", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "gmail_grants",
        sa.Column("state_hash", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("verifier_ciphertext", sa.Text()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmation_hash", sa.String(64), unique=True),
        sa.Column("subject", sa.String(255)),
        sa.Column("email", sa.String(255)),
        sa.Column("refresh_ciphertext", sa.Text()),
    )
    op.create_index("ix_gmail_grants_user_id", "gmail_grants", ["user_id"])
    op.create_index("ix_gmail_grants_expires_at", "gmail_grants", ["expires_at"])


def downgrade() -> None:
    for table in (
        "gmail_grants", "gmail_connections", "follow_up_reminders", "application_audit",
        "submission_attempts", "delivery_drafts", "tracked_applications",
    ):
        op.drop_table(table)
