"""Translate API Nacional responses into results the rest of the system understands.

The exact JSON of the API could not be verified against the Swagger (the host blocks automated
access), so parsing is deliberately tolerant: keys are matched case-insensitively, error lists may
be a list or a single object, and the compressed XML is gzip + base64. An unexpected 2xx body is
reported as *unavailable* (never as success or rejection), so the caller re-checks before sending.
"""

import base64
import gzip
import json
from dataclasses import dataclass, field
from typing import Any

NOT_AUTHORIZED_STATUSES = {401, 403}
TRANSIENT_STATUSES = {408, 425, 429}


@dataclass(frozen=True)
class NfseError:
    codigo: str | None
    descricao: str
    complemento: str | None = None

    def text(self) -> str:
        head = f"{self.codigo}: " if self.codigo else ""
        tail = f" ({self.complemento})" if self.complemento else ""
        return f"{head}{self.descricao}{tail}"


@dataclass(frozen=True)
class Authorized:
    chave_acesso: str
    nfse_xml: str
    http_status: int
    id_dps: str | None = None
    alertas: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Rejected:
    erros: list[NfseError]
    http_status: int


@dataclass(frozen=True)
class NotAuthorized:
    http_status: int
    mensagem: str


@dataclass(frozen=True)
class Unavailable:
    motivo: str
    http_status: int | None = None


SubmitResult = Authorized | Rejected | NotAuthorized | Unavailable


class NfseCommunicationError(Exception):
    """Transient failure (network, timeout, 5xx) talking to the API."""

    def __init__(self, motivo: str, http_status: int | None = None) -> None:
        super().__init__(motivo)
        self.motivo, self.http_status = motivo, http_status


class NfseNotAuthorizedError(Exception):
    """The API refused the certificate (401/403): credentialing must be checked."""

    def __init__(self, http_status: int) -> None:
        super().__init__(f"a API recusou o certificado (HTTP {http_status})")
        self.http_status = http_status


def find(data: Any, *names: str) -> Any:
    """Case-insensitive lookup of the first matching key in a dict."""
    if not isinstance(data, dict):
        return None
    wanted = {n.lower() for n in names}
    for key, value in data.items():
        if isinstance(key, str) and key.lower() in wanted:
            return value
    return None


def decode_gzip_b64(value: str) -> str:
    return gzip.decompress(base64.b64decode(value)).decode("utf-8")


def encode_gzip_b64(xml: str) -> str:
    return base64.b64encode(gzip.compress(xml.encode("utf-8"))).decode("ascii")


def _json(body: bytes | str) -> Any:
    try:
        return json.loads(body)
    except (ValueError, TypeError):
        return None


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def parse_errors(data: Any) -> list[NfseError]:
    errors: list[NfseError] = []
    for item in _as_list(find(data, "erro", "erros", "errors", "error")):
        if isinstance(item, str):
            errors.append(NfseError(None, item))
        elif isinstance(item, dict):
            codigo = find(item, "codigo", "cod", "code")
            descricao = find(item, "descricao", "mensagem", "message", "description")
            complemento = find(item, "complemento", "detalhe", "detail")
            if codigo or descricao:
                errors.append(
                    NfseError(
                        str(codigo) if codigo is not None else None,
                        str(descricao) if descricao else "Sem descrição",
                        str(complemento) if complemento else None,
                    )
                )
    return errors


def parse_alerts(data: Any) -> list[str]:
    alerts: list[str] = []
    for item in _as_list(find(data, "alertas", "avisos", "alerts")):
        if isinstance(item, str):
            alerts.append(item)
        elif isinstance(item, dict):
            text = find(item, "descricao", "mensagem", "message")
            if text:
                alerts.append(str(text))
    return alerts


def parse_chave(data: Any) -> str | None:
    value = find(data, "chaveAcesso", "chave_acesso", "chave")
    return str(value) if value else None


def parse_nfse_xml(data: Any) -> str | None:
    packed = find(data, "nfseXmlGZipB64", "nfseXml", "xmlNfse")
    if not packed:
        return None
    try:
        return decode_gzip_b64(str(packed))
    except (ValueError, OSError):
        return None


def parse_submit_response(status: int, body: bytes | str) -> SubmitResult:
    """Map the HTTP status and body of ``POST /nfse`` to a result."""
    if status in NOT_AUTHORIZED_STATUSES:
        return NotAuthorized(status, f"A API recusou o certificado (HTTP {status})")
    if status >= 500 or status in TRANSIENT_STATUSES:
        return Unavailable(f"API indisponível (HTTP {status})", status)

    data = _json(body)
    errors = parse_errors(data)
    chave, xml = parse_chave(data), parse_nfse_xml(data)

    if status < 300:
        if chave and xml and not errors:
            return Authorized(chave, xml, status, find(data, "idDps", "id_dps"), parse_alerts(data))
        if errors:
            return Rejected(errors, status)
        return Unavailable("Resposta inesperada da API; será verificada antes de reenviar", status)

    if errors:
        return Rejected(errors, status)
    snippet = body.decode("utf-8", "replace") if isinstance(body, bytes) else body
    return Rejected(
        [NfseError(None, f"Rejeitada pela API (HTTP {status})", snippet[:200] or None)], status
    )
