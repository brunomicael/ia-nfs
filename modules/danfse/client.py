"""DanfseClient: the door to the official DANFSe generator (Receita Federal).

The generator only ever receives the XML of an authorized NFS-e; it never sees the DPS, the
certificate or AI text. Failures are split in two: *unavailable* (worth retrying automatically)
and *rejected* (the generator answered and refused; a human decides what to do).
"""

from dataclasses import dataclass, field
from typing import Protocol

PDF_MAGIC = b"%PDF-"


class DanfseUnavailableError(Exception):
    """Timeout, connection failure or HTTP 5xx: the generator could not answer."""

    def __init__(self, motivo: str, http_status: int | None = None) -> None:
        super().__init__(motivo)
        self.motivo = motivo
        self.http_status = http_status


class DanfseRejectedError(Exception):
    """The generator answered but did not produce a PDF (HTTP 4xx or a non-PDF body)."""

    def __init__(self, mensagem: str, http_status: int | None = None) -> None:
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.http_status = http_status


class DanfseClient(Protocol):
    def render(self, nfse_xml: bytes) -> bytes:
        """Return the DANFSe PDF for an authorized NFS-e XML.

        Raises ``DanfseUnavailableError`` or ``DanfseRejectedError``.
        """
        ...


@dataclass
class FakeDanfseClient:
    """Scriptable double: ``result`` is the PDF to return or an exception to raise."""

    result: bytes | Exception = PDF_MAGIC + b"1.4\n% fake danfse\n%%EOF\n"
    received: list[bytes] = field(default_factory=list)

    def render(self, nfse_xml: bytes) -> bytes:
        self.received.append(nfse_xml)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result
