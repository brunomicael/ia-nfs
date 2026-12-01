"""Review queue and manager actions (approve / reject / cancel).

The only action that reaches the client is ``send_message`` (manager only), and it goes through
``modules.delivery.service.send_to_client`` with a fresh, single-use ``approve_send`` approval.
"""

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from core.audit import record
from core.workflow.machine import allowed_targets, transition
from core.workflow.states import (
    ALL_STATES,
    APPROVED_EMISSION,
    AWAITING_INFO,
    AWAITING_REVIEW,
    BLOCKED_CREDENTIALING,
    CANCELLED,
    EDITABLE_DRAFT_STATES,
    FINAL,
    ISSUED,
    NEEDS_HUMAN,
    READY_TO_SEND,
    REJECTED,
)
from database.models import (
    Approval,
    AuditLog,
    Client,
    Document,
    InvoiceProfile,
    LlmCall,
    Message,
    NfseDraft,
    NfseEmission,
    ServiceRequest,
    TaxCalculation,
    User,
)
from modules.delivery.service import (
    DeliveryRefusedError,
    Kind,
    SendResult,
    build_send_snapshot,
    last_inbound_at,
    latest_pdf,
    origin_conversation,
    send_to_client,
    window_open,
)
from modules.documents.storage import DocumentStorage
from modules.whatsapp.client import WhatsAppClient
from modules.whatsapp.queue import EnqueueError, JobQueue

ALL_STATUSES = "all"


class RequestNotFoundError(Exception):
    pass


class ApprovalBlockedError(Exception):
    """The approval preconditions are not met (message is shown to the manager)."""


class ReasonRequiredError(Exception):
    pass


# ---- pure helpers --------------------------------------------------------------------------


def can_approve(status: str, draft: NfseDraft | None) -> tuple[bool, str | None]:
    """Approval needs a request under review and a draft with a present, error-free DPS."""
    if status != AWAITING_REVIEW:
        return False, "A solicitação não está aguardando revisão"
    if draft is None:
        return False, "Não há rascunho de nota para aprovar"
    if not draft.dps_xml:
        return False, "DPS ainda não gerada: a aprovação só é possível com DPS válida"
    if draft.validation_errors:
        return False, "DPS com erros de validação: " + "; ".join(draft.validation_errors)
    return True, None


_QUESTIONS = {
    "amount": "qual é o valor da nota fiscal",
    "tomador.documento": "qual é o CPF ou CNPJ do tomador",
    "tomador.nome": "qual é o nome do tomador",
    "descricao": "qual é a descrição do serviço",
    "competence": "qual é o mês de competência",
}


def suggest_question(missing_fields: list[str]) -> str:
    """A draft question for the manager to edit and (in step 9) send. Never sent from here."""
    items = [_QUESTIONS.get(f, f"informe: {f}") for f in missing_fields] or [
        "pode detalhar o que precisa"
    ]
    if len(items) == 1:
        return f"Olá! Para emitir a sua nota fiscal, preciso saber: {items[0]}?"
    listed = "; ".join(f"{i}) {text}" for i, text in enumerate(items, start=1))
    return f"Olá! Para emitir a sua nota fiscal, preciso de algumas informações: {listed}."


def build_snapshot(draft: NfseDraft) -> dict[str, Any]:
    """Exactly what an approval covers: amount, profile, taker and the DPS hash."""
    dps_hash = hashlib.sha256((draft.dps_xml or "").encode()).hexdigest()
    return {
        "valor": str(draft.valor),
        "profile_id": str(draft.profile_id) if draft.profile_id else None,
        "tomador": draft.tomador,
        "dps_sha256": dps_hash,
        "draft_versao": draft.versao,
    }


def approval_still_valid(approval: Approval, draft: NfseDraft | None) -> bool:
    """False as soon as the draft differs from what was approved."""
    return (
        draft is not None
        and approval.acao == "approve_emission"
        and approval.payload_snapshot == build_snapshot(draft)
    )


# ---- queue ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class QueueItem:
    id: uuid.UUID
    status: str
    client_name: str | None
    intent: str | None
    confidence: float | None
    summary: str | None
    created_at: datetime
    message_count: int


