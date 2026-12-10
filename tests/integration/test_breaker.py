"""Breaker integration: shared Redis state, the analysis pipeline and the no-loss invariant."""

import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest
from redis import Redis
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.ai.breaker import (
    CLOSED,
    OPEN,
    CircuitBreaker,
    InMemoryBreakerStore,
    RedisBreakerStore,
)
from core.ai.faults import FaultInjectingProvider
from core.ai.provider import (
    RATE_LIMITED,
    FakeLLMProvider,
    ProviderCall,
    ProviderFactory,
    ok_call,
)
from database.models import AuditLog, LlmCall, Message
from modules.requests.analysis import analyze_request
from tests.integration.test_analysis import SETTINGS, Env, extraction, refresh
from tests.unit.test_breaker import Clock

TEXT = "Preciso de uma nota fiscal de R$ 1.500,00 referente ao serviço de pintura"
KNOWN = {"awaiting_review", "awaiting_info", "needs_human"}


def analyze(env: Env, request, provider, breaker: CircuitBreaker) -> str:  # type: ignore[no-untyped-def]
    factory: ProviderFactory = lambda key: provider  # noqa: E731
    return analyze_request(
        env.session, request.id, provider_factory=factory, store=env.store,
        settings=SETTINGS, now=datetime.now(UTC) + timedelta(minutes=5), breaker=breaker,
    )  # fmt: skip


def test_open_breaker_sends_the_request_to_the_manager_without_calling_the_ai(
    session: Session,
) -> None:
    env = Env(session)
    clock = Clock()
    breaker = CircuitBreaker(InMemoryBreakerStore(), threshold=1, clock=clock)
    breaker.record_failure()  # open
    assert breaker.current() == OPEN
    provider = FakeLLMProvider([ok_call(extraction(service_profile_id=str(env.pintura.id)))])
    req = env.message(TEXT)
    assert analyze(env, req, provider, breaker) == "failed:circuit_open"
    refresh(session, req)
    assert req.status == "needs_human"
    assert "temporariamente indisponível" in (req.review_notes or "")
    assert provider.calls == []
    assert session.scalar(select(func.count()).select_from(LlmCall)) == 0
    # rule 1: an open breaker never sends anything to the client
    assert (
        session.scalar(select(func.count()).select_from(Message).where(Message.direcao == "out"))
        == 0
    )


def test_breaker_transitions_are_audited(session: Session) -> None:
    env = Env(session)
    breaker = CircuitBreaker(InMemoryBreakerStore(), threshold=1, clock=Clock())
    provider = FakeLLMProvider([ProviderCall(RATE_LIMITED, "x", error="429")])
    analyze(env, env.message(TEXT), provider, breaker)
    rows = session.scalars(select(AuditLog).where(AuditLog.acao == "ai_breaker_transition")).all()
    assert len(rows) == 1
    detalhes = rows[0].detalhes or {}
    assert detalhes["de"] == CLOSED and detalhes["para"] == OPEN
    assert rows[0].actor == "system"


def test_normal_traffic_is_untouched_with_a_closed_breaker(session: Session) -> None:
    env = Env(session)
    breaker = CircuitBreaker(InMemoryBreakerStore(), clock=Clock())
    provider = FakeLLMProvider([ok_call(extraction(service_profile_id=str(env.pintura.id)))])
    req = env.message(TEXT)
    assert analyze(env, req, provider, breaker) == "awaiting_review"
    assert breaker.current() == CLOSED


def test_no_request_is_lost_when_the_breaker_opens_and_recovers(session: Session) -> None:
    """Invariant: every request ends in a known state, and open means no AI call."""
    env = Env(session)
    clock = Clock()
    breaker = CircuitBreaker(InMemoryBreakerStore(), clock=clock)  # 5 failures / 60 s / 30 s
    inner = FakeLLMProvider([ok_call(extraction(service_profile_id=str(env.pintura.id)))])
    # first 15 requests: the provider is down (every call 429); then it recovers
    down = FaultInjectingProvider(inner, rate=1.0, seed=1, kinds=("rate_limit",))
    states: list[str] = []
    for i in range(60):
        req = env.message(TEXT)
        analyze(env, req, down if i < 15 else inner, breaker)
        refresh(session, req)
        states.append(req.status)
        clock.now += 2  # two simulated seconds between requests
    assert set(states) <= KNOWN and len(states) == 60  # nothing lost
    assert Counter(states)["needs_human"] >= 15  # the outage went to the manager
    assert states[-1] == "awaiting_review"  # and it recovered by itself
    assert breaker.current() == CLOSED
    transitions = session.scalar(
        select(func.count()).select_from(AuditLog).where(AuditLog.acao == "ai_breaker_transition")
    )
    assert (transitions or 0) >= 3  # closed→open, open→half_open, half_open→closed (at least)


@pytest.mark.parametrize("rate", [0.2, 0.5])
def test_breaker_with_injected_faults_loses_nothing(session: Session, rate: float) -> None:
    env = Env(session)
    clock = Clock()
    breaker = CircuitBreaker(InMemoryBreakerStore(), clock=clock)
    inner = FakeLLMProvider([ok_call(extraction(service_profile_id=str(env.pintura.id)))])
    faulty = FaultInjectingProvider(inner, rate=rate, seed=20260101)
    states = []
    for _ in range(100):
        req = env.message(TEXT)
        analyze(env, req, faulty, breaker)
        refresh(session, req)
        states.append(req.status)
        clock.now += 1
    diverted_audit = session.scalars(
        select(AuditLog).where(AuditLog.acao == "ai_breaker_transition")
    ).all()
    print(
        f"\ninjetado {int(rate * 100)}% | solicitações {len(states)} | fila humana "
        f"{states.count('needs_human')} | chamadas à IA {faulty.calls} | "
        f"transições {len(diverted_audit)}"
    )
    assert len(states) == 100 and set(states) <= KNOWN
    assert faulty.calls <= 100  # an open breaker never costs a call


# -- Redis-backed shared state -----------------------------------------------------------------
@pytest.fixture
def redis_client():  # type: ignore[no-untyped-def]
    client = Redis.from_url("redis://localhost:6379/0")
    try:
        client.ping()
    except Exception:
        pytest.skip("Redis not available")
    yield client
    for key in client.scan_iter("ai:breaker:test-*"):
        client.delete(key)


def test_two_workers_share_the_breaker_state_through_redis(redis_client) -> None:  # type: ignore[no-untyped-def]
    key = f"test-{uuid.uuid4()}"
    clock = Clock()
    worker_a = CircuitBreaker(RedisBreakerStore(redis_client, key), threshold=2, clock=clock)
    worker_b = CircuitBreaker(RedisBreakerStore(redis_client, key), threshold=2, clock=clock)
    worker_a.record_failure()
    worker_b.record_failure()  # the second failure comes from the other process
    assert worker_a.current() == OPEN and worker_b.allow() is False
    clock.now += 31
    assert worker_b.allow() is True  # b takes the single trial
    assert worker_a.allow() is False  # a sees it is already in flight
    worker_b.record_success()
    assert worker_a.current() == CLOSED
