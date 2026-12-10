"""Deterministic fault injection around any ``LLMProvider`` (tests and experiments only).

With a fixed seed and rate the same calls fail in the same way on every run. The injected status
values are the real ones (``RATE_LIMITED``, ``CONNECTION_ERROR``, ``INVALID_OUTPUT``, ``REFUSAL``),
so the pipeline handles them exactly as it handles a real failure. Never active in production.
"""

import random
from collections import Counter
from dataclasses import replace

from core.ai.provider import (
    CONNECTION_ERROR,
    INVALID_OUTPUT,
    RATE_LIMITED,
    REFUSAL,
    KeyCheck,
    LLMProvider,
    ProviderCall,
    ProviderFactory,
)

# fault kinds
RATE_LIMIT = "rate_limit"  # HTTP 429
TIMEOUT = "timeout"
BAD_OUTPUT = "invalid_output"
REFUSED = "refusal"
SLOW = "latency"  # the call succeeds but reports extra latency (simulated, nothing sleeps)
ALL_KINDS = (RATE_LIMIT, TIMEOUT, BAD_OUTPUT, REFUSED, SLOW)
ALLOWED_ENVS = frozenset({"dev", "test"})


class FaultInjectionForbiddenError(ValueError):
    """Fault injection was requested in an environment where it must never run."""


def ensure_allowed(app_env: str, rate: float) -> None:
    if rate > 0 and app_env not in ALLOWED_ENVS:
        raise FaultInjectionForbiddenError(
            f"FAULT_INJECTION_RATE só pode ser usado com APP_ENV em {sorted(ALLOWED_ENVS)} "
            f"(atual: '{app_env}')"
        )


class FaultInjectingProvider:
    """Wraps ``inner``; on each ``extract`` fails with probability ``rate`` (seeded)."""

    def __init__(
        self,
        inner: LLMProvider,
        *,
        rate: float,
        seed: int,
        kinds: tuple[str, ...] = ALL_KINDS,
        extra_latency_ms: int = 5000,
    ) -> None:
        if not 0.0 <= rate <= 1.0:
            raise ValueError("rate deve estar entre 0 e 1")
        unknown = set(kinds) - set(ALL_KINDS)
        if unknown or not kinds:
            raise ValueError(f"tipos de falha inválidos: {sorted(unknown) or 'nenhum'}")
        self._inner = inner
        self._rate = rate
        self._kinds = kinds
        self._extra_latency_ms = extra_latency_ms
        self._rng = random.Random(seed)  # noqa: S311 - reproducibility, not security
        self.injected: Counter[str] = Counter()
        self.calls = 0

    def extract(
        self, *, model: str, system: str, user: str, effort: str, max_tokens: int
    ) -> ProviderCall:
        self.calls += 1
        draw = self._rng.random()
        kind = self._rng.choice(self._kinds)  # always drawn: the sequence ignores the outcome
        if draw >= self._rate:
            return self._inner.extract(
                model=model, system=system, user=user, effort=effort, max_tokens=max_tokens
            )
        self.injected[kind] += 1
        if kind == SLOW:
            real = self._inner.extract(
                model=model, system=system, user=user, effort=effort, max_tokens=max_tokens
            )
            return replace(real, latency_ms=real.latency_ms + self._extra_latency_ms)
        if kind == RATE_LIMIT:
            return ProviderCall(RATE_LIMITED, model, error="injetado: 429 limite de taxa")
        if kind == TIMEOUT:
            return ProviderCall(CONNECTION_ERROR, model, error="injetado: timeout")
        if kind == BAD_OUTPUT:
            return ProviderCall(INVALID_OUTPUT, model, error="injetado: saída inválida")
        return ProviderCall(REFUSAL, model, error="injetado: recusa do modelo")

    def check_key(self, model: str) -> KeyCheck:
        return self._inner.check_key(model)  # key checks are never faulted


def with_fault_injection(
    factory: ProviderFactory, *, app_env: str, rate: float, seed: int
) -> ProviderFactory:
    """The factory unchanged when ``rate`` is 0; otherwise wraps each provider it makes."""
    ensure_allowed(app_env, rate)
    if rate <= 0:
        return factory
    return lambda key: FaultInjectingProvider(factory(key), rate=rate, seed=seed)