def list_queue(
    session: Session,
    user: User,
    *,
    status: str | None = None,
    client_id: uuid.UUID | None = None,
) -> list[QueueItem]:
    """Oldest first. Default: every non-final state; ``status="all"`` shows everything."""
    stmt = (
        select(ServiceRequest, Client.razao_social)
        .join(Client, Client.id == ServiceRequest.client_id, isouter=True)
        .where(ServiceRequest.tenant_id == user.tenant_id)
        .order_by(ServiceRequest.created_at.asc(), ServiceRequest.id.asc())
    )
    if status in (None, ""):
        stmt = stmt.where(ServiceRequest.status.notin_(FINAL))
    elif status != ALL_STATUSES:
        stmt = stmt.where(ServiceRequest.status == status)
    if client_id is not None:
        stmt = stmt.where(ServiceRequest.client_id == client_id)
    return [
        QueueItem(
            id=r.id, status=r.status, client_name=name, intent=r.intent,
            confidence=float(r.confidence) if r.confidence is not None else None,
            summary=r.review_notes, created_at=r.created_at, message_count=len(r.message_ids),
        )
        for r, name in session.execute(stmt)
    ]  # fmt: skip


def known_statuses() -> list[str]:
    return sorted(ALL_STATES)


# ---- detail --------------------------------------------------------------------------------


@dataclass(frozen=True)
class TimelineItem:
    at: datetime
    actor: str
    text: str
    ok: bool = True


@dataclass(frozen=True)
class ApprovalCheck:
    allowed: bool
    reason: str | None


@dataclass(frozen=True)
class DanfseStatus:
    situacao: str  # "gerado" | "erro" | "pendente"
    motivo: str | None = None
    document: Document | None = None


@dataclass(frozen=True)
class RtcPreview:
    """The CBS/IBS preview shown to the manager (informational only)."""

    calculation: TaxCalculation | None
    outdated: bool  # belongs to an older draft version
    not_applicable: bool  # client outside the Simples Nacional
    item: dict[str, Any] | None = None  # first (only) item of an NFS-e operation
    total: dict[str, Any] | None = None


def rtc_preview(
    session: Session, request: ServiceRequest, draft: NfseDraft | None, client: Client | None
) -> RtcPreview | None:
    """Latest preview of the current draft version, else the latest one marked as outdated."""
    if draft is None or not draft.dps_xml:
        return None
    rows = list(
        session.scalars(
            select(TaxCalculation)
            .where(TaxCalculation.request_id == request.id,
                   TaxCalculation.tenant_id == request.tenant_id)
            .order_by(TaxCalculation.created_at.desc(), TaxCalculation.id.desc())
        )
    )  # fmt: skip
    current = [r for r in rows if r.draft_versao == draft.versao]
    chosen = current[0] if current else (rows[0] if rows else None)
    not_applicable = client is not None and client.regime_tributario not in ("simples_nacional",
                                                                              "mei")  # fmt: skip
    item = total = None
    if chosen is not None and chosen.status == "ok":
        objetos = (chosen.response_payload or {}).get("objetos") or []
        item = objetos[0] if objetos else None
        total = (chosen.response_payload or {}).get("total")
    return RtcPreview(chosen, bool(chosen) and not current, not_applicable, item, total)


@dataclass(frozen=True)
class DeliveryInfo:
    """The "send to client" block: what would be sent, the 24 h window and what was sent."""

    kind: Kind | None  # None: nothing can be sent in this state
    default_text: str
    window_open: bool | None  # None: no origin conversation
    last_inbound_at: datetime | None
    pdf: Document | None
    sent: list[Message]  # outbound messages of this request (oldest first)


DOCUMENT_TEXT = (
    "Olá! Segue a NFS-e referente ao serviço solicitado. Qualquer dúvida, é só nos avisar."
)


def send_kind(status: str) -> Kind | None:
    if status == READY_TO_SEND:
        return "document"
    if status == AWAITING_INFO:
        return "question"
    return None


