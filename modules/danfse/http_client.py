"""HTTP implementation of DanfseClient (generator tag 1.0.0: ``POST /api/danfse``).

Contract confirmed in the generator's README/Swagger: raw NFS-e XML in the body with
``Content-Type: application/xml``; ``200 application/pdf`` on success; ``400`` with
``{"sucesso": false, "mensagem": ...}`` otherwise. ``stc=0`` (valid note) is sent explicitly; the
receipt stub (``canhoto``) keeps the official default.
"""

import httpx

from modules.danfse.client import PDF_MAGIC, DanfseRejectedError, DanfseUnavailableError

MAX_PDF_BYTES = 20 * 1024 * 1024
MAX_MESSAGE_CHARS = 500


def _error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        body = None
    message = body.get("mensagem") if isinstance(body, dict) else None
    if not isinstance(message, str) or not message.strip():
        message = f"O gerador de DANFSe recusou o XML (HTTP {response.status_code})"
    return message.strip()[:MAX_MESSAGE_CHARS]


class HttpDanfseClient:
    def __init__(self, base_url: str, timeout: float = 30.0) -> None:
        self._url = base_url.rstrip("/") + "/api/danfse"
        self._timeout = timeout

    def render(self, nfse_xml: bytes) -> bytes:
        try:
            with httpx.Client(timeout=self._timeout) as http:
                response = http.post(
                    self._url,
                    params={"stc": "0"},
                    content=nfse_xml,
                    headers={"Content-Type": "application/xml", "Accept": "application/pdf"},
                )
        except httpx.TimeoutException as exc:
            raise DanfseUnavailableError("O gerador de DANFSe não respondeu a tempo") from exc
        except httpx.HTTPError as exc:
            raise DanfseUnavailableError("Não foi possível conectar ao gerador de DANFSe") from exc

        status = response.status_code
        if status >= 500:
            raise DanfseUnavailableError(f"Gerador de DANFSe indisponível (HTTP {status})", status)
        if status != 200:
            raise DanfseRejectedError(_error_message(response), status)
        content = response.content
        if len(content) > MAX_PDF_BYTES:
            raise DanfseRejectedError("O PDF do gerador excede o tamanho máximo", status)
        if not content.startswith(PDF_MAGIC):
            raise DanfseRejectedError("A resposta do gerador de DANFSe não é um PDF", status)
        return content
