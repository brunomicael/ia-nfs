"""Draft + DPS orchestration: (re)generate and validate the DPS, and edit the draft by versions.

Every edit creates a NEW draft version (older ones are kept); the latest version is the one the
approval uses. Fiscal fields come only from the registered profile (rules 4 and 9).
"""

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.audit import record
from core.workflow.machine import transition
from core.workflow.states import (
    AWAITING_INFO,
    AWAITING_REVIEW,
    EDITABLE_DRAFT_STATES,
    EMISSION_ERROR,
)
from database.models import Client, InvoiceProfile, NfseDraft, ServiceRequest, User
from modules.clients.validation import normalize_cnpj
from modules.nfse.checks import check_input
from modules.nfse.dps_builder import build_dps
from modules.nfse.dps_input import collect_input, digits
from modules.nfse.messages import humanize_all
from modules.nfse.numbering import DpsNumber, allocate_number
from modules.nfse.xsd_validator import validate_dps
from modules.requests.documents import is_valid_cpf
from modules.review.service import RequestNotFoundError, latest_draft

DEFAULT_XSD_VERSION = "1.01"
EDITABLE_STATES = EDITABLE_DRAFT_STATES
EDITABLE_FIELDS = (
    "valor", "descricao", "tomador_nome", "tomador_documento", "competencia", "profile_id",
)  # fmt: skip


class DraftNotEditableError(Exception):
    """The request is not in a state where the draft may change (HTTP 409)."""


class DraftEditError(Exception):
    """The submitted data is invalid; no version was created (HTTP 422)."""


@dataclass(frozen=True)
class EditResult:
    draft: NfseDraft
    errors: list[str]
    status: str

    @property
    def valid(self) -> bool:
        return not self.errors


def _number_for(session: Session, request: ServiceRequest, draft: NfseDraft) -> DpsNumber:
    """One DPS number per request: reuse the earliest allocation, otherwise allocate."""
    if draft.dps_numero is not None and draft.dps_serie:
        return DpsNumber(draft.dps_serie, draft.dps_numero)
    earlier = session.scalar(
        select(NfseDraft)
        .where(
            NfseDraft.request_id == request.id,
            NfseDraft.dps_numero.is_not(None),
            NfseDraft.id != draft.id,
        )
        .order_by(NfseDraft.versao)
    )
    if earlier is not None and earlier.dps_serie and earlier.dps_numero is not None:
        draft.dps_serie, draft.dps_numero = earlier.dps_serie, earlier.dps_numero
        return DpsNumber(earlier.dps_serie, earlier.dps_numero)
    client = session.get(Client, request.client_id)
    if client is None:  # check_input already rejects a request without client
        raise DraftEditError("Cliente não identificado")
    number = allocate_number(session, client)
    draft.dps_serie, draft.dps_numero = number.serie, number.numero
    return number


def refresh_dps(
    session: Session,
    request: ServiceRequest,
    draft: NfseDraft,
    *,
    actor: str = "system",
    xsd_version: str = DEFAULT_XSD_VERSION,
    now: datetime | None = None,
) -> list[str]:
    """Regenerate and validate the DPS of ``draft``. Returns the (Portuguese) errors."""
    data = collect_input(session, request, draft)
    problems = check_input(data)
    if problems:
        draft.dps_xml = None
        draft.validation_errors = problems
    else:
        number = _number_for(session, request, draft)
        xml = build_dps(data, number=number, now=now or datetime.now(UTC))
        draft.dps_xml = xml  # kept even when invalid, so the manager can see what was built
        draft.validation_errors = humanize_all(validate_dps(xml, xsd_version))
    session.flush()
    record(session, tenant_id=request.tenant_id, actor=actor, acao="dps_built",
           entidade="service_requests", entidade_id=request.id,
           detalhes={"versao": draft.versao, "valida": not draft.validation_errors,
                     "erros": len(draft.validation_errors),
                     "serie": draft.dps_serie, "numero": draft.dps_numero})  # fmt: skip
    return list(draft.validation_errors)


# ---- editing -------------------------------------------------------------------------------


