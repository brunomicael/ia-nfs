"""LLM boundary: a Protocol, the Anthropic implementation and a scripted fake for tests."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol, cast

import anthropic
from pydantic import ValidationError

from core.ai.schemas import Extraction

# ProviderCall.status values
OK = "ok"
INVALID_OUTPUT = "invalid_output"
REFUSAL = "refusal"
MAX_TOKENS = "max_tokens"
AUTH_ERROR = "auth_error"
RATE_LIMITED = "rate_limited"
API_ERROR = "api_error"
CONNECTION_ERROR = "connection_error"
CIRCUIT_OPEN = "circuit_open"  # the breaker refused the call; never reaches the API
TRANSIENT = {RATE_LIMITED, API_ERROR, CONNECTION_ERROR}


@dataclass(frozen=True)
class ProviderCall:
    status: str
    model: str
    extraction: Extraction | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    error: str | None = None
    model_id: str | None = None  # model reported by the API (may differ from the alias asked)


@dataclass(frozen=True)
class KeyCheck:
    valid: bool
    error: str | None = None


class LLMProvider(Protocol):
    def extract(
        self, *, model: str, system: str, user: str, effort: str, max_tokens: int
    ) -> ProviderCall: ...

    def check_key(self, model: str) -> KeyCheck: ...


ProviderFactory = Callable[[str], LLMProvider]


def _describe(exc: Exception) -> str:
    message = getattr(exc, "message", None) or str(exc)
    return f"{type(exc).__name__}: {message}"[:500]


class AnthropicProvider:
    """Calls the Claude API with the office's own key (BYOK).

    No sampling parameters are sent (temperature/top_p/top_k are rejected with 400 by the 5.5
    models); depth is controlled with ``effort``. The SDK retries 408/409/429/5xx with backoff.
    """

    def __init__(
        self, api_key: str, *, client: Any = None, max_retries: int = 3, timeout: float = 60.0
    ) -> None:
        self._client = client or anthropic.Anthropic(
            api_key=api_key, max_retries=max_retries, timeout=timeout
        )

    def extract(
        self, *, model: str, system: str, user: str, effort: str, max_tokens: int
    ) -> ProviderCall:
        started = time.perf_counter()

        def elapsed() -> int:
            return int((time.perf_counter() - started) * 1000)

        try:
            message = self._client.messages.parse(
                model=model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_format=Extraction,
                output_config=cast(Any, {"effort": effort}),
            )
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
            return ProviderCall(AUTH_ERROR, model, latency_ms=elapsed(), error=_describe(exc))
        except anthropic.RateLimitError as exc:
            return ProviderCall(RATE_LIMITED, model, latency_ms=elapsed(), error=_describe(exc))
        except anthropic.APIConnectionError as exc:  # includes timeouts
            return ProviderCall(CONNECTION_ERROR, model, latency_ms=elapsed(), error=_describe(exc))
        except anthropic.APIStatusError as exc:
            return ProviderCall(API_ERROR, model, latency_ms=elapsed(), error=_describe(exc))
        except ValidationError as exc:
            return ProviderCall(INVALID_OUTPUT, model, latency_ms=elapsed(), error=str(exc)[:500])

        usage = getattr(message, "usage", None)
        tin = int(getattr(usage, "input_tokens", 0) or 0)
        tout = int(getattr(usage, "output_tokens", 0) or 0)
        stop = getattr(message, "stop_reason", None)
        reported = getattr(message, "model", None)
        model_id = reported if isinstance(reported, str) else None
        if stop == "refusal":
            return ProviderCall(
                REFUSAL, model, input_tokens=tin, output_tokens=tout,
                latency_ms=elapsed(), error="recusa do modelo", model_id=model_id,
            )  # fmt: skip
        if stop == "max_tokens":
            return ProviderCall(
                MAX_TOKENS, model, input_tokens=tin, output_tokens=tout,
                latency_ms=elapsed(), error="resposta truncada", model_id=model_id,
            )  # fmt: skip
        parsed = getattr(message, "parsed_output", None)
        if not isinstance(parsed, Extraction):
            return ProviderCall(
                INVALID_OUTPUT, model, input_tokens=tin, output_tokens=tout,
                latency_ms=elapsed(), error="sem saída estruturada", model_id=model_id,
            )  # fmt: skip
        return ProviderCall(
            OK, model, extraction=parsed, input_tokens=tin, output_tokens=tout,
            latency_ms=elapsed(), model_id=model_id,
        )  # fmt: skip

    def check_key(self, model: str) -> KeyCheck:
        """Free check (no tokens): the key must be accepted and the model must exist."""
        try:
            self._client.models.retrieve(model)
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
            return KeyCheck(False, "Chave recusada pela Anthropic (inválida ou sem permissão)")
        except anthropic.NotFoundError:
            return KeyCheck(False, f"Modelo '{model}' não encontrado para esta chave")
        except anthropic.RateLimitError:
            return KeyCheck(False, "Limite de requisições da Anthropic atingido; tente novamente")
        except anthropic.APIConnectionError:
            return KeyCheck(False, "Não foi possível contatar a Anthropic; tente novamente")
        except anthropic.APIStatusError as exc:
            return KeyCheck(False, f"Erro da Anthropic: {_describe(exc)}")
        return KeyCheck(True)


def anthropic_provider_factory(api_key: str) -> LLMProvider:
    return AnthropicProvider(api_key)


class FakeLLMProvider:
    """Scripted provider: each ``extract`` pops the next ProviderCall (or returns the last)."""

    def __init__(
        self, script: list[ProviderCall] | None = None, key_check: KeyCheck | None = None
    ) -> None:
        self.script = list(script or [])
        self.key_check = key_check or KeyCheck(True)
        self.calls: list[dict[str, Any]] = []

    def extract(
        self, *, model: str, system: str, user: str, effort: str, max_tokens: int
    ) -> ProviderCall:
        self.calls.append(
            {
                "model": model,
                "system": system,
                "user": user,
                "effort": effort,
                "max_tokens": max_tokens,
            }
        )
        if not self.script:
            raise AssertionError("FakeLLMProvider: no scripted response left")
        call = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        return ProviderCall(
            call.status, model, call.extraction, call.input_tokens, call.output_tokens,
            call.latency_ms, call.error, call.model_id or model,
        )  # fmt: skip

    def check_key(self, model: str) -> KeyCheck:
        self.calls.append({"check_key": model})
        return self.key_check


def ok_call(
    extraction: Extraction, input_tokens: int = 100, output_tokens: int = 50
) -> ProviderCall:
    """Test helper."""
    return ProviderCall(OK, "scripted", extraction, input_tokens, output_tokens, 5)
