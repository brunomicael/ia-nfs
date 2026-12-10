"""AI canary: stable and candidate prompt/model per office, with rollback state; arm per call

Revision ID: 0010
Revises: 0009
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_calls", sa.Column("rollout_arm", sa.String(length=10), nullable=True))
    op.create_table(
        "ai_rollouts",
        sa.Column("stable_prompt_version", sa.String(length=40), nullable=True),
        sa.Column("stable_model", sa.String(length=100), nullable=True),
        sa.Column("candidate_prompt_version", sa.String(length=40), nullable=True),
        sa.Column("candidate_model", sa.String(length=100), nullable=True),
        sa.Column("weight_bp", sa.Integer(), nullable=False),
        sa.Column("max_error_rate", sa.Numeric(5, 4), nullable=False),
        sa.Column("min_sample", sa.Integer(), nullable=False),
        sa.Column("estado", sa.String(length=20), nullable=False),
        sa.Column("iniciado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revertido_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("motivo_reversao", sa.Text(), nullable=True),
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
        sa.CheckConstraint("estado IN ('ativo', 'revertido')", name="ck_ai_rollouts_estado"),
        sa.CheckConstraint("weight_bp BETWEEN 0 AND 10000", name="ck_ai_rollouts_weight"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
    )  # fmt: skip
    op.create_index("ix_ai_rollouts_tenant_id", "ai_rollouts", ["tenant_id"])
    op.create_index("uq_ai_rollouts_tenant", "ai_rollouts", ["tenant_id"], unique=True)


def downgrade() -> None:
    op.drop_column("llm_calls", "rollout_arm")
    op.drop_index("uq_ai_rollouts_tenant", table_name="ai_rollouts")
    op.drop_index("ix_ai_rollouts_tenant_id", table_name="ai_rollouts")
    op.drop_table("ai_rollouts")
