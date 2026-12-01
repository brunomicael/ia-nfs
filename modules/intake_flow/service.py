"""Guided intake: greeting → menu → one question per field → a request ready for review.

This module decides; it never talks to WhatsApp. The worker injects ``send`` (a partial of
``modules.delivery.automatic.send_automatic``), so every automatic text still goes through the
fenced path. With the switches off, or for anyone who is not an authorized contact of an active
client, ``handle_inbound`` simply delegates to the regular intake and nothing changes.

Only the invoice flow is guided today. Every other option answers with a fixed acknowledgement and
sends the request to the manager as ``needs_human``. Fiscal data (service code, NBS, rate,
retention) always comes from the invoice profile the client picked from his own list.
"""

import logging
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from core.ai.tools import ToolRouter
from core.audit import record
from core.config import Settings
from core.workflow.machine import transition
from core.workflow.states import AWAITING_REVIEW, NEEDS_HUMAN, PROCESSING, RECEIVED
from database.models import (
    AuditLog,
    Client,
    ClientContact,
    Conversation,
    ConversationFlow,
    InvoiceProfile,
    Message,
    ServiceRequest,
)
from modules.delivery.automatic import AutoResult
from modules.intake_flow.catalog import OPTIONS, MenuOption, option_by_number
from modules.intake_flow.greeting import is_greeting
from modules.intake_flow.settings import auto_replies_active
from modules.intake_flow.validators import (
    is_skip,
    parse_choice,
    parse_competencia,
    parse_nome,
    parse_tomador_documento,
    parse_valor,
)
from modules.requests.intake import _find_contact, sender_phone
from modules.requests.intake import process_inbound_message as regular_intake
from modules.whatsapp.ingestion import has_request, mask_phone

logger = logging.getLogger(__name__)

FLOW_TTL = timedelta(minutes=30)
MAX_REPEATS = 2
SP = ZoneInfo("America/Sao_Paulo")
INVOICE = "emitir_nota_fiscal"
FIELD_ORDER = ("valor", "servico", "tomador_documento", "tomador_nome", "competencia")


class Sender(Protocol):
    def __call__(
        self,
        session: Session,
        conversation: Conversation,
        client: Client,
        contact: ClientContact,
        *,
        to: str,
        kind: str,
        key: str,
        params: dict[str, object] | None = None,
        now: datetime | None = None,
    ) -> AutoResult: ...


class _Ctx:
    """Everything one inbound message needs, resolved once."""

    def __init__(
        self,
        session: Session,
        message: Message,
        conversation: Conversation,
        client: Client,
        contact: ClientContact,
        send: Sender,
        now: datetime,
    ) -> None:
        self.session, self.message, self.conversation = session, message, conversation
        self.client, self.contact, self.send, self.now = client, contact, send, now
        self.to = sender_phone(message, conversation)
        self.tenant_id = message.tenant_id

    def say(self, kind: str, key: str, params: dict[str, object] | None = None) -> AutoResult:
        return self.send(self.session, self.conversation, self.client, self.contact,
                         to=self.to, kind=kind, key=key, params=params, now=self.now)  # fmt: skip

    def audit(self, acao: str, **details: object) -> None:
        record(self.session, tenant_id=self.tenant_id, actor="system", acao=acao,
               entidade="conversations", entidade_id=self.conversation.id,
               detalhes={"message_id": str(self.message.id), **details})  # fmt: skip


# ---- helpers --------------------------------------------------------------------------------


def _handled(session: Session, message_id: uuid.UUID) -> bool:
    return (
        session.scalar(
            select(AuditLog.id).where(
                AuditLog.acao == "auto_inbound_handled",
                AuditLog.detalhes["message_id"].astext == str(message_id),
            )
        )
        is not None
    )


def _active_flow(ctx: _Ctx) -> ConversationFlow | None:
    flow = ctx.session.scalar(
        select(ConversationFlow)
        .where(
            ConversationFlow.conversation_id == ctx.conversation.id,
            ConversationFlow.situacao == "ativo",
        )
        .with_for_update()
    )
    if flow is not None and flow.expira_em <= ctx.now:
        flow.situacao = "expirado"  # silent: nothing is sent on expiry
        ctx.session.flush()
        ctx.audit("auto_flow_expired", intencao=flow.intencao, etapa=flow.etapa)
        return None
    return flow


