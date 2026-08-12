"""allow mock citations without document rows

Revision ID: 20260724_0003
Revises: 20260724_0002
Create Date: 2026-07-24
"""
from alembic import op
import sqlalchemy as sa

revision = "20260724_0003"
down_revision = "20260724_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("PRAGMA foreign_keys=OFF")
        op.create_table(
            "citations_new",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("message_id", sa.String(length=36), sa.ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=False),
            sa.Column("document_id", sa.String(length=36), sa.ForeignKey("documents.id", ondelete="SET NULL"), nullable=True),
            sa.Column("chunk_id", sa.String(length=36), sa.ForeignKey("document_chunks.id", ondelete="SET NULL"), nullable=True),
            sa.Column("document_name", sa.String(length=255), nullable=False),
            sa.Column("snippet", sa.Text(), nullable=False),
            sa.Column("score", sa.Float(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.execute(
            "INSERT INTO citations_new (id, message_id, document_id, chunk_id, document_name, snippet, score, created_at) "
            "SELECT id, message_id, document_id, chunk_id, document_name, snippet, score, created_at FROM citations"
        )
        op.drop_index("ix_citations_chunk_id", table_name="citations")
        op.drop_index("ix_citations_document_id", table_name="citations")
        op.drop_index("ix_citations_message_id", table_name="citations")
        op.drop_table("citations")
        op.rename_table("citations_new", "citations")
        op.create_index("ix_citations_message_id", "citations", ["message_id"])
        op.create_index("ix_citations_document_id", "citations", ["document_id"])
        op.create_index("ix_citations_chunk_id", "citations", ["chunk_id"])
        op.execute("PRAGMA foreign_keys=ON")
        return

    op.alter_column("citations", "document_id", existing_type=sa.String(length=36), nullable=True)
    op.alter_column("citations", "chunk_id", existing_type=sa.String(length=36), nullable=True)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("PRAGMA foreign_keys=OFF")
        op.create_table(
            "citations_old",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("message_id", sa.String(length=36), sa.ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=False),
            sa.Column("document_id", sa.String(length=36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
            sa.Column("chunk_id", sa.String(length=36), sa.ForeignKey("document_chunks.id", ondelete="CASCADE"), nullable=False),
            sa.Column("document_name", sa.String(length=255), nullable=False),
            sa.Column("snippet", sa.Text(), nullable=False),
            sa.Column("score", sa.Float(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.execute(
            "INSERT INTO citations_old (id, message_id, document_id, chunk_id, document_name, snippet, score, created_at) "
            "SELECT id, message_id, document_id, chunk_id, document_name, snippet, score, created_at FROM citations "
            "WHERE document_id IS NOT NULL AND chunk_id IS NOT NULL"
        )
        op.drop_index("ix_citations_chunk_id", table_name="citations")
        op.drop_index("ix_citations_document_id", table_name="citations")
        op.drop_index("ix_citations_message_id", table_name="citations")
        op.drop_table("citations")
        op.rename_table("citations_old", "citations")
        op.create_index("ix_citations_message_id", "citations", ["message_id"])
        op.create_index("ix_citations_document_id", "citations", ["document_id"])
        op.create_index("ix_citations_chunk_id", "citations", ["chunk_id"])
        op.execute("PRAGMA foreign_keys=ON")
        return

    op.alter_column("citations", "document_id", existing_type=sa.String(length=36), nullable=False)
    op.alter_column("citations", "chunk_id", existing_type=sa.String(length=36), nullable=False)