def delivery_info(session: Session, request: ServiceRequest) -> DeliveryInfo | None:
    kind = send_kind(request.status)
    ids = [
        uuid.UUID(str((a.detalhes or {})["message_id"]))
        for a in session.scalars(
            select(AuditLog).where(
                AuditLog.tenant_id == request.tenant_id,
                AuditLog.entidade == "service_requests",
                AuditLog.entidade_id == str(request.id),
                AuditLog.acao.in_(("delivery_sent", "delivery_failed")),
            )
        )
        if (a.detalhes or {}).get("message_id")
    ]
    sent = (
        list(
            session.scalars(select(Message).where(Message.id.in_(ids)).order_by(Message.created_at))
        )
        if ids
        else []
    )
    if kind is None and not sent:
        return None
    origin = origin_conversation(session, request)
    last = last_inbound_at(session, origin[0]) if origin else None
    text = suggest_question(request.missing_fields) if kind == "question" else DOCUMENT_TEXT
    return DeliveryInfo(
        kind=kind,
        default_text=text,
        window_open=window_open(last, datetime.now(UTC)) if origin else None,
        last_inbound_at=last,
        pdf=latest_pdf(session, request) if kind == "document" else None,
        sent=sent,
    )


@dataclass
class RequestDetail:
    request: ServiceRequest
    client: Client | None
    messages: list[Message]
    profile: InvoiceProfile | None
    draft: NfseDraft | None
    alerts: list[str]
    timeline: list[TimelineItem]
    approve: ApprovalCheck
    can_reject: bool
    can_cancel: bool
    suggested_question: str | None
    versions: list[NfseDraft] = field(default_factory=list)
    editable: bool = False
    profiles: list[InvoiceProfile] = field(default_factory=list)
    extracted: dict[str, Any] = field(default_factory=dict)
    emission: NfseEmission | None = None
    documents: list[Document] = field(default_factory=list)
    can_retry_emission: bool = False
    danfse: DanfseStatus | None = None
    can_retry_danfse: bool = False
    rtc: RtcPreview | None = None
    can_request_rtc: bool = False
    delivery: "DeliveryInfo | None" = None


# Outcome events of a DANFSe attempt (at most one per job transaction, so ordering ties within
# a transaction never matter). "started" is not an outcome and is left out on purpose.
DANFSE_OUTCOME_EVENTS = (
    "danfse_failed",
    "danfse_unavailable",
    "danfse_enqueue_failed",
    "danfse_retry_requested",
)


def danfse_status(
    session: Session, request: ServiceRequest, documents: list[Document]
) -> DanfseStatus | None:
    """Derived DANFSe situation of an ``issued``/``ready_to_send`` request (no extra table)."""
    if request.status not in (ISSUED, READY_TO_SEND):
        return None
    pdfs = [d for d in documents if d.tipo == "danfse_pdf"]
    if pdfs:
        return DanfseStatus("gerado", document=pdfs[-1])
    last = session.scalar(
        select(AuditLog)
        .where(
            AuditLog.tenant_id == request.tenant_id,
            AuditLog.entidade == "service_requests",
            AuditLog.entidade_id == str(request.id),
            AuditLog.acao.in_(DANFSE_OUTCOME_EVENTS),
            AuditLog.resultado != "refused",
        )
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(1)
    )
    if last is None or last.acao == "danfse_retry_requested":
        return DanfseStatus("pendente")
    details = last.detalhes or {}
    if last.acao == "danfse_unavailable":
        return DanfseStatus(
            "pendente", f"{details.get('motivo')}; nova tentativa automática agendada"
        )
    if last.acao == "danfse_enqueue_failed":
        return DanfseStatus("erro", "Fila indisponível: a geração do DANFSe não foi enfileirada")
    return DanfseStatus("erro", str(details.get("motivo") or "Falha na geração do DANFSe"))


def get_request(session: Session, user: User, request_id: uuid.UUID) -> ServiceRequest:
    request = session.scalar(
        select(ServiceRequest).where(
            ServiceRequest.id == request_id, ServiceRequest.tenant_id == user.tenant_id
        )
    )
    if request is None:
        raise RequestNotFoundError("Solicitação não encontrada")
    return request


