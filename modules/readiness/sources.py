"""Verified official sources (layout, technical notes, API docs) and their versions.

A source starts "to confirm" (``verificado_em`` is empty) and only counts once a manager marks it
verified. Fiscal phases may fix a version only from a recent verified record.
"""

import uuid
from datetime import date, timedelta

from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.audit import record
from database.models import OfficialSourceCheck, User
from modules.clients.service import NotFoundError

__all__ = ["SEED_SOURCES", "SOURCE_MAX_AGE_DAYS", "SourceIn", "confirm_source", "create_source",
           "has_recent_source", "list_sources", "load_seed_sources"]  # fmt: skip

SOURCE_MAX_AGE_DAYS = 180
LEIAUTE_IBS_CBS = "leiaute_ibs_cbs"
INTEGRA_CONTADOR = "integra_contador"

# From the web survey of 2026-12-01 (design.md of pos-mvp-escopo-ampliado). All "to confirm".
SEED_SOURCES: tuple[tuple[str, str, str], ...] = (
    (LEIAUTE_IBS_CBS, "https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/rtc",
     "Seção RTC da documentação técnica da NFS-e"),
    (LEIAUTE_IBS_CBS,
     "https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/rtc-producao-restrita-piloto/"
     "nt-004-se-cgnfse-novo-layout-rtc-v2-00-20251210.pdf", "NT 004 SE/CGNFS-e (v2.00)"),
    (LEIAUTE_IBS_CBS,
     "https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/rtc/nt-007-se-cgnfse-v1-0.pdf",
     "NT 007 SE/CGNFS-e"),
    (INTEGRA_CONTADOR, "https://loja.serpro.gov.br/en/integracontador",
     "Loja SERPRO: contratação e catálogo do Integra Contador"),
)  # fmt: skip


class SourceIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    assunto: str
    url: str
    versao: str | None = None
    data_publicacao: date | None = None
    observacao: str | None = None

    @field_validator("assunto", "url")
    @classmethod
    def _required(cls, value: str) -> str:
        if not value:
            raise ValueError("Campo obrigatório")
        return value

    @field_validator("url")
    @classmethod
    def _https(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("Use uma URL https://")
        return value

    @field_validator("versao", "observacao")
    @classmethod
    def _blank_to_none(cls, value: str | None) -> str | None:
        return value or None


def _audit(session: Session, user: User, acao: str, row: OfficialSourceCheck) -> None:
    record(session, tenant_id=user.tenant_id, actor=str(user.id), acao=acao,
           entidade="official_source_checks", entidade_id=row.id,
           detalhes={"assunto": row.assunto, "url": row.url, "versao": row.versao,
                     "verificado_em": row.verificado_em.isoformat() if row.verificado_em else None}
           )  # fmt: skip


def create_source(
    session: Session,
    user: User,
    data: SourceIn,
    *,
    verified: bool = False,
    today: date | None = None,
) -> OfficialSourceCheck:
    row = OfficialSourceCheck(tenant_id=user.tenant_id, **data.model_dump())
    if verified:
        row.verificado_em = today or date.today()
        row.verificado_por = user.id
    session.add(row)
    session.flush()
    _audit(session, user, "official_source_created", row)
    return row


def confirm_source(
    session: Session, user: User, source_id: uuid.UUID, *, today: date | None = None
) -> OfficialSourceCheck:
    """A human states they read the source at its current version."""
    row = session.scalar(
        select(OfficialSourceCheck).where(
            OfficialSourceCheck.id == source_id, OfficialSourceCheck.tenant_id == user.tenant_id
        )
    )
    if row is None:
        raise NotFoundError("Fonte não encontrada")
    row.verificado_em = today or date.today()
    row.verificado_por = user.id
    session.flush()
    _audit(session, user, "official_source_confirmed", row)
    return row


def list_sources(
    session: Session, tenant_id: uuid.UUID, assunto: str | None = None
) -> list[OfficialSourceCheck]:
    stmt = select(OfficialSourceCheck).where(OfficialSourceCheck.tenant_id == tenant_id)
    if assunto:
        stmt = stmt.where(OfficialSourceCheck.assunto == assunto)
    return list(session.scalars(stmt.order_by(OfficialSourceCheck.created_at)))


def has_recent_source(
    session: Session, tenant_id: uuid.UUID, assunto: str, *, today: date | None = None,
    max_age_days: int = SOURCE_MAX_AGE_DAYS,
) -> bool:  # fmt: skip
    """True when some record of the subject was human-verified within ``max_age_days``."""
    limit = (today or date.today()) - timedelta(days=max_age_days)
    return any(
        r.verificado_em is not None and r.verificado_em >= limit
        for r in list_sources(session, tenant_id, assunto)
    )


def load_seed_sources(session: Session, user: User) -> int:
    """Insert the surveyed sources as "to confirm" (idempotent by subject + URL)."""
    known = {(r.assunto, r.url) for r in list_sources(session, user.tenant_id)}
    added = 0
    for assunto, url, obs in SEED_SOURCES:
        if (assunto, url) not in known:
            create_source(session, user, SourceIn(assunto=assunto, url=url, observacao=obs))
            added += 1
    return added
