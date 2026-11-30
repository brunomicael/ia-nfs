"""CBS/IBS preview inputs: profile codes and Simples Nacional effective rates

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("invoice_profiles", sa.Column("c_ativ_sn", sa.String(length=2), nullable=True))
    op.add_column("invoice_profiles", sa.Column("c_class_trib", sa.String(length=6), nullable=True))
    op.create_table(
        "sn_aliquotas_efetivas",
        sa.Column("client_id", sa.UUID(), nullable=False),
        sa.Column("competencia", sa.Date(), nullable=False),
        sa.Column("fator_r", sa.Boolean(), nullable=True),
        sa.Column("impedimento_sublimite", sa.Boolean(), nullable=False),
        sa.Column("anexos", postgresql.JSONB(), nullable=False),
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
            "EXTRACT(DAY FROM competencia) = 1", name="ck_sn_aliquotas_competencia_mes"
        ),
        sa.ForeignKeyConstraint(["client_id"], ["clients.id"]),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "client_id", "competencia", name="uq_sn_aliquotas_client_competencia"
        ),
    )  # fmt: skip
    op.create_index("ix_sn_aliquotas_efetivas_client_id", "sn_aliquotas_efetivas", ["client_id"])
    op.create_index("ix_sn_aliquotas_efetivas_tenant_id", "sn_aliquotas_efetivas", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_sn_aliquotas_efetivas_tenant_id", table_name="sn_aliquotas_efetivas")
    op.drop_index("ix_sn_aliquotas_efetivas_client_id", table_name="sn_aliquotas_efetivas")
    op.drop_table("sn_aliquotas_efetivas")
    op.drop_column("invoice_profiles", "c_class_trib")
    op.drop_column("invoice_profiles", "c_ativ_sn")
