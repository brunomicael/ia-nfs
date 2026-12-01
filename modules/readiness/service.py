"""Load registered facts for the readiness checklist (read-only; the manager sees the result)."""

import uuid
from dataclasses import asdict
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import (
    Client,
    ClientCredential,
    InvoiceProfile,
    NfseEmission,
    ServiceRequest,
    SnAliquotaEfetiva,
    User,
)
from modules.clients.service import get_client
from modules.procuration.service import find_procuration, is_usable
from modules.readiness.checklist import ClientFacts, PhaseReadiness, ProfileFacts, evaluate
from modules.readiness.sources import INTEGRA_CONTADOR, LEIAUTE_IBS_CBS, has_recent_source

__all__ = ["client_readiness", "facts_for", "office_readiness", "to_dict"]


def facts_for(
    session: Session, client: Client, today: date, *, leiaute: bool, integra: bool
) -> ClientFacts:
    tid, cid = client.tenant_id, client.id
    profiles = session.scalars(
        select(InvoiceProfile).where(
            InvoiceProfile.tenant_id == tid, InvoiceProfile.client_id == cid,
            InvoiceProfile.ativo.is_(True),
        )
    ).all()  # fmt: skip
    rates = session.scalar(
        select(SnAliquotaEfetiva.id).where(
            SnAliquotaEfetiva.tenant_id == tid, SnAliquotaEfetiva.client_id == cid,
            SnAliquotaEfetiva.competencia == today.replace(day=1),
        )
    )  # fmt: skip
    credentials = session.scalars(
        select(ClientCredential).where(
            ClientCredential.tenant_id == tid, ClientCredential.client_id == cid,
            ClientCredential.tipo == "a1", ClientCredential.ativo.is_(True),
        )
    ).all()  # fmt: skip
    authorized = session.scalar(
        select(NfseEmission.id)
        .join(ServiceRequest, ServiceRequest.id == NfseEmission.request_id)
        .where(NfseEmission.tenant_id == tid, ServiceRequest.client_id == cid,
               NfseEmission.situacao == "authorized")
        .limit(1)
    )  # fmt: skip
    procuration = find_procuration(session, tid, cid)
    return ClientFacts(
        regime_tributario=client.regime_tributario,
        anexo_simples=client.anexo_simples,
        opcao_ibs_cbs=client.opcao_ibs_cbs,
        active_profiles=tuple(
            ProfileFacts(p.nome, p.nbs, p.c_ativ_sn, p.c_class_trib) for p in profiles
        ),
        has_rates_for_current_month=rates is not None,
        credential_valid=any(c.validade is None or c.validade >= today for c in credentials),
        has_authorized_restricted_emission=authorized is not None,
        procuration_usable=is_usable(procuration, today),
        procuration_services=frozenset(s.upper() for s in procuration.servicos)
        if procuration else frozenset(),
        leiaute_source_confirmed=leiaute,
        integra_source_confirmed=integra,
    )  # fmt: skip


def _sources(session: Session, tenant_id: uuid.UUID, today: date) -> tuple[bool, bool]:
    return (has_recent_source(session, tenant_id, LEIAUTE_IBS_CBS, today=today),
            has_recent_source(session, tenant_id, INTEGRA_CONTADOR, today=today))  # fmt: skip


def client_readiness(
    session: Session, user: User, client_id: uuid.UUID, today: date | None = None
) -> tuple[Client, tuple[PhaseReadiness, ...]]:
    today = today or date.today()
    client = get_client(session, user, client_id)
    leiaute, integra = _sources(session, user.tenant_id, today)
    return client, evaluate(facts_for(session, client, today, leiaute=leiaute, integra=integra))


def office_readiness(
    session: Session, user: User, today: date | None = None
) -> list[tuple[Client, tuple[PhaseReadiness, ...]]]:
    """Active clients of the manager's office only."""
    today = today or date.today()
    leiaute, integra = _sources(session, user.tenant_id, today)
    clients = session.scalars(
        select(Client)
        .where(Client.tenant_id == user.tenant_id, Client.situacao == "ativo")
        .order_by(Client.razao_social)
    ).all()
    return [(c, evaluate(facts_for(session, c, today, leiaute=leiaute, integra=integra)))
            for c in clients]  # fmt: skip


def to_dict(phases: tuple[PhaseReadiness, ...]) -> list[dict[str, object]]:
    return [
        {"fase": p.fase, "titulo": p.titulo, "pronto": p.pronto, "faltando": p.faltando,
         "criterios": [asdict(c) for c in p.criterios]}
        for p in phases
    ]  # fmt: skip
