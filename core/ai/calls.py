"""Run an extraction with logging and model escalation (at most two model calls)."""

import uuid
from dataclasses import dataclass, replace

from sqlalchemy.orm import Session

from core.ai.provider import (
    AUTH_ERROR,
    CIRCUIT_OPEN,
    INVALID_OUTPUT,
    MAX_TOKENS,
    OK,
    TRANSIENT,
    LLMProvider,
    ProviderCall,
)
from core.ai.schemas import Extraction
from core.audit import record
from database.models import LlmCall

PROVIDER_NAME = "anthropic"
PRIMARY_EFFORT = "low"
FALLBACK_EFFORT = "medium"

# failure kinds reported to the pipeline
AUTH, API, INVALID, REFUSAL_KIND = "auth", "api", "invalid", "refusal"
CIRCUIT = "circuit_open"  # the AI was not called: the breaker is open


@dataclass(frozen=True)
class AiConfig:
    primary_model: str
    fallback_model: str | None
    fallback_enabled: bool
    threshold: float
    max_tokens: int


@dataclass(frozen=True)
class ExtractionOutcome:
    extraction: Extraction | None
    failure_kind: str | None = None
    failure_note: str | None = None
    attempts: int = 0
    calls: tuple[ProviderCall, ...] = ()  # every call made (not the ones a breaker refused)


def log_call(
    session: Session,
    tenant_id: uuid.UUID,
    request_id: uuid.UUID | None,
    call: ProviderCall,
    prompt_version: str | None = None,
    rollout_arm: str | None = None,
) -> LlmCall:
    """One row in ``llm_calls`` and one in ``audit_logs`` (actor ``llm``); never the key or text."""
    row = LlmCall(
        tenant_id=tenant_id,
        request_id=request_id,
        provider=PROVIDER_NAME,
        modelo=call.model,
        input_tokens=call.input_tokens,
        output_tokens=call.output_tokens,
        latencia_ms=call.latency_ms,
        status=call.status,
        erro=call.error,
        prompt_version=prompt_version,
        model_id=call.model_id or call.model,
        rollout_arm=rollout_arm,
    )
    session.add(row)
    session.flush()
    record(
        session, tenant_id=tenant_id, actor="llm", acao="llm_call", entidade="llm_calls",
        entidade_id=row.id,
        detalhes={"modelo": call.model, "status": call.status,
                  "input_tokens": call.input_tokens, "output_tokens": call.output_tokens},
        resultado="ok" if call.status == OK else "erro",
    )  # fmt: skip
    return row


def _failure(call: ProviderCall, attempts: int) -> ExtractionOutcome:
    if call.status == CIRCUIT_OPEN:
        return ExtractionOutcome(
            None, CIRCUIT, "IA temporariamente indisponível (circuito aberto)", attempts
        )
    if call.status == AUTH_ERROR:
        return ExtractionOutcome(None, AUTH, "Chave da IA recusada pela Anthropic", attempts)
    if call.status in TRANSIENT:
        return ExtractionOutcome(None, API, f"API da IA indisponível ({call.status})", attempts)
    if call.status in (INVALID_OUTPUT, MAX_TOKENS):
        return ExtractionOutcome(None, INVALID, "A IA não devolveu uma resposta válida", attempts)
    return ExtractionOutcome(None, REFUSAL_KIND, "A IA recusou o pedido", attempts)


def run_extraction(
    session: Session | None,
    provider: LLMProvider,
    *,
    tenant_id: uuid.UUID,
    request_id: uuid.UUID,
    config: AiConfig,
    system: str,
    user: str,
    prompt_version: str | None = None,
    rollout_arm: str | None = None,
) -> ExtractionOutcome:
    """``session=None`` runs without persistence (offline golden evaluation): nothing is logged."""
    made: list[ProviderCall] = []
    outcome = _run_extraction(
        session,
        provider,
        made,
        tenant_id,
        request_id,
        config,
        system,
        user,
        prompt_version,
        rollout_arm,
    )
    return replace(outcome, calls=tuple(made))


def _run_extraction(
    session: Session | None,
    provider: LLMProvider,
    made: list[ProviderCall],
    tenant_id: uuid.UUID,
    request_id: uuid.UUID,
    config: AiConfig,
    system: str,
    user: str,
    prompt_version: str | None,
    rollout_arm: str | None,
) -> ExtractionOutcome:
    def call_model(model: str, effort: str) -> ProviderCall:
        result = provider.extract(
            model=model, system=system, user=user, effort=effort, max_tokens=config.max_tokens
        )
        if result.status != CIRCUIT_OPEN:  # no API call happened: nothing to log or bill
            made.append(result)
            if session is not None:
                log_call(session, tenant_id, request_id, result, prompt_version, rollout_arm)
        return result

    first = call_model(config.primary_model, PRIMARY_EFFORT)
    if first.status in TRANSIENT or first.status in (AUTH_ERROR, CIRCUIT_OPEN):
        return _failure(first, 1)  # not the model's fault: escalating would not help
    low_confidence = (
        first.status == OK
        and first.extraction is not None
        and first.extraction.confidence < config.threshold
    )
    if first.status == OK and not low_confidence:
        return ExtractionOutcome(first.extraction, attempts=1)

    if config.fallback_enabled and config.fallback_model:
        second = call_model(config.fallback_model, FALLBACK_EFFORT)
    elif first.status in (INVALID_OUTPUT, MAX_TOKENS):
        second = call_model(config.primary_model, PRIMARY_EFFORT)  # the single retry
    else:
        # low confidence without fallback: hand the extraction to the decision (needs_human)
        return (
            ExtractionOutcome(first.extraction, attempts=1)
            if low_confidence
            else _failure(first, 1)
        )

    if second.status == OK:
        return ExtractionOutcome(second.extraction, attempts=2)
    if low_confidence:  # the second try failed; keep the first (low-confidence) extraction
        return ExtractionOutcome(first.extraction, attempts=2)
    return _failure(second, 2)
