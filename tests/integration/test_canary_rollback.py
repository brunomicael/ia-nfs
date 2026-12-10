"""Automatic rollback of the AI canary: the limit, the sample, the window and the audit trail."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.ai import prompts
from core.ai.canary import CANDIDATE, STABLE
from core.ai.prompts import SYSTEM_PROMPT
from core.ai.provider import (
    INVALID_OUTPUT,
    FakeLLMProvider,
    LLMProvider,
    ProviderCall,
    ProviderFactory,
    ok_call,
)
from database.models import AiRollout, AuditLog, LlmCall
from modules.ai_settings.rollback import (
    INSUFFICIENT,
    NONE,
    OK,
    ROLLED_BACK,
    check_all,
    check_canary,
)
from modules.ai_settings.rollout import RolloutError, resolve_version, set_weight, start_canary
from modules.requests.analysis import analyze_request
from tests.integration.test_analysis import SETTINGS, Env, extraction, refresh

TEXT = "Preciso de uma nota fiscal de R$ 1.500,00 referente ao serviço de pintura"
V2 = "v2-candidata"
NOW = datetime.now(UTC)


@pytest.fixture
def with_v2(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(prompts.PROMPTS, V2, SYSTEM_PROMPT + "\nCandidata.")


def arm(
    session: Session, env: Env, which: str, ok: int, bad: int, *, age: timedelta = timedelta(0)
) -> None:
    for status, n in (("ok", ok), (INVALID_OUTPUT, bad)):
        for _ in range(n):
            session.add(
                LlmCall(
                    tenant_id=env.tenant.id,
                    provider="anthropic",
                    modelo="m",
                    status=status,
                    rollout_arm=which,
                    created_at=NOW - age,
                )  # fmt: skip
            )
    session.flush()


def canary(env: Env, **kw: object) -> AiRollout:
    row = start_canary(
        env.session, env.tenant.id, actor="u", candidate_prompt_version=V2, weight_bp=500,
        max_error_rate=Decimal("0.10"), min_sample=20, default_model="haiku-x", **kw,  # type: ignore[arg-type]
    )  # fmt: skip
    row.iniciado_em = NOW - timedelta(hours=2)
    return row


def test_no_canary_means_nothing_to_check(session: Session) -> None:
    env = Env(session)
    assert check_canary(session, env.tenant.id, now=NOW).outcome == NONE


def test_a_small_sample_never_rolls_back(session: Session, with_v2: None) -> None:
    env = Env(session)
    row = canary(env)
    arm(session, env, CANDIDATE, ok=0, bad=19)  # 100% errors but only 19 calls (< 20)
    check = check_canary(session, env.tenant.id, now=NOW)
    assert check.outcome == INSUFFICIENT and row.weight_bp == 500 and row.estado == "ativo"


def test_the_limit_itself_does_not_roll_back_but_above_it_does(
    session: Session, with_v2: None
) -> None:
    env = Env(session)
    row = canary(env)
    arm(session, env, CANDIDATE, ok=18, bad=2)  # exactly 10% = the limit
    assert check_canary(session, env.tenant.id, now=NOW).outcome == OK
    assert row.weight_bp == 500
    arm(session, env, CANDIDATE, ok=0, bad=1)  # 3/21 = 14.3%
    check = check_canary(session, env.tenant.id, now=NOW)
    assert check.outcome == ROLLED_BACK and (check.calls, check.errors) == (21, 3)


def test_rollback_zeroes_the_weight_and_audits_the_event(session: Session, with_v2: None) -> None:
    env = Env(session)
    row = canary(env)
    arm(session, env, CANDIDATE, ok=15, bad=10)  # 40%
    check_canary(session, env.tenant.id, now=NOW)
    assert (row.weight_bp, row.estado) == (0, "revertido") and row.revertido_em == NOW
    assert "40.00%" in (row.motivo_reversao or "")
    log = session.scalars(select(AuditLog).where(AuditLog.acao == "ai_canary_rollback")).one()
    d = log.detalhes or {}
    assert log.actor == "system" and log.resultado == "alerta"
    assert d["taxa_observada"] == "0.4000" and d["limite"] == "0.1000"
    assert (d["chamadas"], d["erros"], d["peso_anterior_bp"]) == (25, 10, 500)
    assert d["candidata"] == f"{V2}@haiku-x"


def test_after_a_rollback_everything_is_stable_and_the_weight_stays_down(
    session: Session, with_v2: None
) -> None:
    env = Env(session)
    canary(env)
    arm(session, env, CANDIDATE, ok=10, bad=15)
    check_canary(session, env.tenant.id, now=NOW)
    for _ in range(100):
        r = resolve_version(session, env.tenant.id, uuid.uuid4(), default_model="haiku-x")
        assert r.arm == STABLE
    with pytest.raises(RolloutError):  # raising needs an explicit new start
        set_weight(session, env.tenant.id, actor="u", weight_bp=500)
    # a second check neither rolls back again nor writes another audit entry
    assert check_canary(session, env.tenant.id, now=NOW).outcome == NONE
    assert (
        len(session.scalars(select(AuditLog).where(AuditLog.acao == "ai_canary_rollback")).all())
        == 1
    )
    # an explicit restart re-arms it and starts a fresh window
    again = start_canary(
        session, env.tenant.id, actor="u", candidate_prompt_version=V2, default_model="haiku-x"
    )
    assert (again.estado, again.weight_bp, again.motivo_reversao) == ("ativo", 500, None)
    assert check_canary(session, env.tenant.id, now=NOW).outcome == INSUFFICIENT  # old errors gone


def test_only_candidate_calls_inside_the_window_count(session: Session, with_v2: None) -> None:
    env = Env(session)
    canary(env)
    arm(session, env, STABLE, ok=0, bad=50)  # the stable version's errors are not the candidate's
    arm(session, env, CANDIDATE, ok=30, bad=0)
    arm(session, env, CANDIDATE, ok=0, bad=40, age=timedelta(hours=30))  # outside the 24 h window
    arm(session, env, CANDIDATE, ok=0, bad=40, age=timedelta(hours=5))  # before the canary started
    check = check_canary(session, env.tenant.id, now=NOW)
    assert (check.outcome, check.calls, check.errors) == (OK, 30, 0)


def test_a_rejected_key_is_not_counted_against_the_candidate(
    session: Session, with_v2: None
) -> None:
    env = Env(session)
    canary(env)
    arm(session, env, CANDIDATE, ok=25, bad=0)
    for _ in range(30):
        session.add(
            LlmCall(
                tenant_id=env.tenant.id,
                provider="anthropic",
                modelo="m",
                status="auth_error",
                rollout_arm=CANDIDATE,
                created_at=NOW,
            )
        )
    session.flush()
    assert check_canary(session, env.tenant.id, now=NOW).outcome == OK


def test_check_all_covers_every_active_canary(session: Session, with_v2: None) -> None:
    env = Env(session)
    canary(env)
    arm(session, env, CANDIDATE, ok=0, bad=25)
    assert [c.outcome for c in check_all(session, now=NOW)] == [ROLLED_BACK]
    assert check_all(session, now=NOW) == []  # nothing active any more


# -- end to end: a degraded candidate is simulated through the real pipeline ----------------------
class DegradedCandidate:
    """Fails every call made with the candidate model, answers normally with any other."""

    def __init__(self, inner: LLMProvider, bad_model: str) -> None:
        self._inner = inner
        self._bad = bad_model

    def extract(self, *, model: str, **kw: object) -> ProviderCall:
        if model == self._bad:
            return ProviderCall(INVALID_OUTPUT, model, error="candidata degradada")
        return self._inner.extract(model=model, **kw)  # type: ignore[arg-type]

    def check_key(self, model: str) -> object:
        return self._inner.check_key(model)


def test_a_degraded_candidate_is_rolled_back_by_the_pipeline_itself(
    session: Session, with_v2: None
) -> None:
    env = Env(session)
    row = start_canary(
        session, env.tenant.id, actor="u", candidate_model="sonnet-x", weight_bp=5000,
        max_error_rate=Decimal("0.20"), min_sample=6, default_model="haiku-x",
    )  # fmt: skip
    row.iniciado_em = datetime.now(UTC) - timedelta(hours=1)
    ok = FakeLLMProvider([ok_call(extraction(service_profile_id=str(env.pintura.id)))])
    provider = DegradedCandidate(ok, "sonnet-x")
    factory: ProviderFactory = lambda key: provider  # type: ignore[assignment,return-value]  # noqa: E731

    statuses = []
    for _ in range(60):
        req = env.message(TEXT)
        analyze_request(
            session, req.id, provider_factory=factory, store=env.store, settings=SETTINGS,
            now=datetime.now(UTC) + timedelta(minutes=5), breaker=None,
        )  # fmt: skip
        refresh(session, req)
        statuses.append(req.status)

    assert (row.estado, row.weight_bp) == ("revertido", 0)
    log = session.scalars(select(AuditLog).where(AuditLog.acao == "ai_canary_rollback")).one()
    assert (log.detalhes or {})["peso_anterior_bp"] == 5000
    candidate_calls = session.scalars(select(LlmCall).where(LlmCall.rollout_arm == CANDIDATE)).all()
    assert 6 <= len(candidate_calls) < 25  # it was cut off soon after the minimum sample
    after = [c for c in session.scalars(select(LlmCall).order_by(LlmCall.created_at, LlmCall.id))]
    assert after[-1].rollout_arm == STABLE
    assert statuses.count("awaiting_review") > 30  # the stable arm kept serving
    assert set(statuses) <= {"awaiting_review", "needs_human"}  # nothing lost
