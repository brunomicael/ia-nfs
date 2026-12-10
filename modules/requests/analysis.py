"""AI analysis of a ``received`` service request (runs in the worker).

The model only extracts and classifies. Every number, every fiscal code and every status
decision comes from code or from the registered invoice profile (CLAUDE.md rules 4, 5, 9).
Any failure ends in ``needs_human``; nothing is sent to the client.
"""

import logging
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.ai.breaker import (
    BreakerProvider,
    CircuitBreaker,
    RedisBreakerStore,
)
from core.ai.calls import API, AUTH, CIRCUIT, AiConfig, run_extraction
from core.ai.canary import CANDIDATE
from core.ai.prompts import build_user_prompt, get_prompt
from core.ai.provider import ProviderFactory
from core.ai.tools import ToolRouter
from core.audit import record
from core.config import Settings
from core.security.credentials import CredentialError, CredentialStore
from core.workflow.machine import transition
from core.workflow.states import AWAITING_REVIEW, PROCESSING, RECEIVED
from database.models import (
    InvoiceProfile,
    Message,
    ServiceRequest,
    TenantSettings,
)
from modules.ai_settings.rollback import check_canary
from modules.ai_settings.rollout import resolve_version
from modules.ai_settings.usage import cap_reached
from modules.requests.amounts import parse_brl_amounts
from modules.requests.decision import decide
from modules.requests.documents import extract_documents, redact_documents
from modules.requests.profiles import match_profile
from modules.whatsapp.queue import _redis

logger = logging.getLogger(__name__)

HISTORY_LIMIT = 10
SP = ZoneInfo("America/Sao_Paulo")
NOT_CONFIGURED = "IA não configurada"
CAP_REACHED = "Limite mensal de tokens da IA atingido"


def build_breaker(settings: Settings, tenant_id: uuid.UUID) -> CircuitBreaker | None:
    """One breaker per office (each office has its own key); state shared through Redis."""
    if not settings.breaker_enabled:
        return None
    store = RedisBreakerStore(_redis(settings.redis_url.get_secret_value()), str(tenant_id))
    return CircuitBreaker(
        store,
        threshold=settings.breaker_failure_threshold,
        window_s=settings.breaker_window_seconds,
        cooldown_s=settings.breaker_cooldown_seconds,
    )


def _audit_breaker(session: Session, tenant_id: uuid.UUID, breaker: CircuitBreaker) -> None:
    for t in breaker.drain_transitions():
        record(
            session, tenant_id=tenant_id, actor="system", acao="ai_breaker_transition",
            entidade="ai_breaker", entidade_id=tenant_id,
            detalhes={"de": t.old, "para": t.new, "aberto_por_s": t.open_for_s,
                      "desviadas": t.diverted},
            resultado="alerta" if t.new == "open" else "ok",
        )  # fmt: skip


def _flag(
    session: Session, request: ServiceRequest, reason: str, outcome: str, *, alert: bool = False
) -> str:
    ToolRouter(session, request.tenant_id).call(
        "flag_for_manager", request_id=request.id, reason=reason
    )
    record(session, tenant_id=request.tenant_id, actor="system", acao="ai_flagged",
           entidade="service_requests", entidade_id=request.id,
           detalhes={"motivo": reason, "alerta": alert}, resultado="needs_human")  # fmt: skip
    return outcome


def _texts(session: Session, ids: list[uuid.UUID]) -> list[str]:
    rows = session.scalars(select(Message).where(Message.id.in_(ids)).order_by(Message.created_at))
    return [m.conteudo for m in rows if m.conteudo]


def _history(session: Session, request: ServiceRequest) -> list[str]:
    conversation_id = session.scalar(
        select(Message.conversation_id).where(Message.id == request.message_ids[0])
    )
    if conversation_id is None:
        return []
    rows = session.scalars(
        select(Message)
        .where(
            Message.conversation_id == conversation_id,
            Message.direcao == "in",
            Message.tipo == "text",
            Message.id.notin_(request.message_ids),
        )
        .order_by(Message.created_at.desc(), Message.id)
        .limit(HISTORY_LIMIT)
    )
    return [m.conteudo for m in reversed(list(rows)) if m.conteudo]


def _competence_date(value: str | None, now: datetime) -> date:
    if value:
        year, month = value.split("-")
        return date(int(year), int(month), 1)
    local = now.astimezone(SP)
    return date(local.year, local.month, 1)


