"""Emission of an approved NFS-e (CLAUDE.md 9.2): the only module that transmits a DPS.

Order is fixed: valid unused approval -> prerequisites (URL, certificate) -> look up whether the
DPS already became an NFS-e -> sign -> submit -> handle the outcome. Communication failures keep
the request in ``approved_emission`` (the job is retried; every retry looks up first, so a DPS is
never sent twice). Audit entries never carry the certificate, passwords or the XML.
"""

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from lxml import etree
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.audit import record
from core.workflow.machine import transition
from core.workflow.states import (
    APPROVED_EMISSION,
    BLOCKED_CREDENTIALING,
    EMISSION_ERROR,
    ISSUED,
)
from database.models import Approval, Client, NfseDraft, NfseEmission, ServiceRequest
from modules.documents.storage import DocumentStorage, save_document
from modules.nfse.certificates import (
    CertificateUnavailableError,
    LoadedCertificate,
    load_certificate,
)
from modules.nfse.client import NfseClient
from modules.nfse.dps_builder import NS
from modules.nfse.response_handler import (
    Authorized,
    NfseCommunicationError,
    NfseNotAuthorizedError,
    NotAuthorized,
    Rejected,
)
from modules.nfse.signer import SigningError, sign_dps
from modules.review.service import approval_still_valid, latest_draft

Outcome = Literal[
    "ignored", "invalid_approval", "blocked", "authorized", "rejected", "unavailable", "error"
]
ClientFactory = Callable[[LoadedCertificate], NfseClient]
SYSTEM = "system"


@dataclass(frozen=True)
class EmissionContext:
    base_url: str
    certs_dir: Path
    client_factory: ClientFactory
    storage: DocumentStorage
    environ: Mapping[str, str] | None = None
    xsd_version: str = "1.01"


def dps_identifier(dps_xml: str) -> str | None:
    root = etree.fromstring(dps_xml.encode())
    inf = root.find(f"{{{NS}}}infDPS")
    return inf.get("Id") if inf is not None else None


def _audit(session: Session, request: ServiceRequest, acao: str, **details: object) -> None:
    record(
        session,
        tenant_id=request.tenant_id,
        actor=SYSTEM,
        acao=acao,
        entidade="service_requests",
        entidade_id=request.id,
        detalhes=dict(details),
    )


def _unused_approval(session: Session, request: ServiceRequest) -> Approval | None:
    return session.scalar(
        select(Approval)
        .where(
            Approval.request_id == request.id,
            Approval.acao == "approve_emission",
            Approval.usado.is_(False),
        )
        .order_by(Approval.created_at.desc())
    )


def _emission_row(
    session: Session, request: ServiceRequest, draft: NfseDraft, dps_id: str
) -> NfseEmission:
    row = session.scalar(
        select(NfseEmission).where(
            NfseEmission.request_id == request.id,
            NfseEmission.draft_versao == draft.versao,
            NfseEmission.situacao.in_(("sending", "unavailable", "blocked")),
        )
    )
    if row is None:
        row = NfseEmission(
            tenant_id=request.tenant_id,
            request_id=request.id,
            draft_versao=draft.versao,
            dps_id=dps_id,
            situacao="sending",
            tentativas=0,
            erros=[],
        )
        session.add(row)
    row.situacao = "sending"
    row.tentativas = (row.tentativas or 0) + 1
    session.flush()
    return row


def _block(session: Session, request: ServiceRequest, draft: NfseDraft, reason: str) -> Outcome:
    row = _emission_row(session, request, draft, dps_identifier(draft.dps_xml or "") or "")
    row.situacao, row.mensagem = "blocked", reason
    transition(session, request, BLOCKED_CREDENTIALING, actor=SYSTEM, reason=reason)
    _audit(session, request, "nfse_emission_blocked", motivo=reason)
    return "blocked"


def _fail(
    session: Session,
    request: ServiceRequest,
    approval: Approval | None,
    reason: str,
    row: NfseEmission | None = None,
) -> Outcome:
    if approval is not None:
        approval.usado = True
    if row is not None:
        row.situacao, row.mensagem = "rejected", reason
    transition(session, request, EMISSION_ERROR, actor=SYSTEM, reason=reason)
    _audit(session, request, "nfse_emission_error", motivo=reason)
    return "error"


