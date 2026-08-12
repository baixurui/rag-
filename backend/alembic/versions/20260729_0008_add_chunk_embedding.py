"""add chunk embedding column

Revision ID: 20260729_0008
Revises: 20260728_0007
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "20260729_0008"
down_revision: str | None = "20260728_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("document_chunks")}
    if "embedding" not in columns:
        op.add_column(
            "document_chunks",
            sa.Column("embedding", sa.JSON(), server_default="[]", nullable=False),
        )


def downgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("document_chunks")}
    if "embedding" in columns:
        op.drop_column("document_chunks", "embedding")
