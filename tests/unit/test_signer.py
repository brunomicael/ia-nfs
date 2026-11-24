from pathlib import Path

import pytest
from lxml import etree

from modules.nfse.certificates import LoadedCertificate, load_pfx
from modules.nfse.dps_builder import NS
from modules.nfse.signer import C14N, DSIG, SigningError, sha256_hex, sign_dps, verify_signed_dps
from modules.nfse.xsd_validator import validate_dps
from tests.cert_factory import make_cert, write_pfx

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "nfse" / "dps_valid.xml"
UNSIGNED = FIXTURE.read_text().strip()
PASSWORD = "senha-do-pfx"


@pytest.fixture
def cert(tmp_path: Path) -> LoadedCertificate:
    write_pfx(tmp_path, "silva", make_cert("11222333000181"), PASSWORD)
    return load_pfx(tmp_path, "silva", environ={"NFSE_CERT_PASSWORD_SILVA": PASSWORD})


def sign(cert: LoadedCertificate, xml: str = UNSIGNED) -> str:
    return sign_dps(xml, cert, approved_sha256=sha256_hex(UNSIGNED))


def test_signature_verifies_and_the_signed_dps_is_still_xsd_valid(cert: LoadedCertificate) -> None:
    signed = sign(cert)
    assert verify_signed_dps(signed, cert.cert_pem())
    assert validate_dps(signed) == []


def test_signature_structure_follows_the_layout(cert: LoadedCertificate) -> None:
    root = etree.fromstring(sign(cert).encode())
    assert [etree.QName(c).localname for c in root] == ["infDPS", "Signature"]  # after infDPS
    inf = root.find(f"{{{NS}}}infDPS")
    assert inf is not None
    reference = root.find(f".//{{{DSIG}}}Reference")
    assert reference is not None and reference.get("URI") == "#" + str(inf.get("Id"))
    methods_ = {
        "sig": root.find(f".//{{{DSIG}}}SignatureMethod").get("Algorithm"),
        "c14n": root.find(f".//{{{DSIG}}}CanonicalizationMethod").get("Algorithm"),
        "digest": root.find(f".//{{{DSIG}}}DigestMethod").get("Algorithm"),
    }
    assert methods_["sig"].endswith("rsa-sha256") and methods_["digest"].endswith("sha256")
    assert methods_["c14n"] == C14N
    assert root.find(f".//{{{DSIG}}}X509Certificate") is not None  # the signer certificate


def test_the_private_key_never_appears_in_the_output(cert: LoadedCertificate) -> None:
    signed = sign(cert)
    assert "PRIVATE KEY" not in signed and PASSWORD not in signed


def test_tampering_with_signed_content_is_detected(cert: LoadedCertificate) -> None:
    signed = sign(cert)
    assert not verify_signed_dps(signed.replace("1500.00", "9500.00"), cert.cert_pem())
    assert not verify_signed_dps(
        signed.replace("Pinturas Silva Ltda", "Outra Empresa"), cert.cert_pem()
    )


def test_a_different_certificate_does_not_verify(cert: LoadedCertificate, tmp_path: Path) -> None:
    other = make_cert("11444777000161")
    assert not verify_signed_dps(sign(cert), other.cert_pem())


def test_a_different_xml_than_the_approved_one_is_not_signed(cert: LoadedCertificate) -> None:
    altered = UNSIGNED.replace("1500.00", "1600.00")
    with pytest.raises(SigningError) as exc:
        sign_dps(altered, cert, approved_sha256=sha256_hex(UNSIGNED))
    assert "difere do que foi aprovado" in str(exc.value)


@pytest.mark.parametrize("xml", ["<DPS>", "", "<a/>"])
def test_malformed_or_idless_xml_is_refused(cert: LoadedCertificate, xml: str) -> None:
    with pytest.raises(SigningError):
        sign_dps(xml, cert, approved_sha256=sha256_hex(xml))


def test_error_messages_carry_no_secrets(cert: LoadedCertificate) -> None:
    with pytest.raises(SigningError) as exc:
        sign_dps(UNSIGNED, cert, approved_sha256="0" * 64)
    assert PASSWORD not in str(exc.value) and "PRIVATE" not in str(exc.value)