def latest_draft(session: Session, request: ServiceRequest) -> NfseDraft | None:
    return session.scalar(
        select(NfseDraft)
        .where(NfseDraft.request_id == request.id, NfseDraft.tenant_id == request.tenant_id)
        .order_by(NfseDraft.versao.desc())
    )


def _actor_name(session: Session, actor: str, cache: dict[str, str]) -> str:
    if actor == "system":
        return "Sistema"
    if actor == "llm":
        return "IA"
    if actor not in cache:
        try:
            user = session.get(User, uuid.UUID(actor))
        except ValueError:
            user = None
        cache[actor] = user.nome if user else actor[:8]
    return cache[actor]


def _describe(entry: AuditLog) -> tuple[str, bool]:
    d = entry.detalhes or {}
    ok = entry.resultado in ("ok", None)
    match entry.acao:
        case "message_received":
            return f"Mensagem recebida ({d.get('tipo', 'texto')})", ok
        case "request_created":
            return f"Solicitação criada com status {d.get('status', '?')}", ok
        case "request_extended":
            return "Nova mensagem agrupada nesta solicitação", ok
        case "state_transition":
            note = f" — {d['motivo']}" if d.get("motivo") else ""
            if entry.resultado == "invalid_transition":
                return f"Transição recusada: {d.get('from')} → {d.get('to')}{note}", False
            return f"Status: {d.get('from')} → {d.get('to')}{note}", ok
        case "llm_call":
            tokens = int(d.get("input_tokens", 0)) + int(d.get("output_tokens", 0))
            return f"Chamada à IA ({d.get('modelo')}, {d.get('status')}, {tokens} tokens)", ok
        case "ai_decision":
            return f"Decisão da IA: {d.get('status')}", ok
        case "ai_flagged":
            return f"Encaminhada ao gestor: {d.get('motivo')}", ok
        case "approval_recorded":
            return f"Registro de {d.get('acao')}", ok
        case "nfse_emission_started":
            return f"Emissão iniciada (tentativa {d.get('tentativa')})", ok
        case "nfse_emission_authorized":
            return "NFS-e autorizada", ok
        case "nfse_emission_rejected":
            return (
                f"NFS-e rejeitada pela API ({', '.join(map(str, d.get('codigos') or []))})",
                False,
            )
        case "nfse_emission_blocked":
            return f"Emissão bloqueada: {d.get('motivo')}", False
        case "nfse_emission_unavailable":
            return f"API indisponível: {d.get('motivo')}; nova tentativa automática", False
        case "nfse_emission_error":
            return f"Erro na emissão: {d.get('motivo')}", False
        case "emission_retry_requested":
            return "Nova tentativa de emissão pedida", entry.resultado != "refused"
        case "emission_enqueue_failed":
            return "Fila indisponível: a emissão não foi enfileirada", False
        case "danfse_started":
            return "Geração do DANFSe iniciada", ok
        case "danfse_generated":
            return "DANFSe gerado", ok
        case "danfse_failed":
            return f"Falha na geração do DANFSe: {d.get('motivo')}", False
        case "danfse_unavailable":
            return f"Gerador de DANFSe indisponível: {d.get('motivo')}; nova tentativa", False
        case "danfse_enqueue_failed":
            return "Fila indisponível: a geração do DANFSe não foi enfileirada", False
        case "rtc_preview_recorded":
            labels = {"ok": "calculada", "erro": "com erro", "indisponivel": "indisponível"}
            status = labels.get(str(d.get("status")), str(d.get("status")))
            note = f": {d.get('motivo')}" if d.get("motivo") else ""
            return f"Prévia CBS/IBS {status} (versão {d.get('draft_versao')}){note}", ok
        case "rtc_preview_requested":
            return "Recálculo da prévia CBS/IBS pedido", entry.resultado != "refused"
        case "rtc_preview_enqueue_failed":
            return "Fila indisponível: a prévia CBS/IBS não foi enfileirada", False
        case "danfse_retry_requested":
            return "Nova geração do DANFSe pedida", entry.resultado != "refused"
        case "dps_built":
            state = "válida" if d.get("valida") else f"com {d.get('erros')} erro(s)"
            return f"DPS montada (versão {d.get('versao')}, {state})", ok
        case "auto_message_sent":
            what = {"menu": "Menu de opções", "coleta": "Pergunta de coleta",
                    "confirmacao_registro": "Confirmação de registro"}  # fmt: skip
            return f"{what.get(str(d.get('kind')), 'Mensagem')} enviado(a) automaticamente", ok
        case "auto_message_refused":
            return f"Mensagem automática não enviada: {d.get('motivo')}", False
        case "auto_flow_started":
            return "Menu aberto: o cliente escolhe uma opção", ok
        case "auto_flow_completed":
            return "Coleta guiada concluída", ok
        case "auto_flow_cancelled":
            return f"Coleta guiada encerrada: {d.get('motivo') or 'sem resposta válida'}", ok
        case "auto_flow_expired":
            return "Coleta guiada expirou sem resposta do cliente (nada foi enviado)", ok
        case "auto_inbound_handled":
            what = {"menu": "pediu o menu", "escolha": "escolheu uma opção",
                    "resposta": "respondeu à pergunta", "repergunta": "resposta inválida, repetida",
                    "lembrete": "resposta fora do menu", "contador": "escolheu opção do contador",
                    "coleta_concluida": "última resposta recebida",
                    "tentativas_esgotadas": "respostas inválidas esgotaram as tentativas",
                    "sem_perfil": "sem perfil de nota"}  # fmt: skip
            return f"Cliente {what.get(str(d.get('tratamento')), 'enviou mensagem')}", ok
        case "auto_message_failed":
            return f"Falha no envio automático: {d.get('erro')}", False
        case "delivery_sent":
            what = {"template": "Template", "document": "DANFSe", "text": "Mensagem"}
            return f"{what.get(str(d.get('tipo')), 'Mensagem')} enviado(a) ao cliente", ok
        case "delivery_failed":
            return f"Falha no envio ao cliente: {d.get('erro')}", False
        case "delivery_refused":
            return f"Envio ao cliente recusado: {d.get('motivo')}", False
        case _:
            return entry.acao, ok


