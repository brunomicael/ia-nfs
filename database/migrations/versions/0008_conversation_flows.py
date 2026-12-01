"""Guided intake flows and the office switch for automatic replies

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tenant_settings",
        sa.Column("auto_replies_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "conversation_flows",
        sa.Column("conversation_id", sa.UUID(), nullable=False),
        sa.Column("client_id", sa.UUID(), nullable=False),
        sa.Column("intencao", sa.String(length=40), nullable=True),
        sa.Column("etapa", sa.String(length=40), nullable=False),
        sa.Column("coletado", postgresql.JSONB(), nullable=False),
        sa.Column("tentativas", sa.Integer(), nullable=False),
        sa.Column("lembrete_enviado", sa.Boolean(), nullable=False),
        sa.Column("expira_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("situacao", sa.String(length=20), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "situacao IN ('ativo', 'concluido', 'expirado', 'cancelado')",
            name="ck_conversation_flows_situacao",
        ),
        sa.ForeignKeyConstraint(["client_id"], ["clients.id"]),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"]),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
    )  # fmt: skip
    op.create_index("ix_conversation_flows_client_id", "conversation_flows", ["client_id"])
    op.create_index(
        "ix_conversation_flows_conversation_id", "conversation_flows", ["conversation_id"]
    )
    op.create_index("ix_conversation_flows_tenant_id", "conversation_flows", ["tenant_id"])
    op.create_index(
        "uq_conversation_flows_ativo", "conversation_flows", ["conversation_id"], unique=True,
        postgresql_where=sa.text("situacao = 'ativo'"),
    )  # fmt: skip


def downgrade() -> None:
    op.drop_index("uq_conversation_flows_ativo", table_name="conversation_flows")
    op.drop_index("ix_conversation_flows_tenant_id", table_name="conversation_flows")
    op.drop_index("ix_conversation_flows_conversation_id", table_name="conversation_flows")
    op.drop_index("ix_conversation_flows_client_id", table_name="conversation_flows")
    op.drop_table("conversation_flows")
    op.drop_column("tenant_settings", "auto_replies_enabled")
