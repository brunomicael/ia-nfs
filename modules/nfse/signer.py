"""XMLDSig signature of the approved DPS (enveloped, RSA-SHA256, C14N 1.0, reference ``#<Id>``).

Only the exact XML the manager approved is signed: its SHA-256 must equal the approval snapshot.
"""

import hashlib

from lxml import etree
from signxml import methods
from signxml.signer import XMLSigner
from signxml.verifier import XMLVerifier

from modules.nfse.certificates import LoadedCertificate
from modules.nfse.dps_builder import NS
from modules.nfse.xsd_validator import validate_dps

C14N = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"
DSIG = "http://www.w3.org/2000/09/xmldsig#"


class SigningError(Exception):
    """The DPS was not signed; the message is safe to show to the manager."""


def sha256_hex(xml: str) -> str:
    return hashlib.sha256(xml.encode()).hexdigest()


def sign_dps(
    unsigned_xml: str,
    certificate: LoadedCertificate,
    *,
    approved_sha256: str,
    xsd_version: str = "1.01",
) -> str:
    if sha256_hex(unsigned_xml) != approved_sha256:
        raise SigningError("O XML da DPS difere do que foi aprovado; nada foi assinado")
    try:
        root = etree.fromstring(unsigned_xml.encode())
    except etree.XMLSyntaxError:
        raise SigningError("DPS mal formada; nada foi assinado") from None
    inf = root.find(f"{{{NS}}}infDPS")
    identifier = inf.get("Id") if inf is not None else None
    if not identifier:
        raise SigningError("DPS sem identificador; nada foi assinado")

    signer = XMLSigner(
        method=methods.enveloped,
        signature_algorithm="rsa-sha256",
        digest_algorithm="sha256",
        c14n_algorithm=C14N,
    )
    signed = signer.sign(
        root,
        key=certificate.key_pem(),
        cert=certificate.cert_pem().decode(),
        reference_uri=f"#{identifier}",
    )
    result = str(etree.tostring(signed, encoding="unicode"))
    if validate_dps(result, xsd_version):
        raise SigningError("A DPS assinada não passou na validação dos esquemas oficiais")
    return result


def verify_signed_dps(signed_xml: str, certificate_pem: bytes) -> bool:
    """True when the signature verifies against the given certificate."""
    try:
        XMLVerifier().verify(
            etree.fromstring(signed_xml.encode()), x509_cert=certificate_pem.decode()
        )
    except Exception:  # signxml raises several InvalidSignature/InvalidDigest variants
        return False
    return True
