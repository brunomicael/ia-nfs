"""DANFSe generation for an authorized NFS-e (CLAUDE.md 9.4): ``issued`` -> ``ready_to_send``.

The generator receives only the stored ``nfse_xml`` (hash checked). Every failure keeps the request
in ``issued``: communication failures are retried by the job; refusals and missing configuration
wait for the manager ("Gerar DANFSe novamente"). At most one ``danfse_pdf`` per request: the row
lock serializes concurrent runs and an existing PDF only completes the pending transition.
Reaching ``ready_to_send`` sends nothing to the client. Audit entries never carry the XML or PDF.
"""

import uuid
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.audit import record
from core.workflow.machine import transition
from core.workflow.states import ISSUED, READY_TO_SEND
from database.models import Document, ServiceRequest
from modules.danfse.client import DanfseClient, DanfseRejectedError, DanfseUnavailableError
from modules.documents.storage import DocumentIntegrityError, DocumentStorage, save_document

Outcome = Literal[
    "ignored",
    "generated",
    "already_generated",
    "not_configured",
    "integrity_error",
    "rejected",
    "unavailable",
]
SYSTEM = "system"
ORIGEM = "gerador_danfse"
NOT_CONFIGURED = "Gerador de DANFSe não configurado (DANFSE_URL)"


@dataclass(frozen=True)
class DanfseContext:
    client: DanfseClient | None  # None when DANFSE_URL is not set
    storage: DocumentStorage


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


def latest_document(session: Session, request: ServiceRequest, tipo: str) -> Document | None:
    return session.scalar(
        select(Document)
        .where(Document.request_id == request.id, Document.tipo == tipo)
        .order_by(Document.created_at.desc(), Document.id.desc())
        .limit(1)
    )


def _complete(session: Session, request: ServiceRequest) -> None:
    transition(session, request, READY_TO_SEND, actor=SYSTEM, reason="DANFSe gerado")


def generate_danfse(session: Session, request_id: uuid.UUID, ctx: DanfseContext) -> Outcome:
    request = session.get(ServiceRequest, request_id, with_for_update=True)
    if request is None or request.status != ISSUED:
        return "ignored"

    if latest_document(session, request, "danfse_pdf") is not None:
        _complete(session, request)
        return "already_generated"

    if ctx.client is None:
        _audit(session, request, "danfse_failed", motivo=NOT_CONFIGURED)
        return "not_configured"

    nfse = latest_document(session, request, "nfse_xml")
    if nfse is None:
        _audit(session, request, "danfse_failed", motivo="XML da NFS-e autorizada não encontrado")
        return "integrity_error"
    try:
        nfse_xml = ctx.storage.read(nfse.caminho, nfse.sha256)
    except DocumentIntegrityError as exc:
        _audit(session, request, "danfse_failed", motivo=f"XML da NFS-e: {exc}")
        return "integrity_error"

    _audit(session, request, "danfse_started", documento_nfse=str(nfse.id))
    try:
        pdf = ctx.client.render(nfse_xml)
    except DanfseRejectedError as exc:
        _audit(session, request, "danfse_failed", motivo=exc.mensagem, http_status=exc.http_status)
        return "rejected"
    except DanfseUnavailableError as exc:
        _audit(session, request, "danfse_unavailable", motivo=exc.motivo,
               http_status=exc.http_status)  # fmt: skip
        return "unavailable"

    document = save_document(session, ctx.storage, request, "danfse_pdf", pdf,
                             chave_acesso=nfse.chave_acesso, origem=ORIGEM)  # fmt: skip
    _audit(session, request, "danfse_generated", documento=str(document.id),
           sha256=document.sha256)  # fmt: skip
    _complete(session, request)
    return "generated"
