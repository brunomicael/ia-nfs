import hashlib
import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from core.config import Settings
from modules.nfse.xsd_validator import (
    ORIGINAL_SERIE_PATTERN,
    XSD_ROOT,
    XsdPatchError,
    build_schema,
    validate_dps,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "nfse"
DB = "postgresql+psycopg://u:p@localhost/db"


def valid_dps() -> str:
    return (FIXTURES / "dps_valid.xml").read_text().strip()


# ---- pinned resources ----


def test_manifest_matches_the_pinned_files() -> None:
    directory = XSD_ROOT / "1.01"
    lines = (directory / "MANIFEST.sha256").read_text().strip().splitlines()
    assert len(lines) >= 10
    for line in lines:
        digest, name = line.split(maxsplit=1)
        actual = hashlib.sha256((directory / name.strip()).read_bytes()).hexdigest()
        assert actual == digest, f"{name} foi alterado: refaça o manifesto e revise o README"


def test_provenance_is_documented() -> None:
    readme = (XSD_ROOT / "README.md").read_text()
    for needle in (
        "nfse-esquemas_xsd-v1-01-20260209.zip",
        "e7935cbd9470527c6cc32984c1b2263e614183bf0139ce2733eaaed2de9a8072",
        "TSSerieDPS",
    ):
        assert needle in readme


def test_xsd_version_setting() -> None:
    assert Settings(_env_file=None, database_url=DB).nfse_xsd_version == "1.01"
    assert Settings(_env_file=None, database_url=DB, nfse_xsd_version="").nfse_xsd_version == "1.01"
    with pytest.raises(ValidationError) as exc:
        Settings(_env_file=None, database_url=DB, nfse_xsd_version="9.99")
    assert "NFSE_XSD_VERSION" in str(exc.value)


# ---- validator ----


def test_a_valid_dps_has_no_issues() -> None:
    assert validate_dps(valid_dps()) == []


@pytest.mark.parametrize("serie", ["1", "00001", "12345"])
def test_series_are_accepted_thanks_to_the_in_memory_patch(serie: str) -> None:
    xml = valid_dps().replace("<serie>1</serie>", f"<serie>{serie}</serie>")
    assert validate_dps(xml) == []


@pytest.mark.parametrize("bad", ["123456", "abc", ""])
def test_invalid_series_are_still_rejected(bad: str) -> None:
    xml = valid_dps().replace("<serie>1</serie>", f"<serie>{bad}</serie>")
    issues = validate_dps(xml)
    assert issues and issues[0].element == "serie"


def test_amount_with_comma_is_reported_on_the_amount_field() -> None:
    issues = validate_dps(valid_dps().replace("1500.00", "1500,00"))
    assert [(i.element, i.kind) for i in issues] == [("vServ", "pattern")]


def test_missing_required_element_is_reported() -> None:
    issues = validate_dps(valid_dps().replace("<verAplic>ContabilAI-0.1.0</verAplic>", ""))
    assert issues and issues[0].kind in ("missing", "unexpected")


def test_malformed_xml_is_reported_not_raised() -> None:
    assert validate_dps("<DPS>")[0].kind == "malformed"
    assert validate_dps("")[0].kind == "malformed"


def test_validation_does_not_use_the_network(monkeypatch: pytest.MonkeyPatch) -> None:
    import socket

    def boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", boom)
    assert validate_dps(valid_dps()) == []


def test_schema_without_the_expected_pattern_fails_loudly(tmp_path: Path) -> None:
    copy = tmp_path / "1.01"
    shutil.copytree(XSD_ROOT / "1.01", copy)
    types = copy / "tiposSimples_v1.01.xsd"
    types.write_text(
        types.read_text(encoding="utf-8").replace(ORIGINAL_SERIE_PATTERN, "<!-- x -->")
    )
    with pytest.raises(XsdPatchError) as exc:
        build_schema(copy, "1.01")
    assert "tiposSimples" in str(exc.value) and "README" in str(exc.value)


def test_the_original_xsd_on_disk_is_not_modified_by_the_patch() -> None:
    text = (XSD_ROOT / "1.01" / "tiposSimples_v1.01.xsd").read_text(encoding="utf-8")
    assert ORIGINAL_SERIE_PATTERN in text
