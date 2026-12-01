"""Client e-CAC procuration and verified official sources

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def _standard() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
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
    ]  # fmt: skip


def upgrade() -> None:
    op.create_table(
        "client_procurations",
        sa.Column("client_id", sa.UUID(), nullable=False),
        sa.Column("servicos", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("validade", sa.Date(), nullable=True),
        sa.Column("situacao", sa.String(length=20), nullable=False),
        sa.Column("verificada_em", sa.Date(), nullable=True),
        sa.Column("forma_verificacao", sa.String(length=20), nullable=False),
        sa.Column("observacao", sa.Text(), nullable=True),
        *_standard(),
        sa.CheckConstraint(
            "situacao IN ('pendente', 'ativa', 'revogada', 'expirada')",
            name="ck_client_procurations_situacao",
        ),
        sa.CheckConstraint(
            "forma_verificacao IN ('manual', 'consulta_oficial')",
            name="ck_client_procurations_verificacao",
        ),
        sa.ForeignKeyConstraint(["client_id"], ["clients.id"]),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "client_id", name="uq_client_procurations_client"),
    )
    op.create_index("ix_client_procurations_client_id", "client_procurations", ["client_id"])
    op.create_index("ix_client_procurations_tenant_id", "client_procurations", ["tenant_id"])
    op.create_table(
        "official_source_checks",
        sa.Column("assunto", sa.String(length=80), nullable=False),
        sa.Column("url", sa.String(length=500), nullable=False),
        sa.Column("versao", sa.String(length=80), nullable=True),
        sa.Column("data_publicacao", sa.Date(), nullable=True),
        sa.Column("verificado_em", sa.Date(), nullable=True),
        sa.Column("verificado_por", sa.UUID(), nullable=True),
        sa.Column("observacao", sa.Text(), nullable=True),
        *_standard(),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_official_source_checks_assunto", "official_source_checks", ["assunto"])
    op.create_index("ix_official_source_checks_tenant_id", "official_source_checks", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_official_source_checks_tenant_id", table_name="official_source_checks")
    op.drop_index("ix_official_source_checks_assunto", table_name="official_source_checks")
    op.drop_table("official_source_checks")
    op.drop_index("ix_client_procurations_tenant_id", table_name="client_procurations")
    op.drop_index("ix_client_procurations_client_id", table_name="client_procurations")
    op.drop_table("client_procurations")
