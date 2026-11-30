"""``send_to_client``: the ONLY code path that sends a WhatsApp message to a client.

Rule 1 of CLAUDE.md as a technical guard: nothing leaves without an ``approve_send`` approval
that is valid (same request, same content), unused and created by a manager action. The approval
is marked used and committed *before* the HTTP call, so a client never receives the same
approved message twice (a failure costs the manager one more click, never a duplicate).
Audit entries never carry the message body or the PDF, only sizes, hashes and message ids.
"""

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.audit import record
from core.workflow.machine import transition
from core.workflow.states import AWAITING_INFO, READY_TO_SEND, SENT
from database.models import (
    Approval,
    Client,
    Conversation,
    Document,
    Message,
    ServiceRequest,
)
from modules.documents.storage import DocumentIntegrityError, DocumentStorage
from modules.requests.intake import sender_phone
from modules.whatsapp.client import (
    WhatsAppClient,
    WhatsAppRejectedError,
    WhatsAppUnavailableError,
)

WINDOW = timedelta(hours=24)
MAX_TEXT_CHARS = 1024  # document caption limit of the Cloud API

Kind = Literal["document", "question"]
Outcome = Literal["sent", "template_sent", "question_sent", "failed"]


class DeliveryRefusedError(Exception):
    """Nothing was sent (and the approval was not consumed). ``motivo`` is manager-readable."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


class ApprovalInvalidError(DeliveryRefusedError):
    pass


@dataclass(frozen=True)
class SendResult:
    outcome: Outcome
    message_id: uuid.UUID | None = None
    wa_message_id: str | None = None
    error: str | None = None


def build_send_snapshot(kind: Kind, text: str, document_sha256: str | None) -> dict[str, object]:
    """Exactly what a send approval covers: kind, final text and the PDF hash."""
    return {"kind": kind, "texto": text, "document_sha256": document_sha256}


def latest_pdf(session: Session, request: ServiceRequest) -> Document | None:
    return session.scalar(
        select(Document)
        .where(Document.request_id == request.id, Document.tipo == "danfse_pdf")
        .order_by(Document.created_at.desc())
        .limit(1)
    )


def origin_conversation(
    session: Session, request: ServiceRequest
) -> tuple[Conversation, str] | None:
    """The conversation (and the exact phone) the request came from: the only allowed target."""
    if not request.message_ids:
        return None
    message = session.get(Message, request.message_ids[0])
    if message is None:
        return None
    conversation = session.get(Conversation, message.conversation_id)
    if conversation is None:  # pragma: no cover - FK guarantees it
        return None
    return conversation, sender_phone(message, conversation)


def last_inbound_at(session: Session, conversation: Conversation) -> datetime | None:
    return session.scalar(
        select(Message.created_at)
        .where(Message.conversation_id == conversation.id, Message.direcao == "in")
        .order_by(Message.created_at.desc())
        .limit(1)
    )


def window_open(last_inbound: datetime | None, now: datetime) -> bool:
    return last_inbound is not None and now - last_inbound < WINDOW


def _audit(
    session: Session,
    request: ServiceRequest,
    actor: str,
    acao: str,
    resultado: str,
    **details: object,
) -> None:
    record(session, tenant_id=request.tenant_id, actor=actor, acao=acao,
           entidade="service_requests", entidade_id=request.id,
           detalhes=dict(details), resultado=resultado)  # fmt: skip


def _refuse(
    session: Session,
    request: ServiceRequest,
    actor: str,
    motivo: str,
    error: type[DeliveryRefusedError] = DeliveryRefusedError,
) -> DeliveryRefusedError:
    _audit(session, request, actor, "delivery_refused", "refused", motivo=motivo)
    return error(motivo)


def send_to_client(
    session: Session,
    request: ServiceRequest,
    *,
    approval_id: uuid.UUID | None,
    kind: Kind,
    text: str,
    wa: WhatsAppClient,
    storage: DocumentStorage,
    template_name: str = "",
    template_language: str = "pt_BR",
    now: datetime | None = None,
) -> SendResult:
    """Send ``text`` (and the DANFSe PDF for ``kind='document'``) to the request's own contact."""
    now = now or datetime.now(UTC)
    approval = session.get(Approval, approval_id) if approval_id is not None else None
    actor = str(approval.user_id) if approval is not None else "unknown"

    # -- the guard: no valid, unused, matching approval -> nothing leaves --------------------
    if approval is None:
        raise _refuse(
            session, request, actor, "Envio sem aprovação do gestor", ApprovalInvalidError
        )
    if approval.request_id != request.id or approval.acao != "approve_send":
        raise _refuse(session, request, actor, "Aprovação de envio inválida", ApprovalInvalidError)
    if approval.usado:
        raise _refuse(
            session, request, actor, "Aprovação de envio já utilizada", ApprovalInvalidError
        )

    text = text.strip()
    if not text:
        raise _refuse(session, request, actor, "O texto da mensagem está vazio")
    if len(text) > MAX_TEXT_CHARS:
        raise _refuse(session, request, actor, f"O texto excede {MAX_TEXT_CHARS} caracteres")

    required = READY_TO_SEND if kind == "document" else AWAITING_INFO
    if request.status != required:
        raise _refuse(session, request, actor, f"Envio não permitido no estado {request.status}")

    document = latest_pdf(session, request) if kind == "document" else None
    if kind == "document" and document is None:
        raise _refuse(session, request, actor, "DANFSe ainda não foi gerado")
    sha = document.sha256 if document is not None else None
    if approval.payload_snapshot != build_send_snapshot(kind, text, sha):
        raise _refuse(session, request, actor,
                      "O conteúdo mudou depois da aprovação", ApprovalInvalidError)  # fmt: skip

    content = b""
    if document is not None:
        try:
            content = storage.read(document.caminho, document.sha256)
        except DocumentIntegrityError as exc:
            raise _refuse(session, request, actor, f"PDF inválido: {exc}") from exc

    origin = origin_conversation(session, request)
    if origin is None:
        raise _refuse(session, request, actor, "Não há conversa de origem para esta solicitação")
    conversation, phone = origin
    client = session.get(Client, request.client_id) if request.client_id else None
    if client is None:
        raise _refuse(session, request, actor, "Solicitação sem cliente identificado")

    in_window = window_open(last_inbound_at(session, conversation), now)
    use_template = kind == "document" and not in_window
    if use_template and not template_name:
        raise _refuse(
            session, request, actor,
            "Janela de 24 h fechada e nenhum template configurado "
            "(WHATSAPP_TEMPLATE_DOCUMENTO_PRONTO)",
        )  # fmt: skip
    if kind == "question" and not in_window:
        raise _refuse(session, request, actor,
                      "Janela de 24 h fechada: a pergunta só pode ser enviada "
                      "após resposta do cliente")  # fmt: skip

    # -- point of no return: consume the approval and commit BEFORE calling the Meta API ------
    approval.usado = True
    session.commit()

    message_type = "template" if use_template else ("document" if kind == "document" else "text")
    try:
        if use_template:
            wa_id = wa.send_template(phone, template_name, template_language, [client.razao_social])
        elif kind == "document":
            filename = f"DANFSe-{document.chave_acesso or request.id}.pdf"  # type: ignore[union-attr]
            media_id = wa.upload_media(content, filename, "application/pdf")
            wa_id = wa.send_document(phone, media_id, filename, text)
        else:
            wa_id = wa.send_text(phone, text)
    except (WhatsAppUnavailableError, WhatsAppRejectedError) as exc:
        error = exc.motivo if isinstance(exc, WhatsAppUnavailableError) else exc.mensagem
        failed = Message(
            tenant_id=request.tenant_id, conversation_id=conversation.id,
            wa_message_id=f"failed:{uuid.uuid4()}", direcao="out", tipo=message_type,
            conteudo=text, delivery_status="failed", delivery_status_at=now,
        )  # fmt: skip
        session.add(failed)
        session.flush()
        _audit(session, request, actor, "delivery_failed", "error",
               kind=kind, tipo=message_type, message_id=str(failed.id),
               erro=error[:300])  # fmt: skip
        return SendResult("failed", message_id=failed.id, error=error)

    message = Message(
        tenant_id=request.tenant_id, conversation_id=conversation.id, wa_message_id=wa_id,
        direcao="out", tipo=message_type, conteudo=text, delivery_status="sent",
        delivery_status_at=now,
    )  # fmt: skip
    session.add(message)
    session.flush()
    outcome: Outcome = (
        "question_sent" if kind == "question" else ("template_sent" if use_template else "sent")
    )
    _audit(session, request, actor, "delivery_sent", "ok", kind=kind, tipo=message_type,
           message_id=str(message.id), wa_message_id=wa_id, caracteres=len(text),
           pdf_sha256=hashlib.sha256(content).hexdigest() if content else None)  # fmt: skip
    if outcome == "sent":
        transition(session, request, SENT, actor=actor, reason="Enviada ao cliente")
    return SendResult(outcome, message_id=message.id, wa_message_id=wa_id)