def _clean_changes(changes: dict[str, Any]) -> dict[str, Any]:
    unknown = set(changes) - set(EDITABLE_FIELDS)
    if unknown:
        raise DraftEditError("Campo não editável: " + ", ".join(sorted(unknown)))
    if not changes:
        raise DraftEditError("Informe ao menos um campo para alterar")
    clean = dict(changes)
    if "valor" in clean:
        try:
            amount = Decimal(str(clean["valor"]))
        except InvalidOperation as exc:
            raise DraftEditError("Valor inválido") from exc
        if amount <= 0 or amount != amount.quantize(Decimal("0.01")) or len(str(int(amount))) > 15:
            raise DraftEditError("Valor deve ser positivo, com até 2 casas decimais")
        clean["valor"] = amount
    if "competencia" in clean and clean["competencia"] is not None:
        value = clean["competencia"]
        if isinstance(value, str):
            if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value):
                raise DraftEditError("Competência deve estar no formato AAAA-MM")
            value = date(int(value[:4]), int(value[5:7]), 1)
        clean["competencia"] = value.replace(day=1)
    if "tomador_documento" in clean:
        doc = digits(clean["tomador_documento"])
        valid = (
            not doc or (len(doc) == 11 and is_valid_cpf(doc)) or (len(doc) == 14 and _cnpj_ok(doc))
        )
        if not valid:
            raise DraftEditError("Documento do tomador (CPF/CNPJ) inválido")
        clean["tomador_documento"] = doc
    if "descricao" in clean:
        clean["descricao"] = str(clean["descricao"] or "").strip()
    if "tomador_nome" in clean:
        clean["tomador_nome"] = str(clean["tomador_nome"] or "").strip()
    return clean


def _cnpj_ok(value: str) -> bool:
    try:
        normalize_cnpj(value)
    except ValueError:
        return False
    return True


def edit_draft(
    session: Session,
    user: User,
    request_id: uuid.UUID,
    changes: dict[str, Any],
    *,
    xsd_version: str = DEFAULT_XSD_VERSION,
    now: datetime | None = None,
) -> EditResult:
    """Apply an edit as a new draft version, regenerate/validate the DPS and audit it."""
    request = session.scalar(
        select(ServiceRequest)
        .where(ServiceRequest.id == request_id, ServiceRequest.tenant_id == user.tenant_id)
        .with_for_update()
    )
    if request is None:
        raise RequestNotFoundError("Solicitação não encontrada")
    if request.status not in EDITABLE_STATES:
        raise DraftNotEditableError(
            f"O rascunho não pode ser editado com a solicitação em '{request.status}'"
        )
    clean = _clean_changes(changes)

    previous = latest_draft(session, request)
    profile_id = clean.get("profile_id") or (
        previous.profile_id if previous else (request.extracted or {}).get("profile_id")
    )
    profile: InvoiceProfile | None = None
    if profile_id:
        try:
            wanted = uuid.UUID(str(profile_id))
        except ValueError as exc:
            raise DraftEditError("Perfil de nota inválido") from exc
        profile = session.scalar(
            select(InvoiceProfile).where(
                InvoiceProfile.id == wanted,
                InvoiceProfile.client_id == request.client_id,
                InvoiceProfile.tenant_id == request.tenant_id,
                InvoiceProfile.ativo.is_(True),
            )
        )
        if profile is None:
            raise DraftEditError("Perfil de nota não pertence a este cliente ou está inativo")
    if previous is None and ("valor" not in clean or profile is None):
        raise DraftEditError("Informe o valor e o perfil de nota para criar o rascunho")

    tomador = dict((previous.tomador if previous else None) or {})
    if "tomador_nome" in clean:
        tomador["nome"] = clean["tomador_nome"] or None
    if "tomador_documento" in clean:
        doc = clean["tomador_documento"]
        tomador["documento"] = doc or None
        tomador["tipo"] = ("cpf" if len(doc) == 11 else "cnpj") if doc else None

    description = clean.get("descricao")
    if description is None:
        profile_changed = "profile_id" in clean and (
            previous is None or previous.profile_id != profile_id
        )
        description = (
            profile.descricao_padrao if profile and (previous is None or profile_changed)
            else (previous.descricao if previous else "")
        )  # fmt: skip

    new = NfseDraft(
        tenant_id=request.tenant_id,
        request_id=request.id,
        versao=(previous.versao + 1) if previous else 1,
        profile_id=profile.id if profile else None,
        valor=clean.get("valor", previous.valor if previous else Decimal("0")),
        descricao=description,
        tomador=tomador or None,
        competencia=clean["competencia"] if "competencia" in clean
        else (previous.competencia if previous else None),
        dps_serie=previous.dps_serie if previous else None,
        dps_numero=previous.dps_numero if previous else None,
        validation_errors=[],
    )  # fmt: skip
    session.add(new)
    session.flush()
    errors = refresh_dps(
        session, request, new, actor=str(user.id), xsd_version=xsd_version, now=now
    )
    record(
        session,
        tenant_id=request.tenant_id,
        actor=str(user.id),
        acao="draft_edited",
        entidade="service_requests",
        entidade_id=request.id,
        detalhes={"versao": new.versao, "campos": sorted(changes), "valida": not errors},
    )
    if not errors and request.status in (AWAITING_INFO, EMISSION_ERROR):
        transition(
            session, request, AWAITING_REVIEW, actor=str(user.id), reason="Rascunho corrigido"
        )
    return EditResult(new, errors, request.status)