def _close(ctx: _Ctx, flow: ConversationFlow, situacao: str, **details: object) -> None:
    flow.situacao = situacao
    ctx.session.flush()
    ctx.audit(f"auto_flow_{'completed' if situacao == 'concluido' else 'cancelled'}",
              intencao=flow.intencao, etapa=flow.etapa, **details)  # fmt: skip


def _start_flow(ctx: _Ctx) -> ConversationFlow:
    flow = ConversationFlow(
        tenant_id=ctx.tenant_id, conversation_id=ctx.conversation.id, client_id=ctx.client.id,
        etapa="escolha", coletado={"message_ids": []}, expira_em=ctx.now + FLOW_TTL,
    )  # fmt: skip
    ctx.session.add(flow)
    ctx.session.flush()
    ctx.audit("auto_flow_started")
    return flow


def _touch(ctx: _Ctx, flow: ConversationFlow) -> None:
    flow.expira_em = ctx.now + FLOW_TTL
    ids = list(flow.coletado.get("message_ids", []))
    if str(ctx.message.id) not in ids:
        ids.append(str(ctx.message.id))
    flow.coletado = {**flow.coletado, "message_ids": ids}
    ctx.session.flush()


def _consumed(ctx: _Ctx, what: str) -> None:
    ctx.audit("auto_inbound_handled", tratamento=what, telefone=mask_phone(ctx.to))


def _new_request(
    ctx: _Ctx, *, intent: str | None, status: str, notes: str, message_ids: list[uuid.UUID],
    extracted: dict[str, Any] | None = None,
) -> ServiceRequest:  # fmt: skip
    request = ServiceRequest(
        tenant_id=ctx.tenant_id, client_id=ctx.client.id, message_ids=message_ids, intent=intent,
        status=status, review_notes=notes, extracted=extracted, missing_fields=[],
    )  # fmt: skip
    ctx.session.add(request)
    ctx.session.flush()
    record(ctx.session, tenant_id=ctx.tenant_id, actor="system", acao="request_created",
           entidade="service_requests", entidade_id=request.id,
           detalhes={"status": status, "intent": intent, "telefone": mask_phone(ctx.to),
                     "message_id": str(ctx.message.id), "origem": "menu"})  # fmt: skip
    return request


def _flow_messages(ctx: _Ctx, flow: ConversationFlow | None) -> list[uuid.UUID]:
    ids = [uuid.UUID(i) for i in (flow.coletado.get("message_ids", []) if flow else [])]
    return [*ids, ctx.message.id] if ctx.message.id not in ids else ids


def _escalate(
    ctx: _Ctx, flow: ConversationFlow | None, notes: str, intent: str | None
) -> ServiceRequest:
    """Stop automatic talk with this conversation and hand it to the manager."""
    if flow is not None:
        _close(ctx, flow, "cancelado", motivo=notes)
    return _new_request(ctx, intent=intent, status=NEEDS_HUMAN, notes=notes,
                        message_ids=_flow_messages(ctx, flow))  # fmt: skip


def _profiles(ctx: _Ctx) -> list[InvoiceProfile]:
    return list(
        ctx.session.scalars(
            select(InvoiceProfile)
            .where(
                InvoiceProfile.tenant_id == ctx.tenant_id,
                InvoiceProfile.client_id == ctx.client.id,
                InvoiceProfile.ativo.is_(True),
            )
            .order_by(InvoiceProfile.nome)
        )
    )


# ---- menu and choice --------------------------------------------------------------------------


def _offer_menu(ctx: _Ctx) -> ServiceRequest | None | bool:
    """Send the menu. Returns True when consumed, False when refused (caller delegates)."""
    result = ctx.say("menu", "principal", {"nome": ctx.contact.nome})
    if result.over_limit:
        return _escalate(ctx, None, "Limite de mensagens automáticas atingido", None)
    if result.outcome != "sent":
        return False
    _start_flow(ctx)
    _consumed(ctx, "menu")
    return True


