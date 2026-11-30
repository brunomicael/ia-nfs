"""RtcCalculator: informational CBS/IBS preview by the official Calculadora RTC (Receita Federal).

The preview never changes the DPS, the draft, the approval or the request status; a failure only
means "prévia indisponível". Implementations:

- ``SimplesNacionalRtcClient`` (``modules.rtc.http_client``): the pinned Simples calculator;
- ``NullRtcCalculator``: no calculator (not configured, tests);
- ``RegimeRegularRtcClient``: declared only; the regular-regime calculator is out of the MVP.
"""

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

Status = Literal["ok", "erro", "indisponivel"]


@dataclass(frozen=True)
class RtcResult:
    status: Status
    response: dict[str, Any] | None = None
    versao_app: str | None = None
    versao_base: str | None = None
    mensagem: str | None = None  # why it is "erro"/"indisponivel"
    http_status: int | None = None


class RtcCalculator(Protocol):
    def calculate(self, payload: dict[str, Any]) -> RtcResult:
        """Calculate one operation. Never raises for communication problems: returns a result."""
        ...


@dataclass
class NullRtcCalculator:
    motivo: str = "Calculadora RTC não configurada (RTC_SIMPLES_URL)"

    def calculate(self, payload: dict[str, Any]) -> RtcResult:
        return RtcResult("indisponivel", mensagem=self.motivo)


class RegimeRegularRtcClient:
    """Calculadora RTC – Regime Regular: out of the MVP (CLAUDE.md 9.3.1)."""

    def calculate(self, payload: dict[str, Any]) -> RtcResult:
        raise NotImplementedError("Calculadora RTC – Regime Regular fora do escopo do MVP")


@dataclass
class FakeRtcCalculator:
    """Scriptable double: ``result`` is returned, or raised when it is an exception."""

    result: RtcResult | Exception = field(
        default_factory=lambda: RtcResult(
            "ok", response={"objetos": [], "total": {}}, versao_app="1.0.2", versao_base="V0074"
        )
    )
    received: list[dict[str, Any]] = field(default_factory=list)

    def calculate(self, payload: dict[str, Any]) -> RtcResult:
        self.received.append(payload)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result
