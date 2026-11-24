import json
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import respx

from modules.nfse.certificates import LoadedCertificate, load_pfx
from modules.nfse.http_client import HttpNfseClient, memory_pem_file
from modules.nfse.response_handler import (
    Authorized,
    NfseCommunicationError,
    NfseNotAuthorizedError,
    NotAuthorized,
    Rejected,
    Unavailable,
    decode_gzip_b64,
    encode_gzip_b64,
)
from tests.cert_factory import make_cert, write_pfx

BASE = "https://sefin.producaorestrita.nfse.gov.br/API/SefinNacional"
DPS = "DPS310620021122233300018100001000000000000001"
CHAVE = "3" * 50
XML = "<NFSe/>"
PASSWORD = "senha-do-pfx"


@pytest.fixture(scope="module")
def cert(tmp_path_factory: pytest.TempPathFactory) -> LoadedCertificate:
    d = tmp_path_factory.mktemp("certs")
    write_pfx(d, "silva", make_cert("11222333000181"), PASSWORD)
    return load_pfx(d, "silva", environ={"NFSE_CERT_PASSWORD_SILVA": PASSWORD})


def client(cert: LoadedCertificate, sleeps: list[float] | None = None) -> HttpNfseClient:
    log = sleeps if sleeps is not None else []
    return HttpNfseClient(BASE, cert, delays=(5.0, 20.0, 60.0), sleep=log.append)


def ok_json() -> dict[str, object]:
    return {"chaveAcesso": CHAVE, "nfseXmlGZipB64": encode_gzip_b64(XML)}


@pytest.fixture
def mock() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as router:
        yield router


# ---- submit ----


def test_submit_sends_the_compressed_xml_and_returns_the_authorization(
    cert: LoadedCertificate, mock: respx.MockRouter
) -> None:
    route = mock.post(f"{BASE}/nfse").mock(return_value=httpx.Response(201, json=ok_json()))
    result = client(cert).submit("<DPS>assinada</DPS>")
    assert isinstance(result, Authorized) and (result.chave_acesso, result.nfse_xml) == (CHAVE, XML)
    request = route.calls.last.request
    body = json.loads(request.content)
    assert (
        set(body) == {"dpsXmlGZipB64"}
        and decode_gzip_b64(body["dpsXmlGZipB64"]) == "<DPS>assinada</DPS>"
    )
    assert request.headers["content-type"].startswith("application/json")


def test_rejection_is_returned_without_retry(
    cert: LoadedCertificate, mock: respx.MockRouter
) -> None:
    sleeps: list[float] = []
    route = mock.post(f"{BASE}/nfse").mock(return_value=httpx.Response(
        400, json={"erro": [{"codigo": "E0001", "descricao": "Valor inválido"}]}))  # fmt: skip
    result = client(cert, sleeps).submit("<x/>")
    assert isinstance(result, Rejected) and result.erros[0].codigo == "E0001"
    assert route.call_count == 1 and sleeps == []


@pytest.mark.parametrize("status", [401, 403])
def test_credentialing_refusal_is_not_retried(
    cert: LoadedCertificate, mock: respx.MockRouter, status: int
) -> None:
    route = mock.post(f"{BASE}/nfse").mock(return_value=httpx.Response(status))
    result = client(cert).submit("<x/>")
    assert isinstance(result, NotAuthorized) and route.call_count == 1


def test_connection_failure_before_processing_is_retried_with_growing_delays(
    cert: LoadedCertificate, mock: respx.MockRouter
) -> None:
    sleeps: list[float] = []
    mock.post(f"{BASE}/nfse").mock(side_effect=[
        httpx.ConnectError("refused"), httpx.ConnectTimeout("slow"),
        httpx.Response(201, json=ok_json())])  # fmt: skip
    result = client(cert, sleeps).submit("<x/>")
    assert isinstance(result, Authorized) and sleeps == [5.0, 20.0]


def test_service_unavailable_503_is_retried_but_500_is_not_resent_blindly(
    cert: LoadedCertificate, mock: respx.MockRouter
) -> None:
    mock.post(f"{BASE}/nfse").mock(
        side_effect=[httpx.Response(503), httpx.Response(201, json=ok_json())]
    )
    assert isinstance(client(cert).submit("<x/>"), Authorized)
    mock.reset()
    route = mock.post(f"{BASE}/nfse").mock(return_value=httpx.Response(500))
    result = client(cert).submit("<x/>")
    assert isinstance(result, Unavailable) and route.call_count == 1  # may have been processed


