"""WhatsAppClient: the door to the WhatsApp Business Cloud API for *outbound* messages.

CLAUDE.md rule 1: the only module allowed to use this client toward a client is
``modules/delivery`` (``send_to_client``); a test enforces it. Failures are split in two:
*unavailable* (network, timeout, 5xx, 429) and *rejected* (the API answered and refused).
"""

from dataclasses import dataclass, field
from typing import Protocol


class WhatsAppUnavailableError(Exception):
    def __init__(self, motivo: str, http_status: int | None = None) -> None:
        super().__init__(motivo)
        self.motivo = motivo
        self.http_status = http_status


class WhatsAppRejectedError(Exception):
    def __init__(self, mensagem: str, http_status: int | None = None) -> None:
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.http_status = http_status


class WhatsAppClient(Protocol):
    """``to`` is E.164 (``+5531999999999``). Each send returns the ``wa_message_id``."""

    def send_text(self, to: str, body: str) -> str: ...

    def send_template(self, to: str, name: str, language: str, body_params: list[str]) -> str: ...

    def upload_media(self, content: bytes, filename: str, mime_type: str) -> str:
        """Upload a file and return its media id."""
        ...

    def send_document(self, to: str, media_id: str, filename: str, caption: str | None) -> str: ...


@dataclass
class FakeWhatsAppClient:
    """Scriptable double: records every call; ``error`` (if set) is raised by any send/upload."""

    error: Exception | None = None
    calls: list[tuple[str, dict[str, object]]] = field(default_factory=list)
    _seq: int = 0

    def _next(self, kind: str, **data: object) -> str:
        self.calls.append((kind, data))
        if self.error is not None:
            raise self.error
        self._seq += 1
        return f"wamid.FAKE{self._seq}"

    def send_text(self, to: str, body: str) -> str:
        return self._next("text", to=to, body=body)

    def send_template(self, to: str, name: str, language: str, body_params: list[str]) -> str:
        return self._next("template", to=to, name=name, language=language, params=body_params)

    def upload_media(self, content: bytes, filename: str, mime_type: str) -> str:
        self._next("upload", filename=filename, size=len(content), mime=mime_type)
        return f"media-{self._seq}"

    def send_document(self, to: str, media_id: str, filename: str, caption: str | None) -> str:
        return self._next("document", to=to, media_id=media_id, filename=filename, caption=caption)