def _timeline(session: Session, request: ServiceRequest) -> list[TimelineItem]:
    call_ids = [
        str(i) for i in session.scalars(select(LlmCall.id).where(LlmCall.request_id == request.id))
    ]
    related = [str(i) for i in request.message_ids]
    conditions = [
        (AuditLog.entidade == "service_requests") & (AuditLog.entidade_id == str(request.id))
    ]
    if related:
        conditions.append((AuditLog.entidade == "messages") & (AuditLog.entidade_id.in_(related)))
    if call_ids:
        conditions.append((AuditLog.entidade == "llm_calls") & (AuditLog.entidade_id.in_(call_ids)))
    conversation_id = (
        session.scalar(select(Message.conversation_id).where(Message.id == request.message_ids[0]))
        if request.message_ids
        else None
    )
    if conversation_id is not None:  # the automatic menu/questions of the same conversation
        conditions.append(
            (AuditLog.entidade == "conversations")
            & (AuditLog.entidade_id == str(conversation_id))
            & AuditLog.acao.like("auto_%")
        )
    entries = session.scalars(
        select(AuditLog)
        .where(AuditLog.tenant_id == request.tenant_id, or_(*conditions))
        .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
    )
    names: dict[str, str] = {}
    items = []
    for entry in entries:
        text, ok = _describe(entry)
        items.append(
            TimelineItem(entry.created_at, _actor_name(session, entry.actor, names), text, ok)
        )
    return items


