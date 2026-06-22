"""Initial migration - create jobs, transactions, job_summaries tables

Revision ID: 001_initial
Revises: 
Create Date: 2024-01-01 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create the job_status enum exactly once. create_type=False stops the
    # column below from emitting a second CREATE TYPE (which would fail with
    # "type already exists") during create_table.
    job_status = postgresql.ENUM(
        "pending", "processing", "completed", "failed",
        name="job_status",
        create_type=False,
    )
    job_status.create(op.get_bind(), checkfirst=True)

    # Create jobs table
    op.create_table(
        "jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column(
            "status",
            job_status,
            nullable=False,
            server_default="pending",
        ),
        sa.Column("row_count_raw", sa.Integer, nullable=True),
        sa.Column("row_count_clean", sa.Integer, nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text, nullable=True),
    )

    # Create transactions table
    op.create_table(
        "transactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("jobs.id"),
            nullable=False,
        ),
        sa.Column("txn_id", sa.String(50), nullable=True),
        sa.Column("date", sa.String(20), nullable=True),
        sa.Column("merchant", sa.String(255), nullable=True),
        sa.Column("amount", sa.Float, nullable=True),
        sa.Column("currency", sa.String(10), nullable=True),
        sa.Column("status", sa.String(20), nullable=True),
        sa.Column("category", sa.String(100), nullable=True),
        sa.Column("account_id", sa.String(50), nullable=True),
        sa.Column("is_anomaly", sa.Boolean, default=False),
        sa.Column("anomaly_reason", sa.Text, nullable=True),
        sa.Column("llm_category", sa.String(100), nullable=True),
        sa.Column("llm_raw_response", sa.Text, nullable=True),
        sa.Column("llm_failed", sa.Boolean, default=False),
    )

    # Create job_summaries table
    op.create_table(
        "job_summaries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("jobs.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("total_spend_inr", sa.Float, nullable=True),
        sa.Column("total_spend_usd", sa.Float, nullable=True),
        sa.Column("top_merchants", postgresql.JSON, nullable=True),
        sa.Column("anomaly_count", sa.Integer, default=0),
        sa.Column("narrative", sa.Text, nullable=True),
        sa.Column("risk_level", sa.String(20), nullable=True),
    )

    # Create indexes
    op.create_index("ix_jobs_status", "jobs", ["status"])
    op.create_index("ix_transactions_job_id", "transactions", ["job_id"])
    op.create_index("ix_transactions_account_id", "transactions", ["account_id"])
    op.create_index("ix_transactions_is_anomaly", "transactions", ["is_anomaly"])


def downgrade() -> None:
    op.drop_index("ix_transactions_is_anomaly")
    op.drop_index("ix_transactions_account_id")
    op.drop_index("ix_transactions_job_id")
    op.drop_index("ix_jobs_status")
    op.drop_table("job_summaries")
    op.drop_table("transactions")
    op.drop_table("jobs")
    op.execute("DROP TYPE IF EXISTS job_status")
