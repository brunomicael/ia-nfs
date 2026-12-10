"""Canary: routing in the analysis pipeline, explicit control and per-version reporting."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.ai import prompts
from core.ai.canary import CANDIDATE, STABLE
from core.ai.pricing import parse_pricing
from core.ai.prompts import PROMPT_VERSION, SYSTEM_PROMPT
from core.ai.provider import (
    RATE_LIMITED,
    FakeLLMProvider,
    ProviderFactory,
    ok_call,
)
from database.models import AiRollout, AuditLog, LlmCall
from modules.ai_settings.costs import version_report
from modules.ai_settings.rollout import (
    RolloutError,
    resolve_version,
    set_weight,
    start_canary,
)
from modules.requests.analysis import analyze_request
from tests.integration.test_analysis import SETTINGS, Env, extraction, refresh

TEXT = "Preciso de uma nota fiscal de R$ 1.500,00 referente ao serviço de pintura"
V2 = "v2-candidata"


@pytest.fixture
def with_v2(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(prompts.PROMPTS, V2, SYSTEM_PROMPT + "\nVersão candidata de teste.")


def analyze(env: Env, req, provider) -> str:  # type: ignore[no-untyped-def]
    factory: ProviderFactory = lambda key: provider  # noqa: E731
    return analyze_request(
        env.session, req.id, provider_factory=factory, store=env.store, settings=SETTINGS,
        now=datetime.now(UTC) + timedelta(minutes=5), breaker=None,
    )  # fmt: skip


# -- control ---------------------------------------------------------------------------------
def test_start_canary_is_validated_and_audited(session: Session, with_v2: None) -> None:
    env = Env(session)
    tid = env.tenant.id
    with pytest.raises(RolloutError):
        start_canary(session, tid, actor="u", default_model="haiku-x")  # nothing to test
    with pytest.raises(RolloutError):
        start_canary(session, tid, actor="u", candidate_prompt_version="nope", default_model="m")
    with pytest.raises(RolloutError):  # identical to the stable version
        start_canary(session, tid, actor="u", candidate_prompt_version=PROMPT_VERSION,
                     default_model="m")  # fmt: skip
    with pytest.raises(RolloutError):
        start_canary(session, tid, actor="u", candidate_prompt_version=V2, weight_bp=0,
                     default_model="m")  # fmt: skip
    row = start_canary(session, tid, actor="u1", candidate_prompt_version=V2, default_model="m")
    assert (row.weight_bp, row.estado) == (500, "ativo")  # default 5%
    log = session.scalars(select(AuditLog).where(AuditLog.acao == "ai_canary_started")).one()
    assert log.actor == "u1" and (log.detalhes or {})["candidata"] == f"{V2}@m"


def test_weight_changes_are_explicit_and_audited(session: Session, with_v2: None) -> None:
    env = Env(session)
    tid = env.tenant.id
    with pytest.raises(RolloutError):
        set_weight(session, tid, actor="u", weight_bp=100)  # no canary yet
    start_canary(session, tid, actor="u", candidate_prompt_version=V2, default_model="m")
    set_weight(session, tid, actor="u", weight_bp=2000)
    log = session.scalars(select(AuditLog).where(AuditLog.acao == "ai_canary_weight")).one()
    assert (log.detalhes or {}) == {"de_bp": 500, "para_bp": 2000}
    with pytest.raises(RolloutError):
        set_weight(session, tid, actor="u", weight_bp=10_001)


def test_a_reverted_canary_cannot_be_raised_without_starting_it_again(
    session: Session, with_v2: None
) -> None:
    env = Env(session)
    row = start_canary(session, env.tenant.id, actor="u", candidate_prompt_version=V2,
                       default_model="m")  # fmt: skip
    row.estado, row.weight_bp = "revertido", 0
    with pytest.raises(RolloutError):
        set_weight(session, env.tenant.id, actor="u", weight_bp=500)
    again = start_canary(session, env.tenant.id, actor="u", candidate_prompt_version=V2,
                         default_model="m")  # fmt: skip
    assert again.estado == "ativo" and again.revertido_em is None


# -- resolution ------------------------------------------------------------------------------
def test_no_rollout_or_zero_weight_always_serves_the_stable_version(
    session: Session, with_v2: None
) -> None:
    env = Env(session)
    rid = uuid.uuid4()
    r = resolve_version(session, env.tenant.id, rid, default_model="haiku-x")
    assert (r.arm, r.version.prompt_version, r.version.model) == (STABLE, PROMPT_VERSION, "haiku-x")
    row = start_canary(session, env.tenant.id, actor="u", candidate_prompt_version=V2,
                       default_model="haiku-x")  # fmt: skip
    row.weight_bp = 0
    assert resolve_version(session, env.tenant.id, rid, default_model="haiku-x").arm == STABLE


def test_the_same_request_is_always_routed_the_same_way(session: Session, with_v2: None) -> None:
    env = Env(session)
    start_canary(session, env.tenant.id, actor="u", candidate_prompt_version=V2, weight_bp=5000,
                 default_model="haiku-x")  # fmt: skip
    for _ in range(20):
        rid = uuid.uuid4()
        arms = {resolve_version(session, env.tenant.id, rid, default_model="haiku-x").arm
                for _ in range(5)}  # fmt: skip
        assert len(arms) == 1


def test_an_unknown_candidate_prompt_serves_stable(session: Session, with_v2: None) -> None:
    env = Env(session)
    row = start_canary(session, env.tenant.id, actor="u", candidate_prompt_version=V2,
                       weight_bp=10_000, default_model="haiku-x")  # fmt: skip
    row.candidate_prompt_version = "removida"  # shipped code no longer has it
    r = resolve_version(session, env.tenant.id, uuid.uuid4(), default_model="haiku-x")
    assert r.arm == STABLE


# -- the pipeline ------------------------------------------------------------------------------
def test_candidate_traffic_uses_its_prompt_and_model_and_is_recorded(
    session: Session, with_v2: None
) -> None:
    env = Env(session)
    start_canary(session, env.tenant.id, actor="u", candidate_prompt_version=V2,
                 candidate_model="sonnet-x", weight_bp=10_000, default_model="haiku-x")  # fmt: skip
    provider = FakeLLMProvider([ok_call(extraction(service_profile_id=str(env.pintura.id)))])
    req = env.message(TEXT)
    assert analyze(env, req, provider) == "awaiting_review"
    assert provider.calls[0]["model"] == "sonnet-x"
    assert "Versão candidata de teste" in provider.calls[0]["system"]
    call = session.scalars(select(LlmCall)).one()
    assert (call.rollout_arm, call.prompt_version, call.modelo) == (CANDIDATE, V2, "sonnet-x")
    refresh(session, req)
    assert (req.extracted or {})["ai_version"] == {
        "arm": CANDIDATE, "prompt_version": V2, "model": "sonnet-x",
    }  # fmt: skip


def test_stable_traffic_is_unchanged_and_tagged(session: Session, with_v2: None) -> None:
    env = Env(session)
    start_canary(session, env.tenant.id, actor="u", candidate_prompt_version=V2, weight_bp=1,
                 default_model="haiku-x")  # fmt: skip
    provider = FakeLLMProvider([ok_call(extraction(service_profile_id=str(env.pintura.id)))])
    req = env.message(TEXT)
    analyze(env, req, provider)
    assert provider.calls[0]["system"] == SYSTEM_PROMPT and provider.calls[0]["model"] == "haiku-x"
    call = session.scalars(select(LlmCall)).one()
    assert (call.rollout_arm, call.prompt_version) == (STABLE, PROMPT_VERSION)


def test_both_versions_receive_traffic_at_a_mixed_weight(session: Session, with_v2: None) -> None:
    env = Env(session)
    start_canary(session, env.tenant.id, actor="u", candidate_prompt_version=V2, weight_bp=5000,
                 default_model="haiku-x")  # fmt: skip
    provider = FakeLLMProvider([ok_call(extraction(service_profile_id=str(env.pintura.id)))])
    for _ in range(40):
        analyze(env, env.message(TEXT), provider)
    arms = [c.rollout_arm for c in session.scalars(select(LlmCall))]
    assert 8 <= arms.count(CANDIDATE) <= 32 and arms.count(STABLE) >= 8


@pytest.mark.parametrize("weight", [0, 10_000])
def test_fiscal_rules_are_identical_in_both_arms(
    session: Session, with_v2: None, weight: int
) -> None:
    """The candidate cannot invent a profile or skip the amount cross-check (rules 4, 5, 9)."""
    env = Env(session)
    row = start_canary(session, env.tenant.id, actor="u", candidate_prompt_version=V2,
                       default_model="haiku-x")  # fmt: skip
    row.weight_bp = weight
    # an id that is not one of the client's profiles and a service nobody registered
    foreign = extraction(service_profile_id=str(uuid.uuid4()), service_profile_hint="jurídica",
                         amount="800.00")  # fmt: skip
    req = env.message("preciso de uma nota de R$ 800,00 de consultoria jurídica")
    analyze(env, req, FakeLLMProvider([ok_call(foreign)]))
    refresh(session, req)
    assert req.status == "needs_human" and req.review_notes == "Serviço sem perfil cadastrado"
    # amount cross-check: the model says 999 but the text says 1500
    req2 = env.message(TEXT)
    wrong = extraction(service_profile_id=str(env.pintura.id), amount="999.00")
    analyze(env, req2, FakeLLMProvider([ok_call(wrong)]))
    refresh(session, req2)
    assert req2.status == "needs_human" and any(
        "Divergência" in a for a in (req2.extracted or {})["alerts"]
    )


# -- report per version ------------------------------------------------------------------------
PRICES = parse_pricing(
    {"models": {"m": [{"effective_from": "2026-01-01", "input_usd_per_mtok": 1,
                       "output_usd_per_mtok": 5}]}}
)  # fmt: skip


def test_version_report_shows_error_rate_and_cost_side_by_side(session: Session) -> None:
    env = Env(session)

    def add(arm: str, prompt: str, status: str, n: int) -> None:
        for _ in range(n):
            session.add(LlmCall(tenant_id=env.tenant.id, provider="anthropic", modelo="m",
                                input_tokens=1000, output_tokens=500, status=status,
                                prompt_version=prompt, rollout_arm=arm))  # fmt: skip

    add(STABLE, "v1", "ok", 95)
    add(STABLE, "v1", RATE_LIMITED, 5)
    add(CANDIDATE, V2, "ok", 6)
    add(CANDIDATE, V2, "invalid_output", 4)
    add(CANDIDATE, V2, "auth_error", 3)  # a rejected key is not the version's fault
    session.flush()
    stable, candidate = version_report(session, env.tenant.id, PRICES)
    assert (stable.arm, stable.calls, stable.errors, stable.error_rate) == (
        STABLE, 100, 5, Decimal("0.0500"),
    )  # fmt: skip
    assert (candidate.arm, candidate.calls, candidate.errors) == (CANDIDATE, 13, 4)
    assert candidate.error_rate == (Decimal(4) / 13).quantize(Decimal("0.0001"))
    assert stable.cost_per_call_usd == Decimal("0.003500")


def test_migration_0010_round_trip(empty_db_url: str) -> None:
    from alembic import command
    from sqlalchemy import create_engine, inspect

    from tests.integration.conftest import alembic_config

    cfg = alembic_config(empty_db_url)
    command.upgrade(cfg, "head")
    engine = create_engine(empty_db_url)
    assert "ai_rollouts" in inspect(engine).get_table_names()
    assert "rollout_arm" in {c["name"] for c in inspect(engine).get_columns("llm_calls")}
    command.downgrade(cfg, "0009")
    assert "ai_rollouts" not in inspect(engine).get_table_names()
    assert "rollout_arm" not in {c["name"] for c in inspect(engine).get_columns("llm_calls")}
    command.upgrade(cfg, "head")
    engine.dispose()


def test_one_rollout_per_office(session: Session) -> None:
    from sqlalchemy.exc import IntegrityError

    env = Env(session)
    session.add(AiRollout(tenant_id=env.tenant.id, weight_bp=0))
    session.flush()
    session.add(AiRollout(tenant_id=env.tenant.id, weight_bp=0))
    with pytest.raises(IntegrityError):
        session.flush()