def get_detail(session: Session, user: User, request_id: uuid.UUID) -> RequestDetail:
    request = get_request(session, user, request_id)
    client = session.get(Client, request.client_id) if request.client_id else None
    messages = list(
        session.scalars(
            select(Message).where(Message.id.in_(request.message_ids)).order_by(Message.created_at)
        )
    )
    draft = latest_draft(session, request)
    profile_id = (request.extracted or {}).get("profile_id") or (
        str(draft.profile_id) if draft and draft.profile_id else None
    )
    profile = session.get(InvoiceProfile, uuid.UUID(profile_id)) if profile_id else None
    ok, reason = can_approve(request.status, draft)
    targets = allowed_targets(request.status)
    versions = list(
        session.scalars(
            select(NfseDraft)
            .where(NfseDraft.request_id == request.id, NfseDraft.tenant_id == request.tenant_id)
            .order_by(NfseDraft.versao.desc())
        )
    )
    profiles = (
        list(
            session.scalars(
                select(InvoiceProfile)
                .where(
                    InvoiceProfile.client_id == request.client_id,
                    InvoiceProfile.tenant_id == request.tenant_id,
                    InvoiceProfile.ativo.is_(True),
                )
                .order_by(InvoiceProfile.nome)
            )
        )
        if request.client_id
        else []
    )
    emission = session.scalar(
        select(NfseEmission)
        .where(NfseEmission.request_id == request.id, NfseEmission.tenant_id == request.tenant_id)
        .order_by(NfseEmission.created_at.desc())
    )
    documents = list(
        session.scalars(
            select(Document)
            .where(Document.request_id == request.id, Document.tenant_id == request.tenant_id)
            .order_by(Document.created_at)
        )
    )
    return RequestDetail(
        request=request,
        client=client,
        messages=messages,
        profile=profile,
        draft=draft,
        alerts=list((request.extracted or {}).get("alerts") or []),
        timeline=_timeline(session, request),
        approve=ApprovalCheck(ok, reason),
        can_reject=REJECTED in targets,
        can_cancel=CANCELLED in targets,
        suggested_question=(
            suggest_question(request.missing_fields) if request.status == "awaiting_info" else None
        ),
        extracted=request.extracted or {},
        versions=versions,
        editable=request.status in EDITABLE_DRAFT_STATES,
        profiles=profiles,
        emission=emission,
        documents=documents,
        can_retry_emission=request.status in (APPROVED_EMISSION, BLOCKED_CREDENTIALING),
        danfse=danfse_status(session, request, documents),
        can_retry_danfse=request.status == ISSUED,
        rtc=rtc_preview(session, request, draft, client),
        can_request_rtc=bool(draft and draft.dps_xml and not draft.validation_errors),
        delivery=delivery_info(session, request),
    )


# ---- actions -------------------------------------------------------------------------------


def _audit_approval(
    session: Session, user: User, request: ServiceRequest, approval: Approval
) -> None:
    record(session, tenant_id=request.tenant_id, actor=str(user.id), acao="approval_recorded",
           entidade="service_requests", entidade_id=request.id,
           detalhes={"acao": approval.acao, "approval_id": str(approval.id)})  # fmt: skip


def approve(session: Session, user: User, request_id: uuid.UUID) -> Approval:
    """Approve the emission. Only records the approval: nothing is issued here (step 7)."""
    request = get_request(session, user, request_id)
    draft = latest_draft(session, request)
    ok, reason = can_approve(request.status, draft)
    if not ok or draft is None:
        raise ApprovalBlockedError(reason or "Aprovação não permitida")
    transition(session, request, APPROVED_EMISSION, actor=str(user.id), reason="Emissão aprovada")
    approval = Approval(
        tenant_id=request.tenant_id, request_id=request.id, user_id=user.id,
        acao="approve_emission", payload_snapshot=build_snapshot(draft), usado=False,
    )  # fmt: skip
    session.add(approval)
    session.flush()
    _audit_approval(session, user, request, approval)
    return approval


class RetryNotAllowedError(Exception):
    pass


