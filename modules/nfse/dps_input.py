"""Everything the DPS builder needs, gathered from registered data only (never from the AI)."""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from database.models import Client, InvoiceProfile, NfseDraft, ServiceRequest


@dataclass(frozen=True)
class DpsInput:
    # provider (the client), from the registry
    cnpj: str = ""
    razao_social: str = ""
    inscricao_municipal: str | None = None
    municipio_ibge: str = ""
    regime: str = ""
    # service, from the invoice profile (rules 4 and 9: nothing fiscal comes from the AI)
    cod_servico_nacional: str = ""
    cod_tributacao_municipal: str | None = None
    nbs: str | None = None
    aliquota_iss: Decimal = Decimal("0")
    retencao_iss: bool = False
    # draft (what the manager reviews and may edit)
    descricao: str = ""
    valor: Decimal | None = None
    competencia: date | None = None
    tomador_nome: str | None = None
    tomador_documento: str | None = None  # digits only
    # presence flags, for clear error messages
    client_found: bool = False
    profile_found: bool = False


def digits(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def collect_input(session: Session, request: ServiceRequest, draft: NfseDraft) -> DpsInput:
    client = session.get(Client, request.client_id) if request.client_id else None
    profile = session.get(InvoiceProfile, draft.profile_id) if draft.profile_id else None
    tomador = draft.tomador or {}
    documento = digits(tomador.get("documento")) or None
    base = DpsInput(
        descricao=(draft.descricao or "").strip(),
        valor=draft.valor,
        competencia=draft.competencia,
        tomador_nome=(tomador.get("nome") or "").strip() or None,
        tomador_documento=documento,
        client_found=client is not None,
        profile_found=profile is not None and profile.client_id == request.client_id,
    )
    values = dict(base.__dict__)
    if client is not None:
        values.update(
            cnpj=client.cnpj,
            razao_social=client.razao_social,
            inscricao_municipal=(client.inscricao_municipal or "").strip() or None,
            municipio_ibge=client.municipio_ibge,
            regime=client.regime_tributario,
        )
    if profile is not None and values["profile_found"]:
        values.update(
            cod_servico_nacional=profile.cod_servico_nacional,
            cod_tributacao_municipal=(profile.cod_tributacao_municipal or "").strip() or None,
            nbs=(profile.nbs or "").strip() or None,
            aliquota_iss=profile.aliquota_iss,
            retencao_iss=profile.retencao_iss,
        )
    return DpsInput(**values)
