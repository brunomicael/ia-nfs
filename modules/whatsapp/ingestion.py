"""Persist inbound messages and delivery statuses (no business decisions here)."""

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.audit import record
from database.models import Conversation, Message, ServiceRequest
from modules.clients.phone import phone_variants
from modules.whatsapp.parser import InboundMessage, StatusEvent

logger = logging.getLogger(__name__)
STATUS_ORDER = {"sent": 1, "delivered": 2, "read": 3}


def mask_phone(phone: str) -> str:
    return f"***{phone[-4:]}"


def get_or_create_conversation(session: Session, tenant_id: uuid.UUID, phone: str) -> Conversation:
    conversation = session.scalar(
        select(Conversation).where(
            Conversation.tenant_id == tenant_id,
            Conversation.telefone.in_(phone_variants(phone)),
        )
    )
    if conversation is None:
        conversation = Conversation(tenant_id=tenant_id, telefone=phone)
        session.add(conversation)
        session.flush()
    return conversation


def record_inbound(
    session: Session, tenant_id: uuid.UUID, msg: InboundMessage
) -> tuple[Message, bool]:
    """Store the message once. Returns ``(message, created)``; ``created`` is False if duplicate."""
    existing = session.scalar(select(Message).where(Message.wa_message_id == msg.wa_message_id))
    if existing is not None:
        return existing, False

    conversation = get_or_create_conversation(session, tenant_id, msg.from_phone)
    conversation.ultima_mensagem_em = msg.timestamp or datetime.now(UTC)
    message = Message(
        tenant_id=tenant_id,
        conversation_id=conversation.id,
        wa_message_id=msg.wa_message_id,
        direcao="in",
        tipo=msg.type,
        conteudo=msg.text,
        payload_bruto=msg.raw,
    )
    try:
        with session.begin_nested():  # a concurrent delivery may win the insert
            session.add(message)
    except IntegrityError:
        existing = session.scalar(select(Message).where(Message.wa_message_id == msg.wa_message_id))
        if existing is None:  # pragma: no cover - the unique violation implies it exists
            raise
        return existing, False
    return message, True


def has_request(session: Session, message_id: uuid.UUID) -> bool:
    found = session.scalar(
        select(ServiceRequest.id).where(ServiceRequest.message_ids.contains([message_id]))
    )
    return found is not None


def apply_status(session: Session, event: StatusEvent) -> bool:
    """Advance the delivery status of an outbound message; never regress. False if ignored."""
    message = session.scalar(
        select(Message).where(
            Message.wa_message_id == event.wa_message_id, Message.direcao == "out"
        )
    )
    if message is None:
        logger.info("status %s for unknown message %s ignored", event.status, event.wa_message_id)
        return False
    current = message.delivery_status
    if event.status == "failed":
        allowed = current != "read"
    else:
        allowed = current is None or STATUS_ORDER.get(current, 0) < STATUS_ORDER[event.status]
    if not allowed:
        return False
    message.delivery_status = event.status
    message.delivery_status_at = event.timestamp or datetime.now(UTC)
    record(session, tenant_id=message.tenant_id, actor="system", acao="delivery_status",
           entidade="messages", entidade_id=message.id,
           detalhes={"status": event.status, "de": current})  # fmt: skip
    return True
