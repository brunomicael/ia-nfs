from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest

from core.ai.provider import (
    API_ERROR,
    AUTH_ERROR,
    CONNECTION_ERROR,
    INVALID_OUTPUT,
    MAX_TOKENS,
    OK,
    RATE_LIMITED,
    REFUSAL,
    AnthropicProvider,
)
from core.ai.schemas import Extraction

EXTRACTION = Extraction.model_validate(
    dict(intent="emitir_nota_fiscal", service_profile_id=None, service_profile_hint="pintura",
         amount="1500.00", description_extra=None, tomador={"nome": None}, competence=None,
         missing_fields=[], confidence=0.9, summary_for_manager="ok")
)  # fmt: skip
REQ = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def status_error(cls: type[anthropic.APIStatusError], code: int) -> anthropic.APIStatusError:
    return cls("falhou", response=httpx2.Response(code, request=REQ), body=None)


class FakeClient:
    def __init__(self, result: Any = None, error: Exception | None = None) -> None:
        self.result, self.error = result, error
        self.kwargs: dict[str, Any] = {}
        self.messages = SimpleNamespace(parse=self._parse)
        self.models = SimpleNamespace(retrieve=self._retrieve)

    def _parse(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return self.result

    def _retrieve(self, model: str) -> Any:
        if self.error:
            raise self.error
        return SimpleNamespace(id=model)


def message(stop: str = "end_turn", parsed: Any = EXTRACTION, i: int = 120, o: int = 40) -> Any:
    return SimpleNamespace(
        stop_reason=stop,
        parsed_output=parsed,
        usage=SimpleNamespace(input_tokens=i, output_tokens=o),
    )


def call(client: FakeClient):  # type: ignore[no-untyped-def]
    provider = AnthropicProvider("sk-ant-x", client=client)
    return provider.extract(
        model="claude-haiku-5-5", system="S", user="U", effort="low", max_tokens=4096
    )


def test_success_returns_extraction_tokens_and_safe_parameters() -> None:
    client = FakeClient(message())
    result = call(client)
    assert result.status == OK and result.extraction == EXTRACTION
    assert (result.input_tokens, result.output_tokens) == (120, 40) and result.latency_ms >= 0
    kw = client.kwargs
    assert kw["model"] == "claude-haiku-5-5" and kw["max_tokens"] == 4096
    assert kw["output_format"] is Extraction and kw["output_config"] == {"effort": "low"}
    assert kw["messages"] == [{"role": "user", "content": "U"}] and kw["system"] == "S"
    for forbidden in ("temperature", "top_p", "top_k", "tool_choice", "thinking"):
        assert (
            forbidden not in kw
        )  # sampling params are 400 on the 5.5 models; no prefill/forced tool


def test_refusal_and_truncation_are_failures_with_tokens() -> None:
    refused = call(FakeClient(message("refusal", None)))
    assert refused.status == REFUSAL and refused.extraction is None and refused.input_tokens == 120
    truncated = call(FakeClient(message("max_tokens", None)))
    assert truncated.status == MAX_TOKENS


def test_missing_structured_output_is_invalid() -> None:
    assert call(FakeClient(message(parsed=None))).status == INVALID_OUTPUT


def test_pydantic_error_is_invalid_output() -> None:
    try:
        Extraction.model_validate({})
    except Exception as exc:  # noqa: BLE001
        err = exc
    assert call(FakeClient(error=err)).status == INVALID_OUTPUT


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (status_error(anthropic.AuthenticationError, 401), AUTH_ERROR),
        (status_error(anthropic.PermissionDeniedError, 403), AUTH_ERROR),
        (status_error(anthropic.RateLimitError, 429), RATE_LIMITED),
        (status_error(anthropic.InternalServerError, 500), API_ERROR),
        (status_error(anthropic.BadRequestError, 400), API_ERROR),
        (anthropic.APIConnectionError(request=REQ), CONNECTION_ERROR),
        (anthropic.APITimeoutError(request=REQ), CONNECTION_ERROR),
    ],
)
def test_api_errors_are_classified_without_leaking_the_key(exc: Exception, expected: str) -> None:
    result = call(FakeClient(error=exc))
    assert result.status == expected and result.extraction is None
    assert "sk-ant" not in (result.error or "")


@pytest.mark.parametrize(
    ("exc", "valid", "fragment"),
    [
        (None, True, ""),
        (status_error(anthropic.AuthenticationError, 401), False, "recusada"),
        (status_error(anthropic.NotFoundError, 404), False, "não encontrado"),
        (anthropic.APIConnectionError(request=REQ), False, "contatar"),
        (status_error(anthropic.RateLimitError, 429), False, "Limite"),
    ],
)
def test_check_key(exc: Exception | None, valid: bool, fragment: str) -> None:
    check = AnthropicProvider("k", client=FakeClient(error=exc)).check_key("claude-haiku-5-5")
    assert check.valid is valid and fragment in (check.error or "")
