"""NFS-e emission attempts

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "nfse_emissions",
        sa.Column("request_id", sa.UUID(), nullable=False),
        sa.Column("draft_versao", sa.Integer(), nullable=False),
        sa.Column("dps_id", sa.String(length=45), nullable=False),
        sa.Column("situacao", sa.String(length=20), nullable=False),
        sa.Column("tentativas", sa.Integer(), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("chave_acesso", sa.String(length=60), nullable=True),
        sa.Column("erros", postgresql.JSONB(), nullable=False),
        sa.Column("mensagem", sa.Text(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "situacao IN ('sending', 'authorized', 'rejected', 'unavailable', 'blocked')",
            name="ck_nfse_emissions_situacao",
        ),
        sa.ForeignKeyConstraint(["request_id"], ["service_requests.id"]),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_nfse_emissions_request_id", "nfse_emissions", ["request_id"])
    op.create_index("ix_nfse_emissions_tenant_id", "nfse_emissions", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_nfse_emissions_tenant_id", table_name="nfse_emissions")
    op.drop_index("ix_nfse_emissions_request_id", table_name="nfse_emissions")
    op.drop_table("nfse_emissions")