def analyze_request(
    session: Session,
    request_id: uuid.UUID,
    *,
    provider_factory: ProviderFactory,
    store: CredentialStore,
    settings: Settings,
    now: datetime | None = None,
    breaker: CircuitBreaker | None = None,
) -> str:
    """Returns a short outcome label (for logs/tests). Idempotent: only acts on ``received``."""
    now = now or datetime.now(UTC)
    request = session.scalar(
        select(ServiceRequest).where(ServiceRequest.id == request_id).with_for_update()
    )
    if request is None or request.status != RECEIVED or not request.message_ids:
        return "skipped"

    # Quiet period: a later message re-scheduled its own job, so this one does nothing.
    last = session.scalar(
        select(func.max(Message.created_at)).where(Message.id.in_(request.message_ids))
    )
    window = timedelta(seconds=settings.ai_group_window_seconds)
    if last is not None and now - last < window:
        return "too_early"

    transition(session, request, PROCESSING, actor="system", reason="análise de IA iniciada")
    tenant_id = request.tenant_id
    tenant_settings = session.scalar(
        select(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
    )

    api_key: str | None = None
    if tenant_settings is not None and tenant_settings.llm_api_key_ref:
        try:
            api_key = store.get(tenant_settings.llm_api_key_ref)
        except CredentialError:
            api_key = None
    if tenant_settings is None or not api_key:
        return _flag(session, request, NOT_CONFIGURED, "not_configured")

    if cap_reached(session, tenant_id, tenant_settings.llm_monthly_token_cap, now):
        return _flag(session, request, CAP_REACHED, "cap_reached", alert=True)

    router = ToolRouter(session, tenant_id, settings.nfse_xsd_version)
    if request.client_id is None:  # cannot happen for `received`, but never guess
        return _flag(session, request, "Solicitação sem cliente identificado", "no_client")
    client = router.call("get_client_profile", client_id=request.client_id)
    profiles = router.call("get_invoice_profiles", client_id=request.client_id)

    raw_texts = _texts(session, request.message_ids)
    raw_text = "\n".join(raw_texts)
    user_prompt = build_user_prompt(
        client["nome"],
        profiles,
        [redact_documents(t) for t in _history(session, request)],
        [redact_documents(t) for t in raw_texts],
    )

    # Canary: the same request always gets the same version; only prompt and model change.
    default_model = tenant_settings.llm_model_primary or settings.llm_model_primary_default
    resolved = resolve_version(session, tenant_id, request.id, default_model=default_model)
    config = AiConfig(
        primary_model=resolved.version.model,
        fallback_model=tenant_settings.llm_model_fallback or settings.llm_model_fallback_default,
        fallback_enabled=tenant_settings.llm_fallback_enabled,
        threshold=float(tenant_settings.llm_confidence_threshold or Decimal("0.80")),
        max_tokens=settings.llm_max_tokens,
    )
    breaker = breaker or build_breaker(settings, tenant_id)
    provider = provider_factory(api_key)
    if breaker is not None:
        provider = BreakerProvider(provider, breaker)
    outcome = run_extraction(
        session,
        provider,
        tenant_id=tenant_id,
        request_id=request.id,
        config=config,
        system=get_prompt(resolved.version.prompt_version),
        user=user_prompt,
        prompt_version=resolved.version.prompt_version,
        rollout_arm=resolved.arm,
    )
    if breaker is not None:
        _audit_breaker(session, tenant_id, breaker)
    if resolved.arm == CANDIDATE:  # cut a degraded candidate off right away
        try:
            check_canary(session, tenant_id, default_model=default_model)
        except Exception:  # the canary check must never block the request
            logger.exception("canary check failed")
    if outcome.extraction is None:
        alert = outcome.failure_kind in (AUTH, API, CIRCUIT)
        return _flag(
            session, request, outcome.failure_note or "Falha na IA",
            f"failed:{outcome.failure_kind}", alert=alert,
        )  # fmt: skip

    extraction = outcome.extraction
    parsed_amounts = parse_brl_amounts(raw_text)
    match = match_profile(
        profiles, raw_text, llm_id=extraction.service_profile_id,
        hint=extraction.service_profile_hint,
    )  # fmt: skip
    decision = decide(
        extraction, parsed_amounts=parsed_amounts, profile_match=match, threshold=config.threshold
    )
    documents = extract_documents(raw_text)

    extracted: dict[str, Any] = extraction.model_dump()
    extracted["profile_id"] = str(decision.profile.id) if decision.profile else None
    extracted["profile_match"] = match.reason
    extracted["parsed_amounts"] = sorted(f"{v:.2f}" for v in parsed_amounts)
    extracted["alerts"] = decision.alerts
    extracted["attempts"] = outcome.attempts
    extracted["ai_version"] = {
        "arm": resolved.arm,
        "prompt_version": resolved.version.prompt_version,
        "model": resolved.version.model,
    }

    request.intent = decision.intent
    request.extracted = extracted
    request.confidence = Decimal(str(round(extraction.confidence, 3)))
    request.missing_fields = decision.missing_fields
    request.review_notes = (
        extraction.summary_for_manager
        if decision.status == AWAITING_REVIEW
        else decision.review_notes
    )
    transition(
        session, request, decision.status, actor="system",
        reason=request.review_notes or decision.review_notes,
    )  # fmt: skip

    if decision.status == AWAITING_REVIEW and decision.profile and decision.amount is not None:
        profile = session.get(InvoiceProfile, decision.profile.id)
        if profile is None:  # profile vanished mid-flight: never invent data
            return _flag(session, request, "Perfil de nota indisponível", "no_profile")
        description = profile.descricao_padrao
        if extraction.description_extra:
            description = f"{description} — {extraction.description_extra}"
        tomador: dict[str, Any] = {"nome": extraction.tomador.nome, "documento": None, "tipo": None}
        if documents:
            tomador.update(documento=documents[0].numero, tipo=documents[0].tipo)
        router.call(
            "prepare_nfse_draft",
            request_id=request.id,
            profile_id=profile.id,
            valor=decision.amount,
            descricao=description,
            tomador=tomador,
            competencia=_competence_date(extraction.competence, now),
        )

    record(session, tenant_id=tenant_id, actor="system", acao="ai_decision",
           entidade="service_requests", entidade_id=request.id,
           detalhes={"status": decision.status, "intent": decision.intent,
                     "confidence": float(extraction.confidence), "alerts": decision.alerts},
           resultado=decision.status)  # fmt: skip
    return decision.status
