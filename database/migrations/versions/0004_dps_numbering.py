"""DPS numbering: per-client sequence and draft columns

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dps_sequences",
        sa.Column("client_id", sa.UUID(), nullable=False),
        sa.Column("serie", sa.String(length=5), nullable=False),
        sa.Column("ultimo_numero", sa.BigInteger(), nullable=False),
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
        sa.ForeignKeyConstraint(["client_id"], ["clients.id"]),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("client_id", "serie", name="uq_dps_sequences_client_serie"),
    )
    op.create_index("ix_dps_sequences_client_id", "dps_sequences", ["client_id"])
    op.create_index("ix_dps_sequences_tenant_id", "dps_sequences", ["tenant_id"])
    op.add_column("nfse_drafts", sa.Column("dps_serie", sa.String(length=5), nullable=True))
    op.add_column("nfse_drafts", sa.Column("dps_numero", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("nfse_drafts", "dps_numero")
    op.drop_column("nfse_drafts", "dps_serie")
    op.drop_index("ix_dps_sequences_tenant_id", table_name="dps_sequences")
    op.drop_index("ix_dps_sequences_client_id", table_name="dps_sequences")
    op.drop_table("dps_sequences")