def retry_emission(session: Session, user: User, request_id: uuid.UUID) -> ServiceRequest:
    """Ask for a new emission attempt (``approved_emission`` or ``blocked_credentialing``)."""
    request = get_request(session, user, request_id)
    if request.status not in (APPROVED_EMISSION, BLOCKED_CREDENTIALING):
        record(session, tenant_id=request.tenant_id, actor=str(user.id),
               acao="emission_retry_requested", entidade="service_requests",
               entidade_id=request.id, detalhes={"status": request.status},
               resultado="refused")  # fmt: skip
        raise RetryNotAllowedError(
            "A emissão só pode ser repetida para solicitações aprovadas "
            "ou com credenciamento pendente"
        )
    if request.status == BLOCKED_CREDENTIALING:
        transition(session, request, APPROVED_EMISSION, actor=str(user.id),
                   reason="Nova tentativa de emissão")  # fmt: skip
    record(session, tenant_id=request.tenant_id, actor=str(user.id),
           acao="emission_retry_requested", entidade="service_requests",
           entidade_id=request.id, detalhes={"status": request.status})  # fmt: skip
    return request


def start_emission(session: Session, queue: JobQueue, request_id: uuid.UUID) -> bool:
    """Commit what was decided, then queue the emission (never transmits in the request).

    A broken queue does not undo the approval: it is audited and the manager retries.
    """
    request = session.get(ServiceRequest, request_id)
    if request is None:
        return False
    tenant_id = request.tenant_id
    session.commit()
    try:
        queue.enqueue_emission(request_id)
    except EnqueueError:
        record(session, tenant_id=tenant_id, actor="system", acao="emission_enqueue_failed",
               entidade="service_requests", entidade_id=request_id,
               detalhes={}, resultado="error")  # fmt: skip
        session.commit()
        return False
    return True


def retry_danfse(session: Session, user: User, request_id: uuid.UUID) -> ServiceRequest:
    """Ask for a new DANFSe generation (``issued`` only). Generation itself runs in the worker."""
    request = get_request(session, user, request_id)
    refused = request.status != ISSUED
    record(session, tenant_id=request.tenant_id, actor=str(user.id),
           acao="danfse_retry_requested", entidade="service_requests",
           entidade_id=request.id, detalhes={"status": request.status},
           resultado="refused" if refused else "ok")  # fmt: skip
    if refused:
        raise RetryNotAllowedError(
            "O DANFSe só pode ser gerado de novo para solicitações com a NFS-e emitida "
            "e ainda sem DANFSe"
        )
    return request


def start_danfse(session: Session, queue: JobQueue, request_id: uuid.UUID) -> bool:
    """Commit, then queue the DANFSe generation. A broken queue is audited, never raised."""
    request = session.get(ServiceRequest, request_id)
    if request is None:
        return False
    tenant_id = request.tenant_id
    session.commit()
    try:
        queue.enqueue_danfse(request_id)
    except EnqueueError:
        record(session, tenant_id=tenant_id, actor="system", acao="danfse_enqueue_failed",
               entidade="service_requests", entidade_id=request_id,
               detalhes={}, resultado="error")  # fmt: skip
        session.commit()
        return False
    return True


# ---- CBS/IBS preview (informational; never changes the DPS or the status) ------------------


class PreviewNotAllowedError(Exception):
    pass


def valid_draft_versao(session: Session, request: ServiceRequest) -> int | None:
    """Version of the current draft when its DPS is valid (the only thing that gets a preview)."""
    draft = latest_draft(session, request)
    if draft is None or not draft.dps_xml or draft.validation_errors:
        return None
    return draft.versao


def request_rtc_preview(session: Session, user: User, request_id: uuid.UUID) -> int:
    """Manual recalculation of the current draft's preview (gestor or operador). Audited."""
    request = get_request(session, user, request_id)
    versao = valid_draft_versao(session, request)
    record(session, tenant_id=request.tenant_id, actor=str(user.id),
           acao="rtc_preview_requested", entidade="service_requests", entidade_id=request.id,
           detalhes={"draft_versao": versao},
           resultado="ok" if versao is not None else "refused")  # fmt: skip
    if versao is None:
        raise PreviewNotAllowedError("A prévia CBS/IBS exige um rascunho com DPS válida")
    return versao


