"""HTTP implementation of NfseClient: mTLS with the taxpayer's A1 certificate.

The certificate never touches the disk: the PEM goes to an in-memory file (``memfd``) just long
enough for ``ssl`` to load it (non-Linux fallback: a ``0600`` temp file deleted right after).

Retries: lookups retry every transient failure with growing delays. ``submit`` retries only
failures where the request cannot have been processed (connection refused/timeouts while
connecting, HTTP 429/503); anything ambiguous (read timeout, 500/502/504) is returned as
*unavailable* so the emission flow re-checks whether the NFS-e exists before sending again.
"""

import contextlib
import os
import ssl
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence

import httpx

from modules.nfse.certificates import LoadedCertificate
from modules.nfse.client import NfseDocument
from modules.nfse.response_handler import (
    TRANSIENT_STATUSES,
    NfseCommunicationError,
    NfseNotAuthorizedError,
    SubmitResult,
    Unavailable,
    encode_gzip_b64,
    parse_chave,
    parse_nfse_xml,
    parse_submit_response,
)

DEFAULT_DELAYS = (5.0, 20.0, 60.0)
SAFE_TO_RETRY_STATUSES = {429, 503}
PRE_PROCESSING_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


@contextlib.contextmanager
def memory_pem_file(data: bytes) -> Iterator[str]:
    """Yield a path that holds ``data`` without writing it to the disk when possible."""
    if hasattr(os, "memfd_create"):
        fd = os.memfd_create("nfse-cert")
        try:
            os.write(fd, data)
            yield f"/proc/self/fd/{fd}"
        finally:
            os.close(fd)
        return
    fd2, path = tempfile.mkstemp(suffix=".pem")  # pragma: no cover - non-Linux fallback
    try:  # pragma: no cover
        os.chmod(path, 0o600)
        with os.fdopen(fd2, "wb") as handle:
            handle.write(data)
        yield path
    finally:  # pragma: no cover
        os.unlink(path)


def build_ssl_context(certificate: LoadedCertificate, ca_file: str | None = None) -> ssl.SSLContext:
    context = ssl.create_default_context(cafile=ca_file)
    material = certificate.cert_pem() + certificate.chain_pem() + certificate.key_pem()
    with memory_pem_file(material) as path:
        context.load_cert_chain(path)
    return context


class HttpNfseClient:
    def __init__(
        self,
        base_url: str,
        certificate: LoadedCertificate,
        *,
        timeout: float = 30.0,
        delays: Sequence[float] = DEFAULT_DELAYS,
        sleep: Callable[[float], None] = time.sleep,
        ca_file: str | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._delays = tuple(delays)
        self._sleep = sleep
        self._http = http_client or httpx.Client(
            verify=build_ssl_context(certificate, ca_file), timeout=timeout
        )

    def close(self) -> None:
        self._http.close()

    # -- plumbing -------------------------------------------------------------------------

    def _send(
        self, method: str, path: str, *, retry_all: bool, json: dict[str, str] | None = None
    ) -> httpx.Response:
        """One logical call with retries. Raises ``NfseCommunicationError`` when exhausted."""
        url = f"{self._base}{path}"
        last = "falha de comunicação"
        last_status: int | None = None
        for attempt in range(len(self._delays) + 1):
            if attempt:
                self._sleep(self._delays[attempt - 1])
            try:
                response = self._http.request(method, url, json=json)
            except httpx.TimeoutException as exc:
                last, last_status = f"tempo esgotado ({type(exc).__name__})", None
                if not (retry_all or isinstance(exc, PRE_PROCESSING_ERRORS)):
                    break  # may have been processed: let the caller re-check
                continue
            except httpx.TransportError as exc:
                last, last_status = f"falha de conexão ({type(exc).__name__})", None
                if not (retry_all or isinstance(exc, PRE_PROCESSING_ERRORS)):
                    break
                continue
            status = response.status_code
            transient = status >= 500 or status in TRANSIENT_STATUSES
            if not transient:
                return response
            last, last_status = f"API indisponível (HTTP {status})", status
            if not (retry_all or status in SAFE_TO_RETRY_STATUSES):
                break
        raise NfseCommunicationError(last, last_status)

    def _lookup(self, method: str, path: str) -> httpx.Response:
        response = self._send(method, path, retry_all=True)
        if response.status_code in (401, 403):
            raise NfseNotAuthorizedError(response.status_code)
        return response

    # -- NfseClient -----------------------------------------------------------------------

    def dps_exists(self, dps_id: str) -> bool:
        response = self._lookup("HEAD", f"/dps/{dps_id}")
        if response.status_code == 200:
            return True
        if response.status_code == 404:
            return False
        raise NfseCommunicationError(
            f"resposta inesperada na consulta da DPS (HTTP {response.status_code})",
            response.status_code,
        )

    def get_chave_by_dps(self, dps_id: str) -> str | None:
        try:
            response = self._lookup("GET", f"/dps/{dps_id}")
        except NfseNotAuthorizedError:
            return None  # the certificate is not an actor of the note: key not retrievable
        if response.status_code != 200:
            return None
        try:
            return parse_chave(response.json())
        except ValueError:
            return None

    def get_nfse(self, chave_acesso: str) -> NfseDocument:
        response = self._lookup("GET", f"/nfse/{chave_acesso}")
        if response.status_code == 200:
            try:
                xml = parse_nfse_xml(response.json())
            except ValueError:
                xml = None
            if xml is None and response.text.lstrip().startswith("<"):
                xml = response.text
            if xml:
                return NfseDocument(chave_acesso, xml)
        raise NfseCommunicationError(
            f"não foi possível ler a NFS-e (HTTP {response.status_code})", response.status_code
        )

    def submit(self, signed_xml: str) -> SubmitResult:
        try:
            response = self._send(
                "POST",
                "/nfse",
                retry_all=False,
                json={"dpsXmlGZipB64": encode_gzip_b64(signed_xml)},
            )
        except NfseCommunicationError as exc:
            return Unavailable(exc.motivo, exc.http_status)
        return parse_submit_response(response.status_code, response.text)
