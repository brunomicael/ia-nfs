import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.ai.calls import AiConfig, ExtractionOutcome, run_extraction
from core.ai.provider import (
    API_ERROR,
    AUTH_ERROR,
    INVALID_OUTPUT,
    MAX_TOKENS,
    RATE_LIMITED,
    REFUSAL,
    FakeLLMProvider,
    ProviderCall,
    ok_call,
)
from core.ai.schemas import Extraction
from database.models import AuditLog, LlmCall, ServiceRequest, Tenant
from modules.ai_settings.usage import cap_reached, monthly_tokens, monthly_usage

CONFIG = AiConfig("haiku-x", "sonnet-x", True, 0.80, 4096)


def extraction(conf: float = 0.93) -> Extraction:
    return Extraction.model_validate(
        dict(intent="emitir_nota_fiscal", service_profile_id=None, service_profile_hint=None,
             amount="1500.00", description_extra=None, tomador={"nome": None}, competence=None,
             missing_fields=[], confidence=conf, summary_for_manager="ok")
    )  # fmt: skip


def bad(status: str) -> ProviderCall:
    return ProviderCall(status, "x", error="falha", input_tokens=10, output_tokens=5)


@pytest.fixture
def ctx(session: Session) -> tuple[uuid.UUID, uuid.UUID]:
    tenant = Tenant(nome="E", cnpj="11222333000181")
    session.add(tenant)
    session.flush()
    req = ServiceRequest(tenant_id=tenant.id)
    session.add(req)
    session.flush()
    return tenant.id, req.id


def run(
    session: Session,
    ctx: tuple[uuid.UUID, uuid.UUID],
    provider: FakeLLMProvider,
    config: AiConfig = CONFIG,
) -> ExtractionOutcome:
    return run_extraction(
        session, provider, tenant_id=ctx[0], request_id=ctx[1], config=config, system="S", user="U"
    )


def rows(session: Session) -> list[LlmCall]:
    return list(session.scalars(select(LlmCall).order_by(LlmCall.created_at, LlmCall.modelo)))


def test_primary_success_makes_one_call_and_logs_it(session: Session, ctx: Any) -> None:
    provider = FakeLLMProvider([ok_call(extraction(), 120, 40)])
    out = run(session, ctx, provider)
    assert out.extraction is not None and out.attempts == 1 and out.failure_kind is None
    assert provider.calls[0]["model"] == "haiku-x" and provider.calls[0]["effort"] == "low"
    (row,) = rows(session)
    assert (row.provider, row.modelo, row.input_tokens, row.output_tokens, row.status) == (
        "anthropic", "haiku-x", 120, 40, "ok",
    )  # fmt: skip
    assert row.request_id == ctx[1]
    log = session.scalars(select(AuditLog).where(AuditLog.acao == "llm_call")).one()
    assert log.actor == "llm" and log.entidade_id == str(row.id)
    assert set(log.detalhes or {}) == {"modelo", "status", "input_tokens", "output_tokens"}


def test_low_confidence_escalates_and_uses_the_secondary(session: Session, ctx: Any) -> None:
    provider = FakeLLMProvider([ok_call(extraction(0.60)), ok_call(extraction(0.92))])
    out = run(session, ctx, provider)
    assert out.extraction is not None and out.extraction.confidence == 0.92 and out.attempts == 2
    assert [c["model"] for c in provider.calls] == ["haiku-x", "sonnet-x"]
    assert provider.calls[1]["effort"] == "medium"
    assert len(rows(session)) == 2


def test_fallback_disabled_hands_over_the_low_confidence_extraction(
    session: Session, ctx: Any
) -> None:
    provider = FakeLLMProvider([ok_call(extraction(0.60))])
    out = run(session, ctx, provider, AiConfig("haiku-x", "sonnet-x", False, 0.80, 4096))
    assert out.extraction is not None and out.extraction.confidence == 0.60 and out.attempts == 1
    assert len(provider.calls) == 1


def test_persistent_low_confidence_keeps_the_best_extraction(session: Session, ctx: Any) -> None:
    provider = FakeLLMProvider([ok_call(extraction(0.5)), bad(INVALID_OUTPUT)])
    out = run(session, ctx, provider)
    assert out.extraction is not None and out.extraction.confidence == 0.5 and out.attempts == 2


