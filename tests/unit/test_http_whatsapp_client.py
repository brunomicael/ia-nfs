import json
import logging

import httpx
import pytest
import respx

from modules.whatsapp.client import WhatsAppRejectedError, WhatsAppUnavailableError
from modules.whatsapp.http_client import HttpWhatsAppClient

TOKEN = "EAAB-token-secreto"
BASE = "https://graph.facebook.com/v21.0/123"
OK = {"messages": [{"id": "wamid.ABC"}]}


@pytest.fixture
def client() -> HttpWhatsAppClient:
    return HttpWhatsAppClient("123", TOKEN)


@respx.mock
def test_send_text(client: HttpWhatsAppClient) -> None:
    route = respx.post(f"{BASE}/messages").mock(return_value=httpx.Response(200, json=OK))
    assert client.send_text("+5531999999999", "Olá") == "wamid.ABC"
    request = route.calls[0].request
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert json.loads(request.content) == {
        "messaging_product": "whatsapp",
        "to": "5531999999999",
        "type": "text",
        "text": {"body": "Olá"},
    }


@respx.mock
def test_send_template_with_params(client: HttpWhatsAppClient) -> None:
    route = respx.post(f"{BASE}/messages").mock(return_value=httpx.Response(200, json=OK))
    client.send_template("+5531999999999", "doc_pronto", "pt_BR", ["Acme"])
    body = json.loads(route.calls[0].request.content)
    assert body["type"] == "template"
    assert body["template"]["name"] == "doc_pronto"
    assert body["template"]["language"] == {"code": "pt_BR"}
    assert body["template"]["components"][0]["parameters"] == [{"type": "text", "text": "Acme"}]


@respx.mock
def test_upload_then_send_document(client: HttpWhatsAppClient) -> None:
    up = respx.post(f"{BASE}/media").mock(return_value=httpx.Response(200, json={"id": "M1"}))
    send = respx.post(f"{BASE}/messages").mock(return_value=httpx.Response(200, json=OK))
    media = client.upload_media(b"%PDF-1.4", "nota.pdf", "application/pdf")
    assert media == "M1"
    assert b"nota.pdf" in up.calls[0].request.content
    assert client.send_document("+5531999999999", media, "nota.pdf", "Segue") == "wamid.ABC"
    body = json.loads(send.calls[0].request.content)
    assert body["document"] == {"id": "M1", "filename": "nota.pdf", "caption": "Segue"}


@respx.mock
def test_4xx_is_rejected_with_the_meta_message(client: HttpWhatsAppClient) -> None:
    respx.post(f"{BASE}/messages").mock(
        return_value=httpx.Response(400, json={"error": {"message": "Número inválido"}})
    )
    with pytest.raises(WhatsAppRejectedError) as info:
        client.send_text("+5531999999999", "x")
    assert info.value.mensagem == "Número inválido"
    assert info.value.http_status == 400


@respx.mock
def test_4xx_without_json_gets_a_generic_message(client: HttpWhatsAppClient) -> None:
    respx.post(f"{BASE}/messages").mock(return_value=httpx.Response(403, text="nope"))
    with pytest.raises(WhatsAppRejectedError, match="HTTP 403"):
        client.send_text("+5531999999999", "x")


@respx.mock
@pytest.mark.parametrize("status", [429, 500, 503])
def test_5xx_and_429_are_unavailable(client: HttpWhatsAppClient, status: int) -> None:
    respx.post(f"{BASE}/messages").mock(return_value=httpx.Response(status))
    with pytest.raises(WhatsAppUnavailableError):
        client.send_text("+5531999999999", "x")


@respx.mock
def test_timeout_and_connection_errors_are_unavailable(client: HttpWhatsAppClient) -> None:
    respx.post(f"{BASE}/messages").mock(side_effect=httpx.ReadTimeout("t"))
    with pytest.raises(WhatsAppUnavailableError):
        client.send_text("+5531999999999", "x")
    respx.post(f"{BASE}/messages").mock(side_effect=httpx.ConnectError("c"))
    with pytest.raises(WhatsAppUnavailableError):
        client.send_text("+5531999999999", "x")


@respx.mock
def test_response_without_message_id_is_rejected(client: HttpWhatsAppClient) -> None:
    respx.post(f"{BASE}/messages").mock(return_value=httpx.Response(200, json={"messages": []}))
    with pytest.raises(WhatsAppRejectedError, match="id da mensagem"):
        client.send_text("+5531999999999", "x")


@respx.mock
def test_upload_without_id_is_rejected(client: HttpWhatsAppClient) -> None:
    respx.post(f"{BASE}/media").mock(return_value=httpx.Response(200, json={}))
    with pytest.raises(WhatsAppRejectedError, match="id da mídia"):
        client.upload_media(b"x", "a.pdf", "application/pdf")


@respx.mock
def test_token_never_appears_in_logs_or_errors(
    client: HttpWhatsAppClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    respx.post(f"{BASE}/messages").mock(
        return_value=httpx.Response(400, json={"error": {"message": "falhou"}})
    )
    with pytest.raises(WhatsAppRejectedError) as info:
        client.send_text("+5531999999999", "x")
    assert TOKEN not in str(info.value)
    assert TOKEN not in caplog.text
