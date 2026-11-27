from pathlib import Path

import httpx
import pytest
import respx

from modules.danfse.client import (
    DanfseRejectedError,
    DanfseUnavailableError,
    FakeDanfseClient,
)
from modules.danfse.http_client import MAX_PDF_BYTES, HttpDanfseClient

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
NFSE_XML = (FIXTURES / "nfse" / "nfse_autorizada.xml").read_bytes()
PDF = (FIXTURES / "danfse" / "minimal.pdf").read_bytes()
BASE = "http://danfse:8080"
URL = f"{BASE}/api/danfse"


def client() -> HttpDanfseClient:
    return HttpDanfseClient(BASE + "/", timeout=1.0)


@respx.mock
def test_returns_pdf_and_sends_the_xml_untouched() -> None:
    route = respx.post(URL).mock(
        return_value=httpx.Response(200, content=PDF, headers={"Content-Type": "application/pdf"})
    )
    assert client().render(NFSE_XML) == PDF
    sent = route.calls.last.request
    assert sent.content == NFSE_XML
    assert sent.headers["Content-Type"] == "application/xml"
    assert sent.url.params["stc"] == "0"
    assert "canhoto" not in sent.url.params


@respx.mock
def test_non_pdf_body_is_rejected() -> None:
    respx.post(URL).mock(return_value=httpx.Response(200, content=b"<html>oops</html>"))
    with pytest.raises(DanfseRejectedError, match="não é um PDF"):
        client().render(NFSE_XML)


@respx.mock
def test_oversized_body_is_rejected() -> None:
    respx.post(URL).mock(return_value=httpx.Response(200, content=b"%PDF-" + b"0" * MAX_PDF_BYTES))
    with pytest.raises(DanfseRejectedError, match="tamanho"):
        client().render(NFSE_XML)


@respx.mock
def test_400_message_comes_from_the_generator() -> None:
    respx.post(URL).mock(
        return_value=httpx.Response(400, json={"sucesso": False, "mensagem": "infNFSe Id is empty"})
    )
    with pytest.raises(DanfseRejectedError) as exc:
        client().render(NFSE_XML)
    assert exc.value.mensagem == "infNFSe Id is empty"
    assert exc.value.http_status == 400


@respx.mock
def test_400_with_invalid_body_gets_a_generic_message() -> None:
    respx.post(URL).mock(return_value=httpx.Response(400, content=b"not json"))
    with pytest.raises(DanfseRejectedError, match="HTTP 400"):
        client().render(NFSE_XML)


@respx.mock
def test_long_message_is_truncated() -> None:
    respx.post(URL).mock(return_value=httpx.Response(422, json={"mensagem": "x" * 2000}))
    with pytest.raises(DanfseRejectedError) as exc:
        client().render(NFSE_XML)
    assert len(exc.value.mensagem) == 500


@respx.mock
@pytest.mark.parametrize("status", [500, 502, 503])
def test_5xx_is_unavailable(status: int) -> None:
    respx.post(URL).mock(return_value=httpx.Response(status))
    with pytest.raises(DanfseUnavailableError) as exc:
        client().render(NFSE_XML)
    assert exc.value.http_status == status


@respx.mock
@pytest.mark.parametrize(
    "error", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow"), httpx.ConnectTimeout("x")]
)
def test_transport_failures_are_unavailable(error: Exception) -> None:
    respx.post(URL).mock(side_effect=error)
    with pytest.raises(DanfseUnavailableError):
        client().render(NFSE_XML)


def test_fake_records_and_raises() -> None:
    fake = FakeDanfseClient()
    assert fake.render(b"<NFSe/>").startswith(b"%PDF-")
    fake.result = DanfseUnavailableError("down")
    with pytest.raises(DanfseUnavailableError):
        fake.render(b"<x/>")
    assert fake.received == [b"<NFSe/>", b"<x/>"]
