"""Turn a stored inbound message into a service request (identify client, apply rules).

This module only reads/writes the database. It never talks to WhatsApp: nothing is sent to
the client (CLAUDE.md rule 1).
"""

import logging
import uuid
from datetime import timedelta

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from core.audit import record
from core.workflow.states import NEEDS_HUMAN, RECEIVED
from database.models import Client, ClientContact, Conversation, Message, ServiceRequest
from modules.clients.phone import phone_variants
from modules.whatsapp.ingestion import has_request, mask_phone
from modules.whatsapp.parser import to_e164

logger = logging.getLogger(__name__)

MEDIA_TYPES = {"image", "document", "audio", "video", "sticker"}


def _decide(
    message: Message, contact: ClientContact | None, client: Client | None
) -> tuple[str, str | None, str | None]:
    """Pure rule table. Returns (status, intent, review_notes)."""
    if contact is None or client is None:
        return NEEDS_HUMAN, "unknown_sender", "Remetente desconhecido: telefone não cadastrado"
    if client.situacao == "inativo":
        return NEEDS_HUMAN, None, "Cliente inativo"
    if not contact.autorizado_a_solicitar:
        return NEEDS_HUMAN, None, "Contato não autorizado a solicitar"
    if message.tipo != "text":
        note = (
            "mídia não interpretada"
            if message.tipo in MEDIA_TYPES
            else "tipo de mensagem não interpretado"
        )
        return NEEDS_HUMAN, None, note
    return RECEIVED, None, None


def _find_contact(
    session: Session, tenant_id: uuid.UUID, phone: str
) -> tuple[ClientContact | None, Client | None]:
    """Contact for the sender phone, tolerant to the Brazilian 9th digit.

    The exact number wins over its variant. Phones are unique per office, so at most one
    contact matches the exact number and the result is never ambiguous.
    """
    found = list(
        session.scalars(
            select(ClientContact).where(
                ClientContact.tenant_id == tenant_id,
                ClientContact.telefone_e164.in_(phone_variants(phone)),
            )
        )
    )
    if not found:
        return None, None
    contact = next((c for c in found if c.telefone_e164 == phone), found[0])
    return contact, session.get(Client, contact.client_id)


def sender_phone(message: Message, conversation: Conversation) -> str:
    """The phone this message came from (a conversation keeps only the first variant seen)."""
    raw = (message.payload_bruto or {}).get("from")
    return to_e164(raw) or conversation.telefone


def _open_request_to_extend(
    session: Session, message: Message, client_id: uuid.UUID, window_seconds: int
) -> ServiceRequest | None:
    """A still-``received`` request of the same client whose last message is within the window."""
    candidates = session.scalars(
        select(ServiceRequest)
        .where(
            ServiceRequest.tenant_id == message.tenant_id,
            ServiceRequest.client_id == client_id,
            ServiceRequest.status == RECEIVED,
        )
        .order_by(ServiceRequest.created_at.desc())
        .with_for_update()
    )
    for request in candidates:
        last = session.scalar(
            select(func.max(Message.created_at)).where(Message.id.in_(request.message_ids))
        )
        if last is not None and message.created_at - last <= timedelta(seconds=window_seconds):
            return request
    return None


def process_inbound_message(
    session: Session, message_id: uuid.UUID, *, group_window_seconds: int = 20
) -> ServiceRequest | None:
    """Idempotent: at most one request per message, even if the job runs twice.

    Text messages of an authorized client within the window join the open ``received`` request.
    """
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"inbound:{message_id}"}
    )
    message = session.get(Message, message_id)
    if message is None:
        logger.warning("inbound job: message %s not found", message_id)
        return None
    if has_request(session, message.id):
        return session.scalar(
            select(ServiceRequest).where(ServiceRequest.message_ids.contains([message.id]))
        )

    conversation = session.get(Conversation, message.conversation_id)
    if conversation is None:  # pragma: no cover - FK guarantees it
        return None
    tenant_id = message.tenant_id
    phone = sender_phone(message, conversation)
    masked = mask_phone(phone)
    record(session, tenant_id=tenant_id, actor="system", acao="message_received",
           entidade="messages", entidade_id=message.id,
           detalhes={"tipo": message.tipo, "telefone": masked})  # fmt: skip

    contact, client = _find_contact(session, tenant_id, phone)
    status, intent, notes = _decide(message, contact, client)
    if client is not None:
        conversation.client_id = client.id

    if status == RECEIVED and client is not None:
        open_request = _open_request_to_extend(session, message, client.id, group_window_seconds)
        if open_request is not None:
            open_request.message_ids = [*open_request.message_ids, message.id]
            session.flush()
            record(session, tenant_id=tenant_id, actor="system", acao="request_extended",
                   entidade="service_requests", entidade_id=open_request.id,
                   detalhes={"telefone": masked, "message_id": str(message.id)})  # fmt: skip
            return open_request

    request = ServiceRequest(
        tenant_id=tenant_id,
        client_id=client.id if client else None,
        message_ids=[message.id],
        intent=intent,
        status=status,
        review_notes=notes,
        missing_fields=[],
    )
    session.add(request)
    session.flush()
    record(session, tenant_id=tenant_id, actor="system", acao="request_created",
           entidade="service_requests", entidade_id=request.id,
           detalhes={"status": status, "intent": intent, "telefone": masked,
                     "message_id": str(message.id)})  # fmt: skip
    return request
