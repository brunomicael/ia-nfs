"""Resolution of the system's single office (tenant), usable with or without a logged user."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import Tenant


class OfficeNotConfiguredError(Exception):
    def __init__(self) -> None:
        super().__init__(
            "Nenhum escritório configurado: execute `python -m scripts.bootstrap_office`"
        )


class MultipleOfficesError(Exception):
    def __init__(self, count: int) -> None:
        super().__init__(
            f"Configuração inválida: existem {count} escritórios, mas o MVP opera com um só"
        )


def get_office(session: Session) -> Tenant:
    """Return the only office. Webhook, worker and AI code (no user) must use this."""
    offices = list(session.scalars(select(Tenant).order_by(Tenant.created_at).limit(2)))
    if not offices:
        raise OfficeNotConfiguredError
    if len(offices) > 1:
        total = len(list(session.scalars(select(Tenant.id))))
        raise MultipleOfficesError(total)
    return offices[0]
