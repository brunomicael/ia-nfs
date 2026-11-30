from typing import Any

import httpx
import pytest
import respx

from modules.rtc.calculator import (
    FakeRtcCalculator,
    NullRtcCalculator,
    RegimeRegularRtcClient,
    RtcResult,
)
from modules.rtc.http_client import CALC_PATH, VERSION_PATH, SimplesNacionalRtcClient

BASE = "http://rtc-simples:8082"
URL = BASE + CALC_PATH
HEADERS = {"x-calc-app-version": "1.0.2", "x-calc-db-version": "V0074"}
OK_BODY: dict[str, Any] = {"objetos": [{"nObj": 1, "estadoItem": "CALCULADO"}], "total": {}}
PAYLOAD = {"id": "x", "tpDoc": "91", "itens": []}


def client(
    sleeps: list[float] | None = None, clock: list[float] | None = None
) -> SimplesNacionalRtcClient:
    log = sleeps if sleeps is not None else []
    t = clock if clock is not None else [0.0]
    return SimplesNacionalRtcClient(BASE + "/", timeout=1, sleep=log.append, clock=lambda: t[0])


@respx.mock
def test_ok_reads_versions_from_headers_and_sends_the_payload() -> None:
    route = respx.post(URL).respond(200, json=OK_BODY, headers=HEADERS)
    result = client().calculate(PAYLOAD)
    assert result == RtcResult("ok", OK_BODY, "1.0.2", "V0074", None, 200)
    assert route.calls.last.request.read() == httpx.Request("POST", URL, json=PAYLOAD).read()


@respx.mock
def test_missing_headers_fall_back_to_the_version_endpoint_with_cache() -> None:
    respx.post(URL).respond(200, json=OK_BODY)
    version = respx.get(BASE + VERSION_PATH).respond(
        200, json={"versaoApp": "1.0.2", "versaoDb": "V0074"}
    )
    clock = [0.0]
    c = client(clock=clock)
    assert (c.calculate(PAYLOAD).versao_app, c.calculate(PAYLOAD).versao_base) == ("1.0.2", "V0074")
    assert version.call_count == 1  # cached
    clock[0] = 601.0
    c.calculate(PAYLOAD)
    assert version.call_count == 2


@respx.mock
def test_422_is_an_error_with_the_vsn_codes() -> None:
    body = {
        "title": "Erros",
        "errors": [{"code": "VSN-015", "detail": "Tipo de documento não suportado"}],
    }
    respx.post(URL).respond(422, json=body, headers=HEADERS)
    sleeps: list[float] = []
    result = client(sleeps).calculate(PAYLOAD)
    assert result.status == "erro" and result.http_status == 422
    assert result.mensagem == "VSN-015: Tipo de documento não suportado"
    assert sleeps == []  # 4xx is final


@respx.mock
def test_4xx_without_problem_body_gets_a_generic_message() -> None:
    respx.post(URL).respond(400, content=b"x")
    assert client().calculate(PAYLOAD).mensagem == "A calculadora recusou a operação (HTTP 400)"


@respx.mock
def test_5xx_twice_is_unavailable_after_one_retry() -> None:
    route = respx.post(URL).respond(503)
    sleeps: list[float] = []
    result = client(sleeps).calculate(PAYLOAD)
    assert result.status == "indisponivel" and result.http_status == 503
    assert route.call_count == 2 and len(sleeps) == 1


@respx.mock
def test_timeout_then_success() -> None:
    route = respx.post(URL)
    route.side_effect = [
        httpx.ReadTimeout("slow"),
        httpx.Response(200, json=OK_BODY, headers=HEADERS),
    ]
    assert client().calculate(PAYLOAD).status == "ok"
    assert route.call_count == 2


@respx.mock
def test_connection_refused_twice_is_unavailable() -> None:
    respx.post(URL).mock(side_effect=httpx.ConnectError("refused"))
    result = client().calculate(PAYLOAD)
    assert result.status == "indisponivel" and "conectar" in (result.mensagem or "")


@respx.mock
def test_non_json_200_is_an_error() -> None:
    respx.post(URL).respond(200, content=b"<html>")
    assert client().calculate(PAYLOAD).status == "erro"


def test_null_and_regime_regular_and_fake() -> None:
    assert NullRtcCalculator().calculate(PAYLOAD).status == "indisponivel"
    with pytest.raises(NotImplementedError):
        RegimeRegularRtcClient().calculate(PAYLOAD)
    fake = FakeRtcCalculator()
    assert fake.calculate(PAYLOAD).status == "ok" and fake.received == [PAYLOAD]
