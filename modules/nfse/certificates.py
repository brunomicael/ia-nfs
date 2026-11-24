"""A1 certificate access: ``.pfx`` files in CERTS_DIR, password from a secret file or env var.

The database keeps only the reference and the validity. Nothing here logs or returns the file
content or the password; error messages are safe to show to the manager.
"""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import Client, ClientCredential

ICP_BRASIL_CNPJ_OID = x509.ObjectIdentifier("2.16.76.1.3.3")
_REF = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


class CertificateUnavailableError(Exception):
    """The certificate cannot be used; the message explains why without leaking secrets."""


@dataclass(frozen=True)
class LoadedCertificate:
    ref: str
    key: rsa.RSAPrivateKey
    cert: x509.Certificate
    chain: tuple[x509.Certificate, ...]
    cnpj: str | None
    not_after: datetime

    def key_pem(self) -> bytes:
        return self.key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )

    def cert_pem(self) -> bytes:
        return self.cert.public_bytes(serialization.Encoding.PEM)

    def chain_pem(self) -> bytes:
        return b"".join(c.public_bytes(serialization.Encoding.PEM) for c in self.chain)

    def __repr__(self) -> str:  # never print key material
        return (
            f"LoadedCertificate(ref={self.ref!r}, cnpj={self.cnpj!r}, not_after={self.not_after})"
        )


def check_ref(ref: str) -> str:
    if not _REF.fullmatch(ref) or ref in (".", ".."):
        raise CertificateUnavailableError("referência de certificado inválida")
    return ref


def env_password_name(ref: str) -> str:
    return "NFSE_CERT_PASSWORD_" + re.sub(r"[^A-Za-z0-9]", "_", ref).upper()


def read_password(certs_dir: Path, ref: str, environ: Mapping[str, str]) -> str:
    """Secret file ``<ref>.pass`` first, then the ``NFSE_CERT_PASSWORD_<REF>`` variable."""
    file = certs_dir / f"{ref}.pass"
    if file.is_file():
        return file.read_text(encoding="utf-8").rstrip("\r\n")
    value = environ.get(env_password_name(ref))
    if value is None:
        raise CertificateUnavailableError("senha do certificado não configurada")
    return value


def extract_cnpj(cert: x509.Certificate) -> str | None:
    """CNPJ of the holder: ICP-Brasil otherName (2.16.76.1.3.3), else ``:<14 digits>`` in the CN."""
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        for name in san:
            if isinstance(name, x509.OtherName) and name.type_id == ICP_BRASIL_CNPJ_OID:
                digits = re.search(rb"\d{14}", name.value)
                if digits:
                    return digits.group().decode()
    except x509.ExtensionNotFound:
        pass
    for attribute in cert.subject:
        in_name = re.search(r":(\d{14})$", str(attribute.value))
        if in_name:
            return in_name.group(1)
    return None


def _not_after(cert: x509.Certificate) -> datetime:
    return cert.not_valid_after_utc


def load_pfx(
    certs_dir: Path,
    ref: str,
    environ: Mapping[str, str] | None = None,
    now: datetime | None = None,
) -> LoadedCertificate:
    environ = os.environ if environ is None else environ
    check_ref(ref)
    path = certs_dir / f"{ref}.pfx"
    if not path.is_file():
        raise CertificateUnavailableError("arquivo do certificado não encontrado")
    password = read_password(certs_dir, ref, environ)
    try:
        key, cert, extra = pkcs12.load_key_and_certificates(path.read_bytes(), password.encode())
    except (ValueError, TypeError):
        raise CertificateUnavailableError("certificado ilegível ou senha incorreta") from None
    if cert is None or not isinstance(key, rsa.RSAPrivateKey):
        raise CertificateUnavailableError("o arquivo não contém certificado A1 com chave RSA")
    expires = _not_after(cert)
    if expires <= (now or datetime.now(UTC)):
        raise CertificateUnavailableError(
            f"certificado vencido em {expires.astimezone(UTC):%d/%m/%Y}"
        )
    return LoadedCertificate(ref, key, cert, tuple(extra or ()), extract_cnpj(cert), expires)


def active_credential(session: Session, client: Client) -> ClientCredential | None:
    return session.scalar(
        select(ClientCredential)
        .where(
            ClientCredential.client_id == client.id,
            ClientCredential.tenant_id == client.tenant_id,
            ClientCredential.tipo == "a1",
            ClientCredential.ativo.is_(True),
        )
        .order_by(ClientCredential.created_at.desc())
    )


def load_certificate(
    session: Session,
    client: Client,
    certs_dir: Path,
    environ: Mapping[str, str] | None = None,
    now: datetime | None = None,
) -> LoadedCertificate:
    """The usable A1 certificate of ``client`` or ``CertificateUnavailableError``."""
    credential = active_credential(session, client)
    if credential is None:
        raise CertificateUnavailableError("sem certificado cadastrado para o cliente")
    current = now or datetime.now(UTC)
    if credential.validade is not None and credential.validade < current.date():
        raise CertificateUnavailableError(f"certificado vencido em {credential.validade:%d/%m/%Y}")
    return load_pfx(certs_dir, credential.referencia_segredo, environ, current)