def test_read_timeout_is_not_resent_blindly(
    cert: LoadedCertificate, mock: respx.MockRouter
) -> None:
    route = mock.post(f"{BASE}/nfse").mock(side_effect=httpx.ReadTimeout("no answer"))
    result = client(cert).submit("<x/>")
    assert isinstance(result, Unavailable) and "tempo esgotado" in result.motivo
    assert route.call_count == 1


def test_all_pre_processing_retries_exhausted_is_unavailable(
    cert: LoadedCertificate, mock: respx.MockRouter
) -> None:
    sleeps: list[float] = []
    route = mock.post(f"{BASE}/nfse").mock(side_effect=httpx.ConnectError("down"))
    result = client(cert, sleeps).submit("<x/>")
    assert isinstance(result, Unavailable) and route.call_count == 4 and sleeps == [5.0, 20.0, 60.0]


# ---- lookups ----


def test_dps_exists_head(cert: LoadedCertificate, mock: respx.MockRouter) -> None:
    mock.head(f"{BASE}/dps/{DPS}").mock(side_effect=[httpx.Response(200), httpx.Response(404)])
    c = client(cert)
    assert c.dps_exists(DPS) is True and c.dps_exists(DPS) is False


def test_dps_exists_retries_every_transient_failure_then_raises(
    cert: LoadedCertificate, mock: respx.MockRouter
) -> None:
    sleeps: list[float] = []
    route = mock.head(f"{BASE}/dps/{DPS}").mock(return_value=httpx.Response(500))
    with pytest.raises(NfseCommunicationError) as exc:
        client(cert, sleeps).dps_exists(DPS)
    assert route.call_count == 4 and exc.value.http_status == 500
    mock.reset()
    mock.head(f"{BASE}/dps/{DPS}").mock(side_effect=[httpx.ReadTimeout("t"), httpx.Response(200)])
    assert client(cert).dps_exists(DPS) is True


def test_dps_exists_unauthorized_and_unexpected_statuses(
    cert: LoadedCertificate, mock: respx.MockRouter
) -> None:
    mock.head(f"{BASE}/dps/{DPS}").mock(return_value=httpx.Response(403))
    with pytest.raises(NfseNotAuthorizedError):
        client(cert).dps_exists(DPS)
    mock.reset()
    mock.head(f"{BASE}/dps/{DPS}").mock(return_value=httpx.Response(418))
    with pytest.raises(NfseCommunicationError, match="inesperada"):
        client(cert).dps_exists(DPS)


def test_get_chave_by_dps(cert: LoadedCertificate, mock: respx.MockRouter) -> None:
    mock.get(f"{BASE}/dps/{DPS}").mock(side_effect=[
        httpx.Response(200, json={"chaveAcesso": CHAVE}), httpx.Response(403),
        httpx.Response(404), httpx.Response(200, text="não é json")])  # fmt: skip
    c = client(cert)
    assert c.get_chave_by_dps(DPS) == CHAVE
    assert c.get_chave_by_dps(DPS) is None  # not an actor of the note
    assert c.get_chave_by_dps(DPS) is None
    assert c.get_chave_by_dps(DPS) is None


def test_get_nfse_json_or_raw_xml_and_failure(
    cert: LoadedCertificate, mock: respx.MockRouter
) -> None:
    mock.get(f"{BASE}/nfse/{CHAVE}").mock(side_effect=[
        httpx.Response(200, json=ok_json()), httpx.Response(200, text="<NFSe>raw</NFSe>"),
        httpx.Response(404)])  # fmt: skip
    c = client(cert)
    assert c.get_nfse(CHAVE).nfse_xml == XML
    assert c.get_nfse(CHAVE).nfse_xml == "<NFSe>raw</NFSe>"
    with pytest.raises(NfseCommunicationError):
        c.get_nfse(CHAVE)


def test_trailing_slash_in_the_base_url_is_harmless(
    cert: LoadedCertificate, mock: respx.MockRouter
) -> None:
    mock.head(f"{BASE}/dps/{DPS}").mock(return_value=httpx.Response(200))
    c = HttpNfseClient(BASE + "/", cert, sleep=lambda s: None)
    assert c.dps_exists(DPS) is True


# ---- in-memory PEM ----


def test_memory_pem_file_holds_the_data_and_vanishes() -> None:
    with memory_pem_file(b"secret-bytes") as path:
        assert Path(path).read_bytes() == b"secret-bytes"
    assert not Path(path).exists()
