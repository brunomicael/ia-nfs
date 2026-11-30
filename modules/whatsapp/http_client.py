"""HTTP implementation of WhatsAppClient (Meta Graph API, Cloud API messages and media).

The access token is only ever sent in the ``Authorization`` header; it is never logged or placed in
error messages. The exact payloads follow the public Cloud API reference; confirm them against the
real API with ``tests/manual/send_whatsapp.py``.
"""

import httpx

from modules.whatsapp.client import WhatsAppRejectedError, WhatsAppUnavailableError

MAX_MESSAGE_CHARS = 500


def _digits(e164: str) -> str:
    return e164.lstrip("+")


def _error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        body = None
    error = body.get("error") if isinstance(body, dict) else None
    message = error.get("message") if isinstance(error, dict) else None
    if not isinstance(message, str) or not message.strip():
        message = f"A API do WhatsApp recusou o envio (HTTP {response.status_code})"
    return message.strip()[:MAX_MESSAGE_CHARS]


class HttpWhatsAppClient:
    def __init__(
        self,
        phone_number_id: str,
        access_token: str,
        api_version: str = "v21.0",
        timeout: float = 10.0,
        base_url: str = "https://graph.facebook.com",
    ) -> None:
        root = f"{base_url.rstrip('/')}/{api_version}/{phone_number_id}"
        self._messages_url = f"{root}/messages"
        self._media_url = f"{root}/media"
        self._headers = {"Authorization": f"Bearer {access_token}"}
        self._timeout = timeout

    def _post(self, url: str, **kwargs: object) -> dict[str, object]:
        try:
            with httpx.Client(timeout=self._timeout) as http:
                response = http.post(url, headers=self._headers, **kwargs)  # type: ignore[arg-type]
        except httpx.TimeoutException as exc:
            raise WhatsAppUnavailableError("A API do WhatsApp não respondeu a tempo") from exc
        except httpx.HTTPError as exc:
            raise WhatsAppUnavailableError("Não foi possível conectar à API do WhatsApp") from exc
        status = response.status_code
        if status >= 500 or status == 429:
            raise WhatsAppUnavailableError(f"API do WhatsApp indisponível (HTTP {status})", status)
        if status >= 400:
            raise WhatsAppRejectedError(_error_message(response), status)
        try:
            body = response.json()
        except ValueError as exc:
            raise WhatsAppRejectedError("Resposta inválida da API do WhatsApp", status) from exc
        if not isinstance(body, dict):
            raise WhatsAppRejectedError("Resposta inválida da API do WhatsApp", status)
        return body

    def _message_id(self, body: dict[str, object]) -> str:
        messages = body.get("messages")
        if isinstance(messages, list) and messages and isinstance(messages[0], dict):
            wa_id = messages[0].get("id")
            if isinstance(wa_id, str) and wa_id:
                return wa_id
        raise WhatsAppRejectedError("A API do WhatsApp não devolveu o id da mensagem")

    def _send(self, payload: dict[str, object]) -> str:
        return self._message_id(
            self._post(self._messages_url, json={"messaging_product": "whatsapp", **payload})
        )

    def send_text(self, to: str, body: str) -> str:
        return self._send({"to": _digits(to), "type": "text", "text": {"body": body}})

    def send_template(self, to: str, name: str, language: str, body_params: list[str]) -> str:
        template: dict[str, object] = {"name": name, "language": {"code": language}}
        if body_params:
            template["components"] = [
                {
                    "type": "body",
                    "parameters": [{"type": "text", "text": p} for p in body_params],
                }
            ]
        return self._send({"to": _digits(to), "type": "template", "template": template})

    def upload_media(self, content: bytes, filename: str, mime_type: str) -> str:
        body = self._post(
            self._media_url,
            data={"messaging_product": "whatsapp", "type": mime_type},
            files={"file": (filename, content, mime_type)},
        )
        media_id = body.get("id")
        if not isinstance(media_id, str) or not media_id:
            raise WhatsAppRejectedError("A API do WhatsApp não devolveu o id da mídia")
        return media_id

    def send_document(self, to: str, media_id: str, filename: str, caption: str | None) -> str:
        document: dict[str, object] = {"id": media_id, "filename": filename}
        if caption:
            document["caption"] = caption
        return self._send({"to": _digits(to), "type": "document", "document": document})
