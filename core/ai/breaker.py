"""Circuit breaker for the AI provider (closed → open → half-open → closed).

Counts only *provider* failures (rate limit, connection/timeout, 5xx). Authentication, invalid
output and refusal mean the provider answered, so they never open the breaker. While open, the
caller does not call the AI at all: the request goes to the manager as ``needs_human``.

The state lives in a store shared by all workers (Redis in production). If the store itself
fails the breaker lets the call through (fail closed on the breaker, not on the business), so a
Redis problem can never stop requests from being processed.
"""

import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol, TypeVar

from core.ai.provider import (
    CIRCUIT_OPEN,
    TRANSIENT,
    KeyCheck,
    LLMProvider,
    ProviderCall,
)

logger = logging.getLogger(__name__)

CLOSED = "closed"
OPEN = "open"
HALF_OPEN = "half_open"

T = TypeVar("T")


@dataclass
class BreakerState:
    state: str = CLOSED
    failures: list[float] = field(default_factory=list)  # timestamps inside the window
    opened_at: float | None = None  # last time it (re)opened: the cooldown starts here
    first_opened_at: float | None = None  # first opening of this outage (time to recover)
    probe_started_at: float | None = None  # a half-open trial call is in flight since then
    diverted: int = 0  # requests turned away during this outage


@dataclass(frozen=True)
class Transition:
    old: str
    new: str
    at: float
    open_for_s: float | None = None  # on closing: how long the outage lasted
    diverted: int = 0  # on closing: requests turned away meanwhile


class BreakerStore(Protocol):
    def transact(self, fn: Callable[[BreakerState], T]) -> T:
        """Run ``fn`` on the current state atomically and persist the (mutated) state."""
        ...


class InMemoryBreakerStore:
    def __init__(self) -> None:
        self._state = BreakerState()
        self._lock = threading.Lock()

    def transact(self, fn: Callable[[BreakerState], T]) -> T:
        with self._lock:
            return fn(self._state)


class RedisBreakerStore:
    """One JSON value per key, guarded by a Redis lock so workers never interleave updates."""

    TTL_SECONDS = 3600

    def __init__(self, redis: Any, key: str) -> None:
        self._redis = redis
        self._key = f"ai:breaker:{key}"

    def transact(self, fn: Callable[[BreakerState], T]) -> T:
        with self._redis.lock(self._key + ":lock", timeout=5, blocking_timeout=2):
            raw = self._redis.get(self._key)
            state = BreakerState(**json.loads(raw)) if raw else BreakerState()
            result = fn(state)
            self._redis.set(self._key, json.dumps(asdict(state)), ex=self.TTL_SECONDS)
            return result


class CircuitBreaker:
    def __init__(
        self,
        store: BreakerStore,
        *,
        threshold: int = 5,
        window_s: float = 60.0,
        cooldown_s: float = 30.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if threshold < 1 or window_s <= 0 or cooldown_s <= 0:
            raise ValueError("parâmetros do breaker inválidos")
        self._store = store
        self._threshold = threshold
        self._window = window_s
        self._cooldown = cooldown_s
        self._clock = clock
        self.transitions: list[Transition] = []  # drained by the caller to audit them

    # -- helpers -------------------------------------------------------------------------
    def _move(self, s: BreakerState, new: str, now: float) -> None:
        old = s.state
        open_for = diverted = None
        if new == CLOSED:
            open_for = (now - s.first_opened_at) if s.first_opened_at is not None else None
            diverted = s.diverted
            s.failures.clear()
            s.opened_at = s.first_opened_at = s.probe_started_at = None
            s.diverted = 0
        elif new == OPEN:
            s.opened_at = now
            s.probe_started_at = None
            if s.first_opened_at is None:
                s.first_opened_at = now
        elif new == HALF_OPEN:
            s.probe_started_at = now
        s.state = new
        self.transitions.append(Transition(old, new, now, open_for, diverted or 0))

    def _safe(self, fn: Callable[[BreakerState], T], default: T) -> T:
        try:
            return self._store.transact(fn)
        except Exception:  # the breaker must never stop the business: let the call through
            logger.warning("circuit breaker store unavailable; letting the call through")
            return default

    # -- API -----------------------------------------------------------------------------
    def allow(self) -> bool:
        def run(s: BreakerState) -> bool:
            now = self._clock()
            if s.state == CLOSED:
                return True
            if s.state == OPEN:
                if s.opened_at is not None and now - s.opened_at >= self._cooldown:
                    self._move(s, HALF_OPEN, now)  # this caller is the single trial call
                    return True
                s.diverted += 1
                return False
            # half-open: one trial at a time; a trial that vanished (crash) expires after a cooldown
            if s.probe_started_at is not None and now - s.probe_started_at < self._cooldown:
                s.diverted += 1
                return False
            s.probe_started_at = now
            return True

        return self._safe(run, True)

    def record_success(self) -> None:
        def run(s: BreakerState) -> None:
            if s.state == HALF_OPEN:
                self._move(s, CLOSED, self._clock())

        self._safe(run, None)

    def record_failure(self) -> None:
        def run(s: BreakerState) -> None:
            now = self._clock()
            if s.state == HALF_OPEN:
                self._move(s, OPEN, now)
            elif s.state == CLOSED:
                s.failures = [t for t in s.failures if now - t < self._window] + [now]
                if len(s.failures) >= self._threshold:
                    self._move(s, OPEN, now)

        self._safe(run, None)

    def current(self) -> str:
        return self._safe(lambda s: s.state, CLOSED)

    def drain_transitions(self) -> list[Transition]:
        out, self.transitions = self.transitions, []
        return out


class BreakerProvider:
    """``LLMProvider`` wrapper: open → ``CIRCUIT_OPEN`` without touching the inner provider."""

    def __init__(self, inner: LLMProvider, breaker: CircuitBreaker) -> None:
        self._inner = inner
        self.breaker = breaker

    def extract(
        self, *, model: str, system: str, user: str, effort: str, max_tokens: int
    ) -> ProviderCall:
        if not self.breaker.allow():
            return ProviderCall(CIRCUIT_OPEN, model, error="circuito da IA aberto")
        call = self._inner.extract(
            model=model, system=system, user=user, effort=effort, max_tokens=max_tokens
        )
        if call.status in TRANSIENT:
            self.breaker.record_failure()
        else:  # ok, invalid output, refusal, auth: the provider did answer
            self.breaker.record_success()
        return call

    def check_key(self, model: str) -> KeyCheck:
        return self._inner.check_key(model)


__all__ = [
    "CLOSED", "HALF_OPEN", "OPEN", "BreakerProvider", "BreakerState", "BreakerStore",
    "CircuitBreaker", "InMemoryBreakerStore", "RedisBreakerStore", "Transition",
]  # fmt: skip