def _choose(ctx: _Ctx, flow: ConversationFlow, option: MenuOption) -> ServiceRequest | None:
    _touch(ctx, flow)
    flow.intencao = option.intencao
    if option.tratamento == "contador":
        flow.etapa = "concluido"
        request = _new_request(
            ctx, intent=option.intencao, status=NEEDS_HUMAN,
            notes=f"Escolhido no menu: {option.rotulo} (atendimento pelo contador)",
            message_ids=_flow_messages(ctx, flow),
        )  # fmt: skip
        _close(ctx, flow, "concluido", request_id=str(request.id))
        ctx.say("confirmacao_registro", "contador")
        _consumed(ctx, "contador")
        return request
    if option.intencao == INVOICE and not _profiles(ctx):
        request = _escalate(ctx, flow, "Cliente sem perfil de nota ativo cadastrado", INVOICE)
        ctx.say("confirmacao_registro", "contador")
        _consumed(ctx, "sem_perfil")
        return request
    flow.etapa = FIELD_ORDER[0]
    flow.tentativas = 0
    ctx.session.flush()
    result = ctx.say("coleta", "valor")
    if result.over_limit:
        return _escalate(ctx, flow, "Limite de mensagens automáticas atingido", INVOICE)
    _consumed(ctx, "escolha")
    return None


def _menu_stage(ctx: _Ctx, flow: ConversationFlow, body: str) -> ServiceRequest | None | bool:
    """The client is looking at the menu. False = not an answer: let the regular intake run."""
    number = parse_choice(body, len(OPTIONS))
    option = option_by_number(number) if number else None
    if option is not None:
        return _choose(ctx, flow, option)
    if not flow.lembrete_enviado:
        flow.lembrete_enviado = True
        _touch(ctx, flow)
        result = ctx.say("menu", "lembrete")
        if result.over_limit:
            return _escalate(ctx, flow, "Limite de mensagens automáticas atingido", None)
        _consumed(ctx, "lembrete")
        return True
    _close(ctx, flow, "cancelado", motivo="resposta fora do menu")
    return False  # second off-menu answer: the regular analysis takes it from here


# ---- invoice questions ---------------------------------------------------------------------------


def _next_field(flow: ConversationFlow) -> str | None:
    data = flow.coletado
    for name in FIELD_ORDER:
        if name == "tomador_nome" and not data.get("tomador_documento"):
            continue
        if name not in data and f"{name}_pulado" not in data:
            return name
    return None


def _accept(ctx: _Ctx, flow: ConversationFlow, field: str, body: str) -> bool:
    """Validate and store one answer. False = invalid."""
    data = dict(flow.coletado)
    today = ctx.now.astimezone(SP).date()
    if field == "valor":
        value = parse_valor(body)
        if value is None:
            return False
        data["valor"] = str(value)
    elif field == "servico":
        profiles = _profiles(ctx)
        number = parse_choice(body, len(profiles))
        if number is None:
            return False
        data["servico"] = str(profiles[number - 1].id)
    elif field == "tomador_documento":
        if is_skip(body):
            data["tomador_documento_pulado"] = True
        else:
            tomador = parse_tomador_documento(body)
            if tomador is None:
                return False
            data["tomador_documento"] = {"tipo": tomador.tipo, "numero": tomador.documento}
    elif field == "tomador_nome":
        name = parse_nome(body)
        if name is None:
            return False
        data["tomador_nome"] = name
    else:  # competencia
        if is_skip(body):
            data["competencia_pulado"] = True
        else:
            competence = parse_competencia(body, today)
            if competence is None:
                return False
            data["competencia"] = competence.isoformat()
    flow.coletado = data
    return True


def _complete_invoice(ctx: _Ctx, flow: ConversationFlow) -> ServiceRequest:
    data = flow.coletado
    profile = ctx.session.get(InvoiceProfile, uuid.UUID(data["servico"]))
    if profile is None or profile.client_id != ctx.client.id:  # never invent data
        return _escalate(ctx, flow, "Perfil de nota indisponível", INVOICE)
    valor = Decimal(data["valor"])
    today = ctx.now.astimezone(SP).date()
    competence = (
        date.fromisoformat(data["competencia"]) if "competencia" in data else today.replace(day=1)
    )
    documento = data.get("tomador_documento") or {}
    tomador: dict[str, Any] = {
        "nome": data.get("tomador_nome"), "documento": documento.get("numero"),
        "tipo": documento.get("tipo"),
    }  # fmt: skip
    extracted = {
        "origem": "menu_guiado", "profile_id": str(profile.id), "valor": str(valor),
        "tomador": {"nome": tomador["nome"], "tipo": tomador["tipo"]},
        "competencia": competence.isoformat(),
    }  # fmt: skip
    request = _new_request(
        ctx, intent=INVOICE, status=RECEIVED, notes="", extracted=extracted,
        message_ids=_flow_messages(ctx, flow),
    )  # fmt: skip
    transition(ctx.session, request, PROCESSING, actor="system", reason="pedido guiado pelo menu")
    ToolRouter(ctx.session, ctx.tenant_id).call(
        "prepare_nfse_draft", request_id=request.id, profile_id=profile.id, valor=valor,
        descricao=profile.descricao_padrao, tomador=tomador, competencia=competence,
    )  # fmt: skip
    request.review_notes = (
        f"Pedido guiado pelo menu: NFS-e de R$ {valor:.2f} — {profile.nome}. "
        "Dados informados pelo próprio cliente; código, NBS e alíquota vêm do perfil."
    )
    transition(ctx.session, request, AWAITING_REVIEW, actor="system",
               reason=request.review_notes)  # fmt: skip
    _close(ctx, flow, "concluido", request_id=str(request.id))
    ctx.say("confirmacao_registro", "emissao")
    _consumed(ctx, "coleta_concluida")
    return request


