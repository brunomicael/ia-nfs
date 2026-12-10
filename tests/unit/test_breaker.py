import pytest

from core.ai.breaker import (
    CLOSED,
    HALF_OPEN,
    OPEN,
    BreakerProvider,
    CircuitBreaker,
    InMemoryBreakerStore,
)
from core.ai.provider import (
    API_ERROR,
    AUTH_ERROR,
    CIRCUIT_OPEN,
    CONNECTION_ERROR,
    INVALID_OUTPUT,
    OK,
    RATE_LIMITED,
    REFUSAL,
    FakeLLMProvider,
    ProviderCall,
    ok_call,
)
from tests.unit.test_fault_injection import make_extraction


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make(threshold: int = 5, window: float = 60.0, cooldown: float = 30.0):  # type: ignore[no-untyped-def]
    clock = Clock()
    return CircuitBreaker(
        InMemoryBreakerStore(), threshold=threshold, window_s=window, cooldown_s=cooldown,
        clock=clock,
    ), clock  # fmt: skip


def trip(breaker: CircuitBreaker, clock: Clock, n: int = 5) -> None:
    for _ in range(n):
        assert breaker.allow()
        breaker.record_failure()
        clock.now += 1


# -- one test per transition ---------------------------------------------------------------
def test_closed_to_open_at_threshold_inside_window() -> None:
    breaker, clock = make()
    trip(breaker, clock, 4)
    assert breaker.current() == CLOSED
    trip(breaker, clock, 1)
    assert breaker.current() == OPEN
    assert [(t.old, t.new) for t in breaker.transitions] == [(CLOSED, OPEN)]


def test_failures_outside_the_window_do_not_count() -> None:
    breaker, clock = make(threshold=3, window=60)
    for _ in range(2):
        breaker.record_failure()
        clock.now += 1
    clock.now += 100  # the two old failures slide out of the window
    breaker.record_failure()
    assert breaker.current() == CLOSED


def test_open_denies_until_cooldown_then_half_open_allows_one_trial() -> None:
    breaker, clock = make()
    trip(breaker, clock)
    clock.now += 10
    assert not breaker.allow()  # still cooling down
    clock.now += 25  # 35 s after opening: cooldown (30 s) is over
    assert breaker.allow()  # the single trial call
    assert breaker.current() == HALF_OPEN
    assert not breaker.allow()  # nobody else while the trial is in flight


def test_half_open_success_closes_and_reports_the_outage() -> None:
    breaker, clock = make()
    trip(breaker, clock)
    breaker.allow()  # denied (diverted)
    clock.now += 40
    assert breaker.allow()
    breaker.record_success()
    assert breaker.current() == CLOSED
    closed = breaker.transitions[-1]
    assert (closed.old, closed.new) == (HALF_OPEN, CLOSED)
    assert closed.open_for_s is not None and closed.open_for_s >= 40
    assert closed.diverted >= 1
    assert breaker.allow()  # normal traffic again


def test_half_open_failure_reopens_and_restarts_the_cooldown() -> None:
    breaker, clock = make()
    trip(breaker, clock)
    clock.now += 40
    assert breaker.allow()
    breaker.record_failure()
    assert breaker.current() == OPEN
    clock.now += 10
    assert not breaker.allow()  # a new full cooldown applies
    clock.now += 25
    assert breaker.allow()


def test_a_lost_trial_does_not_block_forever() -> None:
    breaker, clock = make()
    trip(breaker, clock)
    clock.now += 40
    assert breaker.allow()  # trial starts and the worker dies: no success/failure is recorded
    clock.now += 31
    assert breaker.allow()  # a new trial is allowed after another cooldown


def test_success_while_closed_changes_nothing() -> None:
    breaker, _ = make()
    breaker.record_success()
    assert breaker.current() == CLOSED and breaker.transitions == []


def test_invalid_parameters() -> None:
    with pytest.raises(ValueError):
        CircuitBreaker(InMemoryBreakerStore(), threshold=0)


def test_store_failure_lets_calls_through() -> None:
    class Broken:
        def transact(self, fn):  # type: ignore[no-untyped-def]
            raise ConnectionError("redis down")

    breaker = CircuitBreaker(Broken())
    assert breaker.allow() is True
    breaker.record_failure()  # must not raise


# -- the provider wrapper --------------------------------------------------------------------
def bad(status: str) -> ProviderCall:
    return ProviderCall(status, "x", error="falha")


@pytest.mark.parametrize("status", [RATE_LIMITED, CONNECTION_ERROR, API_ERROR])
def test_provider_failures_open_the_breaker(status: str) -> None:
    breaker, clock = make(threshold=3)
    wrapped = BreakerProvider(FakeLLMProvider([bad(status)]), breaker)
    for _ in range(3):
        wrapped.extract(model="m", system="s", user="u", effort="low", max_tokens=1)
    assert breaker.current() == OPEN


@pytest.mark.parametrize("status", [AUTH_ERROR, INVALID_OUTPUT, REFUSAL])
def test_auth_invalid_and_refusal_never_open_it(status: str) -> None:
    breaker, _ = make(threshold=2)
    wrapped = BreakerProvider(FakeLLMProvider([bad(status)]), breaker)
    for _ in range(20):
        wrapped.extract(model="m", system="s", user="u", effort="low", max_tokens=1)
    assert breaker.current() == CLOSED


def test_open_breaker_does_not_call_the_inner_provider() -> None:
    breaker, clock = make(threshold=1)
    inner = FakeLLMProvider([bad(RATE_LIMITED)])
    wrapped = BreakerProvider(inner, breaker)
    wrapped.extract(model="m", system="s", user="u", effort="low", max_tokens=1)  # opens
    before = len(inner.calls)
    call = wrapped.extract(model="m", system="s", user="u", effort="low", max_tokens=1)
    assert call.status == CIRCUIT_OPEN and len(inner.calls) == before


def test_recovery_through_the_wrapper() -> None:
    breaker, clock = make(threshold=1, cooldown=30)
    inner = FakeLLMProvider([bad(RATE_LIMITED), ok_call(make_extraction())])
    wrapped = BreakerProvider(inner, breaker)
    wrapped.extract(model="m", system="s", user="u", effort="low", max_tokens=1)
    clock.now += 31
    call = wrapped.extract(model="m", system="s", user="u", effort="low", max_tokens=1)
    assert call.status == OK and breaker.current() == CLOSED