def start_rtc_preview(
    session: Session, queue: JobQueue, request_id: uuid.UUID, draft_versao: int
) -> bool:
    """Commit, then queue the preview. A broken queue is audited and never fails the caller."""
    request = session.get(ServiceRequest, request_id)
    if request is None:
        return False
    tenant_id = request.tenant_id
    session.commit()
    try:
        queue.enqueue_rtc_preview(request_id, draft_versao)
    except EnqueueError:
        record(session, tenant_id=tenant_id, actor="system", acao="rtc_preview_enqueue_failed",
               entidade="service_requests", entidade_id=request_id,
               detalhes={"draft_versao": draft_versao}, resultado="error")  # fmt: skip
        session.commit()
        return False
    return True


def reject(session: Session, user: User, request_id: uuid.UUID, reason: str | None) -> Approval:
    motivo = (reason or "").strip()
    if not motivo:
        raise ReasonRequiredError("Informe o motivo da rejeição")
    request = get_request(session, user, request_id)
    request.review_notes = motivo
    transition(session, request, REJECTED, actor=str(user.id), reason=motivo)
    approval = Approval(
        tenant_id=request.tenant_id, request_id=request.id, user_id=user.id,
        acao="reject", payload_snapshot={"motivo": motivo}, usado=False,
    )  # fmt: skip
    session.add(approval)
    session.flush()
    _audit_approval(session, user, request, approval)
    return approval


def cancel(
    session: Session, user: User, request_id: uuid.UUID, reason: str | None = None
) -> ServiceRequest:
    request = get_request(session, user, request_id)
    motivo = (reason or "").strip() or None
    if motivo:
        previous = request.review_notes
        request.review_notes = (
            f"{previous}\nCancelada: {motivo}" if previous else f"Cancelada: {motivo}"
        )
    transition(session, request, CANCELLED, actor=str(user.id), reason=motivo)
    return request


def pending_count(session: Session, user: User) -> int:
    """Requests that need the manager's attention (for the home page)."""

    return len(
        list(
            session.scalars(
                select(ServiceRequest.id).where(
                    ServiceRequest.tenant_id == user.tenant_id,
                    ServiceRequest.status.in_((NEEDS_HUMAN, AWAITING_INFO, AWAITING_REVIEW)),
                )
            )
        )
    )


# ---- send to the client (manager only; the single guarded door) ----------------------------


class SendNotAllowedError(Exception):
    pass


def send_message(
    session: Session,
    user: User,
    request_id: uuid.UUID,
    *,
    text: str | None,
    wa: WhatsAppClient,
    storage: DocumentStorage,
    template_name: str = "",
    template_language: str = "pt_BR",
) -> SendResult:
    """Record a single-use ``approve_send`` for exactly this content and send it.

    Raises ``SendNotAllowedError`` (wrong state) or ``DeliveryRefusedError`` (guard refusal);
    callers return a 409 instead of re-raising so the audit of the refusal is committed.
    """
    request = get_request(session, user, request_id)
    kind = send_kind(request.status)
    if kind is None:
        record(session, tenant_id=request.tenant_id, actor=str(user.id),
               acao="delivery_refused", entidade="service_requests", entidade_id=request.id,
               detalhes={"motivo": f"Envio não permitido no estado {request.status}"},
               resultado="refused")  # fmt: skip
        raise SendNotAllowedError(
            "A solicitação precisa estar pronta para enviar ou aguardando informação"
        )
    final_text = (text if text is not None else "").strip()
    if not final_text:
        final_text = (
            suggest_question(request.missing_fields) if kind == "question" else DOCUMENT_TEXT
        )
    pdf = latest_pdf(session, request) if kind == "document" else None
    approval = Approval(
        tenant_id=request.tenant_id, request_id=request.id, user_id=user.id,
        acao="approve_send", usado=False,
        payload_snapshot=build_send_snapshot(kind, final_text, pdf.sha256 if pdf else None),
    )  # fmt: skip
    session.add(approval)
    session.flush()
    _audit_approval(session, user, request, approval)
    try:
        return send_to_client(
            session, request, approval_id=approval.id, kind=kind, text=final_text, wa=wa,
            storage=storage, template_name=template_name, template_language=template_language,
        )  # fmt: skip
    except DeliveryRefusedError:
        approval.usado = True  # a refused approval must never be reusable
        raise
