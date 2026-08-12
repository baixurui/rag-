"""record chunking strategy and metrics on document jobs

Revision ID: 20260731_0010
Revises: 20260731_0009
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260731_0010"
down_revision: str | None = "20260731_0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("document_jobs") as batch_op:
        batch_op.add_column(
            sa.Column("chunk_strategy", sa.String(64), server_default="", nullable=False)
        )
        batch_op.add_column(
            sa.Column(
                "chunk_strategy_version",
                sa.String(64),
                server_default="",
                nullable=False,
            )
        )
        batch_op.add_column(
            sa.Column("chunk_metrics", sa.JSON(), server_default="{}", nullable=False)
        )


def downgrade() -> None:
    with op.batch_alter_table("document_jobs") as batch_op:
        batch_op.drop_column("chunk_metrics")
        batch_op.drop_column("chunk_strategy_version")
        batch_op.drop_column("chunk_strategy")
