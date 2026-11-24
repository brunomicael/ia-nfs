"""Test helper: A1-like certificates (PKCS#12) with the ICP-Brasil CNPJ otherName."""

import datetime
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

CNPJ_OID = x509.ObjectIdentifier("2.16.76.1.3.3")


@dataclass(frozen=True)
class TestCert:
    key: rsa.RSAPrivateKey
    cert: x509.Certificate

    def key_pem(self) -> bytes:
        return self.key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )  # fmt: skip

    def cert_pem(self) -> bytes:
        return self.cert.public_bytes(serialization.Encoding.PEM)


def make_cert(
    cnpj: str | None = "11222333000181",
    days_valid: int = 365,
    start_offset_days: int = -1,
    as_cn: bool = False,
) -> TestCert:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    cn = f"EMPRESA TESTE:{cnpj}" if (as_cn and cnpj) else "EMPRESA TESTE"
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.datetime.now(datetime.UTC)
    builder = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now + datetime.timedelta(days=start_offset_days))
        .not_valid_after(now + datetime.timedelta(days=start_offset_days + days_valid))
    )
    if cnpj and not as_cn:
        der = bytes([0x13, len(cnpj)]) + cnpj.encode()  # PrintableString
        builder = builder.add_extension(
            x509.SubjectAlternativeName([x509.OtherName(CNPJ_OID, der)]), critical=False
        )
    return TestCert(key, builder.sign(key, hashes.SHA256()))


def write_pfx(
    directory: Path,
    ref: str,
    cert: TestCert,
    password: str = "senha-do-pfx",  # noqa: S107 - test password
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    data = pkcs12.serialize_key_and_certificates(
        ref.encode(), cert.key, cert.cert, None,
        serialization.BestAvailableEncryption(password.encode()),
    )  # fmt: skip
    path = directory / f"{ref}.pfx"
    path.write_bytes(data)
    return path
