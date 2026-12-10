"""Experiment A2: no request is lost under 0%, 20% and 50% injected AI failures.

Run with ``-s`` to see the table (the measured numbers go to docs/llmops-controles.md).
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.ai.faults import FaultInjectingProvider
from core.ai.provider import ok_call
from database.models import LlmCall
from modules.ai_settings.costs import percentile
from tests.integration.test_analysis import Env, extraction, refresh

KNOWN = {"awaiting_review", "awaiting_info", "needs_human"}
TEXT = "Preciso de uma nota fiscal de R$ 1.500,00 referente ao serviço de pintura"
N = 100


@dataclass(frozen=True)
class Row:
    rate: float
    total: int
    recovered: int  # got an extraction after at least one failed call (retry or fallback)
    human: int  # ended in the manager's queue as needs_human
    lost: int  # not in a known final state
    p95_ms: int | None


def experiment(session: Session, rate: float, seed: int = 20260101) -> Row:
    env = Env(session)
    provider = FaultInjectingProvider(_scripted(env), rate=rate, seed=seed, extra_latency_ms=5000)
    states: list[str] = []
    request_ids = []
    for _ in range(N):
        req = env.message(TEXT)
        env.analyze(req, provider, now=_later())  # type: ignore[arg-type]
        refresh(session, req)
        states.append(req.status)
        request_ids.append(req.id)

    calls_per_request = dict(
        session.execute(select(LlmCall.request_id, func.count()).group_by(LlmCall.request_id)).all()
    )
    recovered = sum(
        1
        for rid, st in zip(request_ids, states, strict=True)
        if st == "awaiting_review" and calls_per_request.get(rid, 0) > 1
    )
    latencies = [ms for (ms,) in session.execute(select(LlmCall.latencia_ms)) if ms is not None]
    return Row(
        rate=rate,
        total=N,
        recovered=recovered,
        human=states.count("needs_human"),
        lost=sum(1 for st in states if st not in KNOWN),
        p95_ms=percentile(latencies, 95),
    )


def _later() -> datetime:
    """Past the grouping window, computed per call (a module constant goes stale in long runs)."""
    return datetime.now(UTC) + timedelta(minutes=5)


def _scripted(env: Env):  # type: ignore[no-untyped-def]
    from core.ai.provider import FakeLLMProvider

    return FakeLLMProvider([ok_call(extraction(service_profile_id=str(env.pintura.id)), 300, 50)])


@pytest.mark.parametrize("rate", [0.0, 0.2, 0.5])
def test_no_request_is_lost(session: Session, rate: float) -> None:
    row = experiment(session, rate)
    print(
        f"\nfalha injetada {int(rate * 100):>2}% | recuperadas {row.recovered:>3} | "
        f"fila humana {row.human:>3} | perdidas {row.lost} | p95 {row.p95_ms} ms (n={row.total})"
    )
    assert row.lost == 0  # acceptance criterion
    if rate == 0.0:
        assert row.human == 0 and row.recovered == 0
    else:
        assert row.human > 0  # failures really reached the pipeline


def test_same_seed_gives_same_outcome_in_a_fresh_world(session: Session) -> None:
    first = experiment(session, 0.5, seed=5)
    session.rollback()
    second = experiment(session, 0.5, seed=5)
    assert (first.human, first.recovered, first.lost) == (second.human, second.recovered, 0)