def _authorize(
    session: Session,
    ctx: EmissionContext,
    request: ServiceRequest,
    approval: Approval,
    row: NfseEmission,
    chave: str,
    nfse_xml: str,
    signed_xml: str | None,
    http_status: int | None,
) -> Outcome:
    if signed_xml is not None:
        save_document(session, ctx.storage, request, "dps_xml", signed_xml.encode(),
                      origem="assinada")  # fmt: skip
    save_document(session, ctx.storage, request, "nfse_xml", nfse_xml.encode(),
                  chave_acesso=chave, origem="sefin_nacional")  # fmt: skip
    row.situacao, row.chave_acesso, row.http_status = "authorized", chave, http_status
    row.mensagem = None
    approval.usado = True
    transition(session, request, ISSUED, actor=SYSTEM, reason="NFS-e autorizada")
    _audit(session, request, "nfse_emission_authorized", chave_acesso=chave)
    return "authorized"


def emit_nfse(session: Session, request_id: uuid.UUID, ctx: EmissionContext) -> Outcome:
    request = session.get(ServiceRequest, request_id, with_for_update=True)
    if request is None or request.status != APPROVED_EMISSION:
        return "ignored"

    # 1. a valid, unused approval of exactly this draft
    approval = _unused_approval(session, request)
    draft = latest_draft(session, request)
    if approval is None or draft is None or not approval_still_valid(approval, draft):
        return _fail(session, request, approval, "Aprovação inválida: o rascunho mudou")
    dps_xml = draft.dps_xml or ""
    dps_id = dps_identifier(dps_xml) if dps_xml else None
    if not dps_id:
        return _fail(session, request, approval, "DPS sem identificador")

    # 2. prerequisites: environment URL and a usable certificate
    client = session.get(Client, request.client_id) if request.client_id else None
    if client is None:
        return _fail(session, request, approval, "Solicitação sem cliente")
    if not ctx.base_url:
        return _block(session, request, draft, "NFSE_BASE_URL não configurada (Produção Restrita)")
    try:
        certificate = load_certificate(session, client, ctx.certs_dir, ctx.environ)
    except CertificateUnavailableError as exc:
        return _block(session, request, draft, f"Certificado indisponível: {exc}")

    row = _emission_row(session, request, draft, dps_id)
    _audit(session, request, "nfse_emission_started", tentativa=row.tentativas, dps_id=dps_id)
    api = ctx.client_factory(certificate)

    def unavailable(reason: str, status: int | None = None) -> Outcome:
        row.situacao, row.mensagem, row.http_status = "unavailable", reason, status
        _audit(session, request, "nfse_emission_unavailable", motivo=reason)
        return "unavailable"

    def refused(status: int) -> Outcome:
        row.http_status = status
        return _block(session, request, draft, f"A API recusou o certificado (HTTP {status})")

    # 3. never send before checking whether this DPS already became an NFS-e
    try:
        already = api.dps_exists(dps_id)
        if already:
            chave = api.get_chave_by_dps(dps_id)
            if not chave:
                return _fail(
                    session,
                    request,
                    approval,
                    "A NFS-e desta DPS já foi gerada, mas a chave não pôde ser recuperada; "
                    "consulte o portal do emissor. Nada foi reenviado.",
                    row,
                )
            document = api.get_nfse(chave)
            return _authorize(session, ctx, request, approval, row, chave,
                              document.nfse_xml, None, None)  # fmt: skip
    except NfseNotAuthorizedError as exc:
        return refused(exc.http_status)
    except NfseCommunicationError as exc:
        return unavailable(exc.motivo, exc.http_status)

    # 4. sign exactly the approved XML and submit
    try:
        signed = sign_dps(
            dps_xml,
            certificate,
            approved_sha256=str(approval.payload_snapshot["dps_sha256"]),
            xsd_version=ctx.xsd_version,
        )
    except SigningError as exc:
        return _fail(session, request, approval, str(exc), row)

    result = api.submit(signed)
    if isinstance(result, Authorized):
        return _authorize(session, ctx, request, approval, row, result.chave_acesso,
                          result.nfse_xml, signed, result.http_status)  # fmt: skip
    if isinstance(result, Rejected):
        row.situacao, row.http_status = "rejected", result.http_status
        row.erros = [
            {"codigo": e.codigo, "descricao": e.descricao, "complemento": e.complemento}
            for e in result.erros
        ]
        row.mensagem = "; ".join(e.text() for e in result.erros)[:1000]
        approval.usado = True
        transition(
            session, request, EMISSION_ERROR, actor=SYSTEM, reason="NFS-e rejeitada pela API"
        )
        _audit(
            session,
            request,
            "nfse_emission_rejected",
            codigos=[e.codigo for e in result.erros],
            http_status=result.http_status,
        )
        return "rejected"
    if isinstance(result, NotAuthorized):
        return refused(result.http_status)
    return unavailable(result.motivo, result.http_status)
