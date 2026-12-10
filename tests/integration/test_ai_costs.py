import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.ai.calls import AiConfig, log_call, run_extraction
from core.ai.pricing import parse_pricing
from core.ai.provider import FakeLLMProvider, ProviderCall, ok_call
from database.models import LlmCall, ServiceRequest, Tenant
from modules.ai_settings.costs import cost_report
from tests.integration.test_ai_calls import CONFIG, bad, extraction

TABLE = parse_pricing(
    {
        "usd_brl": "5",
        "models": {
            "haiku-x": [
                {
                    "effective_from": "2026-01-01",
                    "input_usd_per_mtok": "1",
                    "output_usd_per_mtok": "5",
                }
            ],
            "sonnet-x": [
                {
                    "effective_from": "2026-01-01",
                    "input_usd_per_mtok": "3",
                    "output_usd_per_mtok": "15",
                }
            ],
        },
    }
)


def make_world(session: Session) -> tuple[uuid.UUID, uuid.UUID]:
    tenant = Tenant(nome="Escritório", cnpj="11222333000181")
    session.add(tenant)
    session.flush()
    req = ServiceRequest(
        tenant_id=tenant.id, intent="emitir_nota_fiscal", status="processing", message_ids=[]
    )
    session.add(req)
    session.flush()
    return tenant.id, req.id


def test_log_call_stores_prompt_version_and_model_id(session: Session) -> None:
    tenant_id, request_id = make_world(session)
    call = ProviderCall("ok", "haiku-x", None, 10, 5, 7, None, "haiku-x-20260101")
    log_call(session, tenant_id, request_id, call, "v1")
    row = session.scalars(select(LlmCall)).one()
    assert (row.prompt_version, row.model_id) == ("v1", "haiku-x-20260101")


def test_old_rows_without_versions_stay_readable(session: Session) -> None:
    tenant_id, _ = make_world(session)
    session.add(LlmCall(tenant_id=tenant_id, provider="anthropic", modelo="haiku-x", status="ok"))
    session.flush()
    row = session.scalars(select(LlmCall)).one()
    assert row.prompt_version is None and row.model_id is None


def test_run_extraction_records_prompt_version(session: Session) -> None:
    tenant_id, request_id = make_world(session)
    provider = FakeLLMProvider([ok_call(extraction())])
    run_extraction(
        session, provider, tenant_id=tenant_id, request_id=request_id, config=CONFIG,
        system="s", user="u", prompt_version="v7",
    )  # fmt: skip
    assert session.scalars(select(LlmCall)).one().prompt_version == "v7"


def test_report_sums_escalation_and_flags_escalated(session: Session) -> None:
    tenant_id, request_id = make_world(session)
    # primary fails validation, fallback answers: two calls, two models
    provider = FakeLLMProvider([bad("invalid_output"), ok_call(extraction(), 1000, 500)])
    run_extraction(
        session, provider, tenant_id=tenant_id, request_id=request_id,
        config=AiConfig("haiku-x", "sonnet-x", True, 0.8, 4096), system="s", user="u",
    )  # fmt: skip
    session.flush()
    report = cost_report(session, tenant_id, TABLE)
    (task,) = report.tasks
    assert task.task == "emitir_nota_fiscal" and task.requests == 1 and task.calls == 2
    # haiku: 10 in + 5 out; sonnet: 1000 in + 500 out
    expected = Decimal("0.000035") + Decimal("0.010500")
    assert task.cost_usd == expected
    assert task.avg_cost_usd == expected.quantize(Decimal("0.000001"))
    assert task.escalation_pct == Decimal("100.0")
    assert report.total_brl == (expected * 5).quantize(Decimal("0.000001"))
    assert report.unknown_calls == 0


def test_unknown_model_is_flagged_not_priced(session: Session) -> None:
    tenant_id, request_id = make_world(session)
    for model in ("haiku-x", "modelo-novo"):
        session.add(
            LlmCall(
                tenant_id=tenant_id,
                request_id=request_id,
                provider="anthropic",
                modelo=model,
                input_tokens=1000,
                output_tokens=500,
                status="ok",
                latencia_ms=100,
            )  # fmt: skip
        )
    session.flush()
    report = cost_report(session, tenant_id, TABLE)
    (task,) = report.tasks
    assert task.unknown_calls == 1 and report.unknown_calls == 1
    assert task.avg_cost_usd is None  # an incomplete average would be wrong
    assert task.cost_usd == Decimal("0.003500")


def test_report_is_per_tenant_and_period(session: Session) -> None:
    tenant_id, request_id = make_world(session)
    other = Tenant(nome="Outro", cnpj="22333444000181")
    session.add(other)
    session.flush()
    session.add(LlmCall(tenant_id=other.id, provider="anthropic", modelo="haiku-x",
                        input_tokens=1, output_tokens=1, status="ok"))  # fmt: skip
    session.add(LlmCall(tenant_id=tenant_id, request_id=request_id, provider="anthropic",
                        modelo="haiku-x", input_tokens=1000, output_tokens=0, status="ok",
                        latencia_ms=40))  # fmt: skip
    session.flush()
    assert cost_report(session, tenant_id, TABLE).tasks[0].calls == 1
    future = datetime(2100, 1, 1, tzinfo=UTC)
    assert cost_report(session, tenant_id, TABLE, start=future).tasks == []


def test_p95_latency(session: Session) -> None:
    tenant_id, _ = make_world(session)
    for ms in range(1, 21):  # 20 requests, one call each, latency 1..20 ms
        r = ServiceRequest(tenant_id=tenant_id, intent="x", status="processing", message_ids=[])
        session.add(r)
        session.flush()
        session.add(LlmCall(tenant_id=tenant_id, request_id=r.id, provider="anthropic",
                            modelo="haiku-x", status="ok", latencia_ms=ms))  # fmt: skip
    session.flush()
    task = next(t for t in cost_report(session, tenant_id, TABLE).tasks if t.task == "x")
    assert task.p95_latency_ms == 19  # nearest rank: ceil(0.95*20) = 19