def _ask(ctx: _Ctx, field: str, *, repeat: bool) -> AutoResult:
    key = f"{field}.repetir" if repeat else field
    params: dict[str, object] | None = None
    if field == "servico":
        params = {"servicos": [p.nome for p in _profiles(ctx)]}
    return ctx.say("coleta", key, params)


def _field_stage(ctx: _Ctx, flow: ConversationFlow, body: str) -> ServiceRequest | None | bool:
    field = flow.etapa
    _touch(ctx, flow)
    if _accept(ctx, flow, field, body):
        flow.tentativas = 0
        upcoming = _next_field(flow)
        if upcoming is None:
            return _complete_invoice(ctx, flow)
        flow.etapa = upcoming
        ctx.session.flush()
        result = _ask(ctx, upcoming, repeat=False)
        if result.over_limit:
            return _escalate(ctx, flow, "Limite de mensagens automáticas atingido", INVOICE)
        _consumed(ctx, "resposta")
        return None
    flow.tentativas += 1
    ctx.session.flush()
    if flow.tentativas > MAX_REPEATS:
        request = _escalate(
            ctx, flow, f"Coleta guiada interrompida: o campo “{field}” seguiu inválido "
            f"após {MAX_REPEATS} repetições", INVOICE,
        )  # fmt: skip
        _consumed(ctx, "tentativas_esgotadas")
        return request
    result = _ask(ctx, field, repeat=True)
    if result.over_limit:
        return _escalate(ctx, flow, "Limite de mensagens automáticas atingido", INVOICE)
    _consumed(ctx, "repergunta")
    return None


# ---- entry point -----------------------------------------------------------------------------


def handle_inbound(
    session: Session,
    message_id: uuid.UUID,
    *,
    group_window_seconds: int,
    settings: Settings,
    send: Sender,
    now: datetime | None = None,
) -> ServiceRequest | None:
    """Same contract as ``process_inbound_message``; may consume the message into a guided flow."""
    now = now or datetime.now(UTC)

    def regular() -> ServiceRequest | None:
        return regular_intake(session, message_id, group_window_seconds=group_window_seconds)

    message = session.get(Message, message_id)
    if message is None or has_request(session, message_id) or _handled(session, message_id):
        return regular()
    if not auto_replies_active(session, message.tenant_id, settings):
        return regular()
    conversation = session.get(Conversation, message.conversation_id)
    if (
        conversation is None
        or message.direcao != "in"
        or message.tipo not in ("text", "interactive")
    ):
        return regular()
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"flow:{conversation.id}"}
    )
    contact, client = _find_contact(session, message.tenant_id, sender_phone(message, conversation))
    if contact is None or client is None:
        return regular()
    if client.situacao != "ativo" or not contact.autorizado_a_solicitar:
        return regular()
    conversation.client_id = client.id

    ctx = _Ctx(session, message, conversation, client, contact, send, now)
    body = (message.conteudo or "").strip()
    flow = _active_flow(ctx)
    outcome: ServiceRequest | None | bool
    if flow is not None:
        outcome = (
            _menu_stage(ctx, flow, body)
            if flow.etapa == "escolha"
            else _field_stage(ctx, flow, body)
        )
    elif message.tipo == "text" and is_greeting(body):
        outcome = _offer_menu(ctx)
    else:
        outcome = False
    if outcome is False:
        return regular()
    return outcome if isinstance(outcome, ServiceRequest) else None
