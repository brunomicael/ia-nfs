"""HTTP client for the pinned Calculadora RTC – Simples Nacional (tag 1.0.2, offline profile).

NFS-e is only calculated by the *não assistido* endpoint in this version (the assisted one covers
NF-e/NFC-e). Contract confirmed against the container: HTTP 200 even when the item has errors (the
item state tells), 422 problem+json for request-level errors (e.g. VSN-015 before 2027), versions
in the ``x-calc-app-version``/``x-calc-db-version`` headers. One retry, only for transport errors
and 5xx; everything else is final. Timeouts are short: the preview must never hold the queue.
"""

import time
from collections.abc import Callable
from typing import Any

import httpx

from modules.rtc.calculator import RtcResult

CALC_PATH = "/api/calculadora/observabilidade/simples-nacional/nao-assistido"
VERSION_PATH = "/api/versao"
VERSION_TTL_S = 600.0
MAX_MESSAGE = 500


def _problem_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        details = [
            f"{e.get('code')}: {e.get('detail') or e.get('title')}"
            for e in body.get("errors") or []
            if isinstance(e, dict)
        ]
        if details:
            return "; ".join(details)[:MAX_MESSAGE]
        text = body.get("detail") or body.get("title")
        if isinstance(text, str) and text.strip():
            return text.strip()[:MAX_MESSAGE]
    return f"A calculadora recusou a operação (HTTP {response.status_code})"


class SimplesNacionalRtcClient:
    def __init__(
        self,
        base_url: str,
        timeout: float = 5.0,
        *,
        sleep: Callable[[float], None] = time.sleep,
        retry_delay: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._timeout = timeout
        self._sleep = sleep
        self._retry_delay = retry_delay
        self._clock = clock
        self._version: tuple[float, str | None, str | None] | None = None

    def version(self) -> tuple[str | None, str | None]:
        """(versaoApp, versaoDb) from ``GET /api/versao``, cached; (None, None) when unreachable."""
        now = self._clock()
        if self._version is not None and now - self._version[0] < VERSION_TTL_S:
            return self._version[1], self._version[2]
        try:
            body = httpx.get(self._base + VERSION_PATH, timeout=self._timeout).json()
            app, db = body.get("versaoApp"), body.get("versaoDb")
        except (httpx.HTTPError, ValueError, AttributeError):
            return None, None
        self._version = (now, app, db)
        return app, db

    def calculate(self, payload: dict[str, Any]) -> RtcResult:
        last = "A calculadora não respondeu"
        status: int | None = None
        for attempt in range(2):
            if attempt:
                self._sleep(self._retry_delay)
            try:
                response = httpx.post(self._base + CALC_PATH, json=payload, timeout=self._timeout)
            except httpx.TimeoutException:
                last, status = "A calculadora não respondeu a tempo", None
                continue
            except httpx.HTTPError:
                last, status = "Não foi possível conectar à calculadora", None
                continue
            if response.status_code >= 500:
                last, status = (
                    f"Calculadora indisponível (HTTP {response.status_code})",
                    (response.status_code),
                )
                continue
            app = response.headers.get("x-calc-app-version")
            db = response.headers.get("x-calc-db-version")
            if response.status_code != 200:
                return RtcResult("erro", mensagem=_problem_message(response),
                                 http_status=response.status_code, versao_app=app,
                                 versao_base=db)  # fmt: skip
            try:
                body = response.json()
            except ValueError:
                return RtcResult("erro", mensagem="Resposta da calculadora não é JSON",
                                 http_status=200)  # fmt: skip
            if app is None or db is None:
                app, db = self.version()
            return RtcResult("ok", response=body, versao_app=app, versao_base=db, http_status=200)
        return RtcResult("indisponivel", mensagem=last, http_status=status)
