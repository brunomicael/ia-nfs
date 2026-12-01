"""``send_automatic``: the ONLY automatic path to a client (CLAUDE.md rule 1 exception).

Unlike ``send_to_client`` it needs no manager approval, so it is fenced instead of trusted:
- the kind is one of three (menu, coleta, confirmacao_registro) and the text is resolved inside
  the closed catalog, so callers can never pass free text, a value, a document or fiscal data;
- it only sends plain text through ``send_text`` (never a document or a template);
- both switches must be on, the client must be active and the contact authorized, and the 24 h
  window must be open (it only ever answers an inbound message);
- one menu per conversation per 6 h and 10 automatic messages per conversation per hour.
Every refusal is audited; sent messages are audited without their text (kind and catalog version).
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.audit import record
from core.config import Settings
from database.models import AuditLog, Client, ClientContact, Conversation, Message
from modules.delivery.service import last_inbound_at, window_open
from modules.intake_flow.catalog import AUTO_KINDS, CATALOG_VERSION, CatalogError, render
from modules.intake_flow.settings import auto_replies_active
from modules.whatsapp.client import (
    WhatsAppClient,
    WhatsAppRejectedError,
    WhatsAppUnavailableError,
)

MENU_INTERVAL = timedelta(hours=6)
HOURLY_LIMIT = 10
HOUR = timedelta(hours=1)

Outcome = Literal["sent", "refused", "failed"]


@dataclass(frozen=True)
class AutoResult:
    outcome: Outcome
    reason: str | None = None  # machine-readable refusal/failure reason
    message_id: uuid.UUID | None = None
    wa_message_id: str | None = None

    @property
    def over_limit(self) -> bool:
        return self.reason == "limite_horario"


def _recent(session: Session, conversation: Conversation, since: datetime) -> list[AuditLog]:
    return list(
        session.scalars(
            select(AuditLog).where(
                AuditLog.tenant_id == conversation.tenant_id,
                AuditLog.entidade == "conversations",
                AuditLog.entidade_id == str(conversation.id),
                AuditLog.acao == "auto_message_sent",
                AuditLog.created_at >= since,
            )
        )
    )


def _audit(
    session: Session, conversation: Conversation, acao: str, resultado: str, **details: object
) -> None:
    detalhes = {"versao_catalogo": CATALOG_VERSION, **details}
    record(session, tenant_id=conversation.tenant_id, actor="system", acao=acao,
           entidade="conversations", entidade_id=conversation.id, detalhes=detalhes,
           resultado=resultado)  # fmt: skip


def _refuse(
    session: Session, conversation: Conversation, kind: str, key: str, reason: str
) -> AutoResult:
    _audit(session, conversation, "auto_message_refused", "refused", kind=kind, chave=key,
           motivo=reason)  # fmt: skip
    return AutoResult("refused", reason)


def send_automatic(
    session: Session,
    conversation: Conversation,
    client: Client,
    contact: ClientContact,
    *,
    to: str,
    kind: str,
    key: str,
    params: dict[str, object] | None = None,
    wa: WhatsAppClient,
    settings: Settings,
    now: datetime | None = None,
) -> AutoResult:
    """Send one catalog text to the contact that just wrote. Never raises for a refusal."""
    now = now or datetime.now(UTC)
    if kind not in AUTO_KINDS:
        return _refuse(session, conversation, kind, key, "tipo_fora_da_lista")
    try:
        text = render(kind, key, params)
    except CatalogError:
        return _refuse(session, conversation, kind, key, "texto_fora_do_catalogo")
    if not auto_replies_active(session, conversation.tenant_id, settings):
        return _refuse(session, conversation, kind, key, "envio_automatico_desligado")
    if client.situacao != "ativo" or not contact.autorizado_a_solicitar:
        return _refuse(session, conversation, kind, key, "contato_sem_permissao")
    if not window_open(last_inbound_at(session, conversation), now):
        return _refuse(session, conversation, kind, key, "janela_24h_fechada")

    recent_hour = _recent(session, conversation, now - HOUR)
    if len(recent_hour) >= HOURLY_LIMIT:
        return _refuse(session, conversation, kind, key, "limite_horario")
    if kind == "menu" and key == "principal":
        sent = _recent(session, conversation, now - MENU_INTERVAL)
        if any((e.detalhes or {}).get("chave") == "principal" for e in sent):
            return _refuse(session, conversation, kind, key, "menu_recente")

    try:
        wa_id = wa.send_text(to, text)
    except (WhatsAppUnavailableError, WhatsAppRejectedError) as exc:
        detail = exc.motivo if isinstance(exc, WhatsAppUnavailableError) else exc.mensagem
        _audit(session, conversation, "auto_message_failed", "error", kind=kind, chave=key,
               erro=detail[:300])  # fmt: skip
        return AutoResult("failed", "falha_no_envio")  # never retried: no duplicate message

    message = Message(
        tenant_id=conversation.tenant_id, conversation_id=conversation.id, wa_message_id=wa_id,
        direcao="out", tipo="text", conteudo=text, delivery_status="sent", delivery_status_at=now,
    )  # fmt: skip
    session.add(message)
    session.flush()
    _audit(session, conversation, "auto_message_sent", "ok", kind=kind, chave=key,
           message_id=str(message.id), wa_message_id=wa_id, caracteres=len(text))  # fmt: skip
    return AutoResult("sent", message_id=message.id, wa_message_id=wa_id)


__all__ = ["HOURLY_LIMIT", "MENU_INTERVAL", "AutoResult", "send_automatic"]
