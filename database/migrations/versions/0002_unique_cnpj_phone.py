"""unique cnpj per tenant and phone per tenant

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint("uq_clients_tenant_cnpj", "clients", ["tenant_id", "cnpj"])
    op.create_unique_constraint(
        "uq_contacts_tenant_phone", "client_contacts", ["tenant_id", "telefone_e164"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_contacts_tenant_phone", "client_contacts", type_="unique")
    op.drop_constraint("uq_clients_tenant_cnpj", "clients", type_="unique")
