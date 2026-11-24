"""mTLS against a local HTTPS server that REQUIRES a client certificate (no real network)."""

import datetime
import http.server
import ipaddress
import ssl
import threading
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from modules.nfse.certificates import LoadedCertificate, load_pfx
from modules.nfse.http_client import HttpNfseClient
from modules.nfse.response_handler import Authorized, encode_gzip_b64
from tests.cert_factory import make_cert, write_pfx

PASSWORD = "senha-do-pfx"  # noqa: S105 - test password
DPS = "DPS310620021122233300018100001000000000000001"
CHAVE = "3" * 50


class Handler(http.server.BaseHTTPRequestHandler):
    def _reply(self, code: int, body: bytes = b"") -> None:
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self) -> None:
        self._reply(200)

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        peer = self.connection.getpeercert()
        assert peer is not None  # the handshake already required it
        body = b'{"chaveAcesso": "%s", "nfseXmlGZipB64": "%s"}' % (
            CHAVE.encode(),
            encode_gzip_b64("<NFSe/>").encode(),
        )
        self._reply(201, body)

    def log_message(self, *args: object) -> None:  # silence
        pass


def server_cert(directory: Path) -> tuple[Path, Path]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=2))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )  # fmt: skip
    cert_file, key_file = directory / "server.pem", directory / "server.key"
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return cert_file, key_file


@pytest.fixture
def tls_server(tmp_path: Path) -> Iterator[tuple[str, Path, Path]]:
    """Yields (base_url, server_ca_file, trusted_client_cert_pem_file)."""
    cert_file, key_file = server_cert(tmp_path)
    client = make_cert("11222333000181")
    client_pem = tmp_path / "client-ca.pem"
    client_pem.write_bytes(client.cert_pem())
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_file, key_file)
    context.verify_mode = ssl.CERT_REQUIRED
    context.load_verify_locations(cafile=client_pem)
    httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    write_pfx(tmp_path, "trusted", client, PASSWORD)
    yield f"https://127.0.0.1:{httpd.server_port}", cert_file, tmp_path
    httpd.shutdown()
    httpd.server_close()


def load(directory: Path, ref: str) -> LoadedCertificate:
    return load_pfx(directory, ref, environ={f"NFSE_CERT_PASSWORD_{ref.upper()}": PASSWORD})


def test_the_a1_certificate_is_presented_and_the_call_succeeds(
    tls_server: tuple[str, Path, Path],
) -> None:
    url, ca, certs = tls_server
    client = HttpNfseClient(url, load(certs, "trusted"), ca_file=str(ca), delays=())
    assert client.dps_exists(DPS) is True
    result = client.submit("<DPS/>")
    assert isinstance(result, Authorized) and result.chave_acesso == CHAVE
    client.close()


def test_without_a_client_certificate_the_handshake_fails(
    tls_server: tuple[str, Path, Path],
) -> None:
    url, ca, _ = tls_server
    with httpx.Client(verify=str(ca)) as plain, pytest.raises(httpx.TransportError):
        plain.head(f"{url}/dps/{DPS}")


def test_an_untrusted_client_certificate_is_refused(
    tls_server: tuple[str, Path, Path],
) -> None:
    url, ca, certs = tls_server
    write_pfx(certs, "stranger", make_cert("11444777000161"), PASSWORD)
    client = HttpNfseClient(url, load(certs, "stranger"), ca_file=str(ca), delays=())
    result = client.submit("<DPS/>")
    from modules.nfse.response_handler import Unavailable

    assert isinstance(result, Unavailable)  # handshake rejected → communication failure
    client.close()