@pytest.mark.parametrize("status", [INVALID_OUTPUT, MAX_TOKENS])
def test_invalid_output_escalates_once_then_fails(session: Session, ctx: Any, status: str) -> None:
    provider = FakeLLMProvider([bad(status)])
    out = run(session, ctx, provider)
    assert out.extraction is None and out.failure_kind == "invalid" and out.attempts == 2
    assert len(provider.calls) == 2 and len(rows(session)) == 2


def test_invalid_then_valid_recovers(session: Session, ctx: Any) -> None:
    out = run(session, ctx, FakeLLMProvider([bad(INVALID_OUTPUT), ok_call(extraction())]))
    assert out.extraction is not None and out.attempts == 2


def test_invalid_output_retries_the_primary_when_fallback_is_off(
    session: Session, ctx: Any
) -> None:
    provider = FakeLLMProvider([bad(INVALID_OUTPUT), ok_call(extraction())])
    out = run(session, ctx, provider, AiConfig("haiku-x", None, False, 0.80, 4096))
    assert out.extraction is not None
    assert [c["model"] for c in provider.calls] == ["haiku-x", "haiku-x"]


@pytest.mark.parametrize(("status", "kind"), [(AUTH_ERROR, "auth"), (RATE_LIMITED, "api"),
                                              (API_ERROR, "api")])  # fmt: skip
def test_api_failures_do_not_escalate(session: Session, ctx: Any, status: str, kind: str) -> None:
    provider = FakeLLMProvider([bad(status)])
    out = run(session, ctx, provider)
    assert out.extraction is None and out.failure_kind == kind and out.attempts == 1
    assert len(provider.calls) == 1


def test_refusal_is_a_failure(session: Session, ctx: Any) -> None:
    out = run(session, ctx, FakeLLMProvider([bad(REFUSAL)]), AiConfig("h", None, False, 0.8, 4096))
    assert out.failure_kind == "refusal"


# ---- monthly usage / cap ----


def add_call(
    session: Session, tenant_id: uuid.UUID, modelo: str, i: int, o: int, when: datetime
) -> None:
    session.add(LlmCall(tenant_id=tenant_id, provider="anthropic", modelo=modelo, input_tokens=i,
                        output_tokens=o, status="ok", created_at=when))  # fmt: skip
    session.flush()


def test_monthly_usage_groups_by_model_and_ignores_other_months(session: Session, ctx: Any) -> None:
    tenant_id = ctx[0]
    now = datetime(2026, 11, 15, 12, tzinfo=UTC)
    add_call(session, tenant_id, "haiku-x", 100, 10, datetime(2026, 11, 1, tzinfo=UTC))
    add_call(session, tenant_id, "haiku-x", 200, 20, datetime(2026, 11, 30, 23, 59, tzinfo=UTC))
    add_call(session, tenant_id, "sonnet-x", 50, 5, datetime(2026, 11, 10, tzinfo=UTC))
    add_call(session, tenant_id, "haiku-x", 9999, 9999, datetime(2026, 10, 31, 23, 59, tzinfo=UTC))
    add_call(session, tenant_id, "haiku-x", 9999, 9999, datetime(2026, 12, 1, tzinfo=UTC))
    usage = {u.modelo: u for u in monthly_usage(session, tenant_id, now)}
    assert (
        usage["haiku-x"].calls,
        usage["haiku-x"].input_tokens,
        usage["haiku-x"].output_tokens,
    ) == (2, 300, 30)
    assert (usage["sonnet-x"].calls, usage["sonnet-x"].input_tokens) == (1, 50)
    assert monthly_tokens(session, tenant_id, now) == 300 + 30 + 55


def test_cap_reached(session: Session, ctx: Any) -> None:
    tenant_id = ctx[0]
    now = datetime(2026, 11, 15, tzinfo=UTC)
    add_call(session, tenant_id, "haiku-x", 600, 400, datetime(2026, 11, 2, tzinfo=UTC))
    assert cap_reached(session, tenant_id, 1000, now) is True
    assert cap_reached(session, tenant_id, 1001, now) is False
    assert cap_reached(session, tenant_id, None, now) is False
    assert cap_reached(session, tenant_id, 500, datetime(2026, 12, 3, tzinfo=UTC)) is False


def test_usage_is_isolated_by_tenant(session: Session, ctx: Any) -> None:
    other = Tenant(nome="Outro", cnpj="11444777000161")
    session.add(other)
    session.flush()
    add_call(session, other.id, "haiku-x", 5000, 5000, datetime(2026, 11, 2, tzinfo=UTC))
    assert monthly_tokens(session, ctx[0], datetime(2026, 11, 15, tzinfo=UTC)) == 0
