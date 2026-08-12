"""add knowledge base scenarios

Revision ID: 20260724_0002
Revises: 20260724_0001
Create Date: 2026-07-24
"""
from alembic import op
import sqlalchemy as sa

revision = "20260724_0002"
down_revision = "20260724_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "knowledge_bases",
        sa.Column(
            "scenarios",
            sa.JSON(),
            nullable=False,
            server_default='["knowledge_base", "general_qa", "customer_service"]',
        ),
    )


def downgrade() -> None:
    op.drop_column("knowledge_bases", "scenarios")
