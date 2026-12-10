"""Prompt version and reported model on every LLM call (cost per task)

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_calls", sa.Column("prompt_version", sa.String(length=40), nullable=True))
    op.add_column("llm_calls", sa.Column("model_id", sa.String(length=100), nullable=True))


def downgrade() -> None:
    op.drop_column("llm_calls", "model_id")
    op.drop_column("llm_calls", "prompt_version")
