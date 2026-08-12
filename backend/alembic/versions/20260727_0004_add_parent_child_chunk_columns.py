"""add parent-child chunk columns

Revision ID: 20260727_0004
Revises: 20260724_0003
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260727_0004"
down_revision: str | None = "20260724_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("document_chunks") as batch:
        batch.add_column(sa.Column("parent_id", sa.String(128), server_default="", nullable=True))
        batch.add_column(sa.Column("is_parent", sa.Boolean(), server_default=sa.text("0"), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("document_chunks") as batch:
        batch.drop_column("is_parent")
        batch.drop_column("parent_id")
