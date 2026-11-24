"""DPS numbering per client and series, allocated under a row lock (no duplicates)."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from database.models import Client, DpsSequence

DEFAULT_SERIE = "1"


@dataclass(frozen=True)
class DpsNumber:
    serie: str
    numero: int


def allocate_number(session: Session, client: Client, serie: str = DEFAULT_SERIE) -> DpsNumber:
    """Next number of ``serie`` for ``client``; concurrent callers are serialized by a row lock."""
    session.execute(
        pg_insert(DpsSequence)
        .values(tenant_id=client.tenant_id, client_id=client.id, serie=serie, ultimo_numero=0)
        .on_conflict_do_nothing(constraint="uq_dps_sequences_client_serie")
    )
    row = session.scalars(
        select(DpsSequence)
        .where(DpsSequence.client_id == client.id, DpsSequence.serie == serie)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    row.ultimo_numero += 1
    session.flush()
    return DpsNumber(serie, row.ultimo_numero)
