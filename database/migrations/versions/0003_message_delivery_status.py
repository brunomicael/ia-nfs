"""delivery status on messages

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("delivery_status", sa.String(length=20), nullable=True))
    op.add_column(
        "messages", sa.Column("delivery_status_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_check_constraint(
        "ck_messages_delivery_status",
        "messages",
        "delivery_status IS NULL OR delivery_status IN ('sent', 'delivered', 'read', 'failed')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_messages_delivery_status", "messages", type_="check")
    op.drop_column("messages", "delivery_status_at")
    op.drop_column("messages", "delivery_status")
