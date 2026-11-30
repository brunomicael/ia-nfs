"""Manager-typed Simples Nacional effective rates: one record per client and month, audited.

Only the manager reaches these functions (routers enforce the role). The AI never reads or writes
them (a static test guards the imports), and nothing here estimates a missing rate.
"""

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.audit import record
from database.models import SnAliquotaEfetiva, User
from modules.clients.service import NotFoundError, get_client
from modules.sn_rates.schemas import SnRatesIn

__all__ = ["NotFoundError", "delete_rates", "find_rates", "list_rates", "upsert_rates"]


def _audit(session: Session, user: User, acao: str, row: SnAliquotaEfetiva) -> None:
    record(session, tenant_id=user.tenant_id, actor=str(user.id), acao=acao,
           entidade="sn_aliquotas_efetivas", entidade_id=row.id,
           detalhes={"client_id": str(row.client_id),
                     "competencia": row.competencia.strftime("%Y-%m"),
                     "anexos": sorted(row.anexos)})  # fmt: skip


def find_rates(
    session: Session, tenant_id: uuid.UUID, client_id: uuid.UUID, competencia: date
) -> SnAliquotaEfetiva | None:
    """Rates of the month of ``competencia`` (used by the preview, which has no user)."""
    return session.scalar(
        select(SnAliquotaEfetiva).where(
            SnAliquotaEfetiva.tenant_id == tenant_id,
            SnAliquotaEfetiva.client_id == client_id,
            SnAliquotaEfetiva.competencia == competencia.replace(day=1),
        )
    )


def list_rates(session: Session, user: User, client_id: uuid.UUID) -> list[SnAliquotaEfetiva]:
    get_client(session, user, client_id)
    return list(
        session.scalars(
            select(SnAliquotaEfetiva)
            .where(
                SnAliquotaEfetiva.tenant_id == user.tenant_id,
                SnAliquotaEfetiva.client_id == client_id,
            )
            .order_by(SnAliquotaEfetiva.competencia.desc())
        )
    )


def upsert_rates(
    session: Session, user: User, client_id: uuid.UUID, data: SnRatesIn
) -> tuple[SnAliquotaEfetiva, bool]:
    """Create or replace the month's rates. Returns ``(row, created)``."""
    get_client(session, user, client_id)
    row = session.scalar(
        select(SnAliquotaEfetiva)
        .where(
            SnAliquotaEfetiva.tenant_id == user.tenant_id,
            SnAliquotaEfetiva.client_id == client_id,
            SnAliquotaEfetiva.competencia == data.competencia,
        )
        .with_for_update()
    )
    created = row is None
    if row is None:
        row = SnAliquotaEfetiva(
            tenant_id=user.tenant_id, client_id=client_id, competencia=data.competencia
        )
        session.add(row)
    row.fator_r = data.fator_r
    row.impedimento_sublimite = data.impedimento_sublimite
    row.anexos = data.anexos_json()
    session.flush()
    _audit(session, user, "sn_rates_created" if created else "sn_rates_replaced", row)
    return row, created


def delete_rates(session: Session, user: User, client_id: uuid.UUID, rates_id: uuid.UUID) -> None:
    get_client(session, user, client_id)
    row = session.scalar(
        select(SnAliquotaEfetiva).where(
            SnAliquotaEfetiva.id == rates_id,
            SnAliquotaEfetiva.tenant_id == user.tenant_id,
            SnAliquotaEfetiva.client_id == client_id,
        )
    )
    if row is None:
        raise NotFoundError("Alíquotas não encontradas")
    _audit(session, user, "sn_rates_deleted", row)
    session.delete(row)
    session.flush()
