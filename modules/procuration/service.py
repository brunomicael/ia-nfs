"""Procuration records: manager-only, tenant-isolated, audited, with derived status.

Nothing here talks to e-CAC or SERPRO: the record is typed by the manager and labelled with how it
was verified. Readiness reads it; no fiscal flow does.
"""

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.audit import record
from database.models import ClientProcuration, User
from modules.clients.service import NotFoundError, get_client
from modules.procuration.schemas import ProcurationIn, ProcurationOut, Situacao

__all__ = ["delete_procuration", "effective_situacao", "find_procuration", "get_procuration",
           "is_stale", "is_usable", "put_procuration", "to_out"]  # fmt: skip


def effective_situacao(row: ClientProcuration, today: date) -> Situacao:
    """``expirada`` whenever the validity is past, whatever was stored."""
    if row.validade is not None and row.validade < today:
        return "expirada"
    return row.situacao  # type: ignore[return-value]


def is_usable(row: ClientProcuration | None, today: date) -> bool:
    """Only an ``ativa`` procuration within its validity counts; ``pendente`` never does."""
    return row is not None and effective_situacao(row, today) == "ativa"


def is_stale(row: ClientProcuration, today: date, stale_days: int) -> bool:
    if row.verificada_em is None:
        return True
    return (today - row.verificada_em).days > stale_days


def to_out(row: ClientProcuration, today: date, stale_days: int) -> ProcurationOut:
    return ProcurationOut(
        id=row.id, client_id=row.client_id, servicos=list(row.servicos), validade=row.validade,
        situacao=row.situacao,
        situacao_efetiva=effective_situacao(row, today), utilizavel=is_usable(row, today),
        verificada_em=row.verificada_em,
        forma_verificacao=row.forma_verificacao,
        desatualizada=is_stale(row, today, stale_days), observacao=row.observacao,
    )  # fmt: skip


def find_procuration(
    session: Session, tenant_id: uuid.UUID, client_id: uuid.UUID
) -> ClientProcuration | None:
    """Lookup without a user (readiness of a whole office)."""
    return session.scalar(
        select(ClientProcuration).where(
            ClientProcuration.tenant_id == tenant_id, ClientProcuration.client_id == client_id
        )
    )


def get_procuration(session: Session, user: User, client_id: uuid.UUID) -> ClientProcuration:
    get_client(session, user, client_id)
    row = find_procuration(session, user.tenant_id, client_id)
    if row is None:
        raise NotFoundError("Procuração não cadastrada")
    return row


def _audit(session: Session, user: User, acao: str, row: ClientProcuration) -> None:
    # No observation text: free text could carry anything. Only closed values go to the log.
    record(session, tenant_id=user.tenant_id, actor=str(user.id), acao=acao,
           entidade="client_procurations", entidade_id=row.id,
           detalhes={"client_id": str(row.client_id), "situacao": row.situacao,
                     "forma_verificacao": row.forma_verificacao,
                     "servicos": list(row.servicos)})  # fmt: skip


def put_procuration(
    session: Session, user: User, client_id: uuid.UUID, data: ProcurationIn
) -> tuple[ClientProcuration, bool]:
    """Create or replace the client's procuration. Returns ``(row, created)``."""
    get_client(session, user, client_id)
    row = session.scalar(
        select(ClientProcuration)
        .where(ClientProcuration.tenant_id == user.tenant_id,
               ClientProcuration.client_id == client_id)
        .with_for_update()
    )  # fmt: skip
    created = row is None
    if row is None:
        row = ClientProcuration(tenant_id=user.tenant_id, client_id=client_id)
        session.add(row)
    for field, value in data.model_dump().items():
        setattr(row, field, value)
    session.flush()
    _audit(session, user, "procuration_created" if created else "procuration_updated", row)
    return row, created


def delete_procuration(session: Session, user: User, client_id: uuid.UUID) -> None:
    row = get_procuration(session, user, client_id)
    _audit(session, user, "procuration_deleted", row)
    session.delete(row)
    session.flush()
