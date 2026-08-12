"""add document lifecycle fields and persistent jobs

Revision ID: 20260731_0009
Revises: 20260729_0008
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "20260731_0009"
down_revision: str | None = "20260729_0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


document_status = sa.Enum(
    "PENDING",
    "PROCESSING",
    "PARSING",
    "CHUNKING",
    "INDEXING",
    "PARSED",
    "READY",
    "RETRYING",
    "FAILED",
    "MISSING",
    "DUPLICATE",
    "DELETING",
    "DELETED",
    name="documentstatus",
)

job_status = sa.Enum(
    "PENDING",
    "RUNNING",
    "RETRYING",
    "SUCCEEDED",
    "FAILED",
    "CANCELLED",
    name="documentjobstatus",
)


def upgrade() -> None:
    with op.batch_alter_table("documents") as batch_op:
        batch_op.add_column(sa.Column("storage_key", sa.String(500), server_default="", nullable=False))
        batch_op.add_column(sa.Column("content_hash", sa.String(64), server_default="", nullable=False))
        batch_op.add_column(sa.Column("index_version", sa.Integer(), server_default="0", nullable=False))
        batch_op.alter_column(
            "parse_status",
            existing_type=sa.Enum("PENDING", "PROCESSING", "PARSED", "FAILED", name="documentstatus"),
            type_=document_status,
            existing_nullable=False,
        )
        batch_op.create_index("ix_documents_storage_key", ["storage_key"])
        batch_op.create_index("ix_documents_content_hash", ["content_hash"])

    with op.batch_alter_table("document_chunks") as batch_op:
        batch_op.add_column(sa.Column("index_version", sa.Integer(), server_default="0", nullable=False))
        batch_op.create_index("ix_document_chunks_document_version", ["document_id", "index_version"])

    op.create_table(
        "document_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "document_id",
            sa.String(36),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", job_status, server_default="PENDING", nullable=False),
        sa.Column("stage", sa.String(32), server_default="QUEUED", nullable=False),
        sa.Column("target_version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="3", nullable=False),
        sa.Column("available_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(), nullable=True),
        sa.Column("worker_id", sa.String(128), server_default="", nullable=False),
        sa.Column("error_code", sa.String(64), server_default="", nullable=False),
        sa.Column("error_message", sa.Text(), server_default="", nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("document_id", "target_version", name="uq_document_job_version"),
    )
    op.create_index("ix_document_jobs_document_id", "document_jobs", ["document_id"])
    op.create_index("ix_document_jobs_status", "document_jobs", ["status"])
    op.create_index("ix_document_jobs_available_at", "document_jobs", ["available_at"])
    op.create_index("ix_document_jobs_lease_expires_at", "document_jobs", ["lease_expires_at"])


def downgrade() -> None:
    op.drop_index("ix_document_jobs_lease_expires_at", table_name="document_jobs")
    op.drop_index("ix_document_jobs_available_at", table_name="document_jobs")
    op.drop_index("ix_document_jobs_status", table_name="document_jobs")
    op.drop_index("ix_document_jobs_document_id", table_name="document_jobs")
    op.drop_table("document_jobs")

    with op.batch_alter_table("document_chunks") as batch_op:
        batch_op.drop_index("ix_document_chunks_document_version")
        batch_op.drop_column("index_version")

    with op.batch_alter_table("documents") as batch_op:
        batch_op.drop_index("ix_documents_content_hash")
        batch_op.drop_index("ix_documents_storage_key")
        batch_op.alter_column(
            "parse_status",
            existing_type=document_status,
            type_=sa.Enum("PENDING", "PROCESSING", "PARSED", "FAILED", name="documentstatus"),
            existing_nullable=False,
        )
        batch_op.drop_column("index_version")
        batch_op.drop_column("content_hash")
        batch_op.drop_column("storage_key")
