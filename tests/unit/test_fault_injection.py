from collections import Counter

import pytest

from core.ai.faults import (
    ALL_KINDS,
    BAD_OUTPUT,
    RATE_LIMIT,
    REFUSED,
    SLOW,
    TIMEOUT,
    FaultInjectingProvider,
    FaultInjectionForbiddenError,
    with_fault_injection,
)
from core.ai.provider import (
    CONNECTION_ERROR,
    INVALID_OUTPUT,
    OK,
    RATE_LIMITED,
    REFUSAL,
    FakeLLMProvider,
    KeyCheck,
    ok_call,
)
from core.ai.schemas import Extraction
from core.config import Settings


def make_extraction() -> Extraction:
    return Extraction.model_validate(
        dict(intent="emitir_nota_fiscal", service_profile_id=None, service_profile_hint=None,
             amount="1500.00", description_extra=None, tomador={"nome": None}, competence=None,
             missing_fields=[], confidence=0.93, summary_for_manager="ok")
    )  # fmt: skip


def inner() -> FakeLLMProvider:
    return FakeLLMProvider([ok_call(make_extraction())])


def run(provider: FaultInjectingProvider, n: int) -> list[str]:
    return [
        provider.extract(model="m", system="s", user="u", effort="low", max_tokens=10).status
        for _ in range(n)
    ]


def test_same_seed_same_sequence() -> None:
    a = run(FaultInjectingProvider(inner(), rate=0.5, seed=42), 200)
    b = run(FaultInjectingProvider(inner(), rate=0.5, seed=42), 200)
    c = run(FaultInjectingProvider(inner(), rate=0.5, seed=43), 200)
    assert a == b and a != c


def test_rate_zero_never_fails_and_rate_one_always_does() -> None:
    assert set(run(FaultInjectingProvider(inner(), rate=0.0, seed=1), 50)) == {OK}
    always = FaultInjectingProvider(inner(), rate=1.0, seed=1, kinds=(RATE_LIMIT,))
    assert set(run(always, 20)) == {RATE_LIMITED}


def test_rate_is_close_to_configured() -> None:
    provider = FaultInjectingProvider(inner(), rate=0.2, seed=7)
    run(provider, 2000)
    assert 0.17 <= sum(provider.injected.values()) / 2000 <= 0.23


@pytest.mark.parametrize(
    ("kind", "status"),
    [(RATE_LIMIT, RATE_LIMITED), (TIMEOUT, CONNECTION_ERROR), (BAD_OUTPUT, INVALID_OUTPUT),
     (REFUSED, REFUSAL)],
)  # fmt: skip
def test_each_kind_produces_the_real_status(kind: str, status: str) -> None:
    provider = FaultInjectingProvider(inner(), rate=1.0, seed=1, kinds=(kind,))
    call = provider.extract(model="m", system="s", user="u", effort="low", max_tokens=10)
    assert call.status == status and call.extraction is None and "injetado" in (call.error or "")


def test_latency_fault_succeeds_with_extra_latency() -> None:
    provider = FaultInjectingProvider(
        inner(), rate=1.0, seed=1, kinds=(SLOW,), extra_latency_ms=3000
    )
    call = provider.extract(model="m", system="s", user="u", effort="low", max_tokens=10)
    assert call.status == OK and call.latency_ms == 5 + 3000 and call.extraction is not None


def test_failure_does_not_consume_the_inner_provider() -> None:
    wrapped = inner()
    provider = FaultInjectingProvider(wrapped, rate=1.0, seed=1, kinds=(RATE_LIMIT,))
    run(provider, 5)
    assert wrapped.calls == []


def test_all_kinds_appear_over_many_calls() -> None:
    provider = FaultInjectingProvider(inner(), rate=1.0, seed=3)
    run(provider, 500)
    assert set(provider.injected) == set(ALL_KINDS)
    assert provider.injected == Counter(provider.injected)  # a plain counter of what was injected


def test_check_key_is_never_faulted() -> None:
    wrapped = FakeLLMProvider([ok_call(make_extraction())], key_check=KeyCheck(True))
    provider = FaultInjectingProvider(wrapped, rate=1.0, seed=1)
    assert provider.check_key("m") == KeyCheck(True)


def test_invalid_arguments() -> None:
    with pytest.raises(ValueError):
        FaultInjectingProvider(inner(), rate=1.5, seed=1)
    with pytest.raises(ValueError):
        FaultInjectingProvider(inner(), rate=0.5, seed=1, kinds=("nope",))


def test_factory_is_unchanged_at_rate_zero_and_wraps_otherwise() -> None:
    def base(key: str) -> FakeLLMProvider:
        return inner()

    assert with_fault_injection(base, app_env="production", rate=0.0, seed=1) is base
    wrapped = with_fault_injection(base, app_env="dev", rate=0.3, seed=1)
    assert isinstance(wrapped("k"), FaultInjectingProvider)


@pytest.mark.parametrize("env", ["production", "staging", "homolog"])
def test_refused_outside_dev_and_test(env: str) -> None:
    with pytest.raises(FaultInjectionForbiddenError):
        with_fault_injection(lambda k: inner(), app_env=env, rate=0.2, seed=1)
    with pytest.raises(ValueError, match="FAULT_INJECTION_RATE"):
        Settings(
            _env_file=None, database_url="postgresql+psycopg://u:p@h/d", app_env=env,
            session_secret="x", fault_injection_rate=0.2,
        )  # fmt: skip


def test_settings_accept_it_in_dev_and_default_is_off() -> None:
    base = dict(_env_file=None, database_url="postgresql+psycopg://u:p@h/d")
    assert Settings(**base).fault_injection_rate == 0.0  # type: ignore[arg-type]
    assert Settings(**base, fault_injection_rate=0.2).fault_injection_rate == 0.2  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Settings(**base, fault_injection_rate=2)  # type: ignore[arg-type]
