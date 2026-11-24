import re
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from lxml import etree

from modules.nfse.dps_builder import NS, VER_APLIC, build_dps, dps_id
from modules.nfse.dps_input import DpsInput
from modules.nfse.numbering import DpsNumber
from modules.nfse.xsd_validator import validate_dps

GOLDEN = Path(__file__).resolve().parents[1] / "fixtures" / "nfse" / "dps_valid.xml"
NOW = datetime(2026, 11, 24, 13, 1, 0, tzinfo=UTC)  # 10:01 in Sao Paulo; minus 60 s -> 10:00
NUMBER = DpsNumber("1", 1)
CPF = "52998224725"


def make(**kw: Any) -> DpsInput:
    base: dict[str, Any] = dict(
        cnpj="11222333000181", razao_social="Pinturas Silva Ltda", inscricao_municipal="12345",
        municipio_ibge="3106200", regime="simples_nacional", cod_servico_nacional="07.02.01",
        aliquota_iss=Decimal("2.5"), descricao="Servico de pintura predial",
        valor=Decimal("1500.00"), competencia=date(2026, 11, 1), tomador_nome="Joao Souza",
        tomador_documento=CPF, client_found=True, profile_found=True,
    )  # fmt: skip
    return DpsInput(**{**base, **kw})


def build(**kw: Any) -> str:
    return build_dps(make(**kw), number=NUMBER, now=NOW)


def tree(xml: str) -> etree._Element:
    return etree.fromstring(xml.encode())


def text(xml: str, path: str) -> str | None:
    """Text of the first element matching a slash-separated path of local names."""
    xpath = ".//" + "/".join(f"{{{NS}}}{part}" for part in path.split("/"))
    found = tree(xml).find(xpath)
    return None if found is None else found.text


def has(xml: str, tag: str) -> bool:
    return tree(xml).find(f".//{{{NS}}}{tag}") is not None


# ---- golden file ----


def test_matches_the_hand_written_reference_dps() -> None:
    assert build() == GOLDEN.read_text().strip()


def test_generated_dps_is_valid_against_the_official_xsd() -> None:
    assert validate_dps(build()) == []


# ---- fixed fields ----


def test_fixed_fields_homologation_provider_and_layout() -> None:
    xml = build()
    root = tree(xml)
    assert root.get("versao") == "1.01"
    assert text(xml, "tpAmb") == "2" and text(xml, "tpEmit") == "1"
    assert text(xml, "verAplic") == VER_APLIC and len(VER_APLIC) <= 20
    assert text(xml, "dhEmi") == "2026-11-24T10:00:00-03:00"
    assert text(xml, "cLocEmi") == "3106200" and text(xml, "cLocPrestacao") == "3106200"


def test_unsigned_and_without_ibs_cbs() -> None:
    xml = build()
    assert not has(xml, "Signature") and not has(xml, "IBSCBS")
    assert "CBS" not in xml.replace("IBSCBS", "")  # no CBS/IBS values anywhere


def test_naive_clock_is_refused() -> None:
    with pytest.raises(ValueError):
        build_dps(make(), number=NUMBER, now=datetime(2026, 11, 24, 10, 0))


def test_amount_is_required() -> None:
    with pytest.raises(ValueError):
        build_dps(make(valor=None), number=NUMBER, now=NOW)


# ---- id and numbering ----


def test_id_has_45_chars_and_follows_the_composition() -> None:
    identifier = dps_id("3106200", "11222333000181", DpsNumber("1", 42))
    assert len(identifier) == 45 and re.fullmatch(r"DPS[0-9]{42}", identifier)
    assert identifier == "DPS" + "3106200" + "2" + "11222333000181" + "00001" + "000000000000042"
    xml = build_dps(make(), number=DpsNumber("1", 42), now=NOW)
    inf = tree(xml).find(f"{{{NS}}}infDPS")
    assert inf is not None and inf.get("Id") == identifier
    assert text(xml, "nDPS") == "42" and text(xml, "serie") == "1"


def test_series_and_large_numbers() -> None:
    xml = build_dps(make(), number=DpsNumber("00012", 999999999999999), now=NOW)
    assert text(xml, "serie") == "12" and text(xml, "nDPS") == "999999999999999"
    assert validate_dps(xml) == []


# ---- fiscal mapping ----


@pytest.mark.parametrize(
    ("regime", "op", "apuration", "aliquota"),
    [
        ("simples_nacional", "3", "1", False),
        ("mei", "2", None, False),
        ("lucro_presumido", "1", None, True),
        ("lucro_real", "1", None, True),
    ],
)
def test_regime_mapping(regime: str, op: str, apuration: str | None, aliquota: bool) -> None:
    xml = build(regime=regime)
    assert text(xml, "opSimpNac") == op and text(xml, "regEspTrib") == "0"
    assert text(xml, "regApTribSN") == apuration
    assert has(xml, "pAliq") is aliquota
    if aliquota:
        assert text(xml, "pAliq") == "2.50"
    assert validate_dps(xml) == []


def test_retention_flag() -> None:
    assert text(build(retencao_iss=False), "tpRetISSQN") == "1"
    assert text(build(retencao_iss=True), "tpRetISSQN") == "2"


def test_service_codes_come_from_the_profile() -> None:
    xml = build(cod_servico_nacional="07.02.01", nbs="1.0101.20.00", cod_tributacao_municipal="123")
    assert text(xml, "cTribNac") == "070201"
    assert text(xml, "cNBS") == "101012000" and text(xml, "cTribMun") == "123"
    assert validate_dps(xml) == []
    plain = build()
    assert not has(plain, "cNBS") and not has(plain, "cTribMun")


def test_amount_formatting_and_total_taxes_flag() -> None:
    assert text(build(valor=Decimal("1500.1")), "vServ") == "1500.10"
    assert text(build(valor=Decimal("0.50")), "vServ") == "0.50"
    assert text(build(), "indTotTrib") == "0"


def test_competence_defaults_to_the_current_month() -> None:
    assert text(build(competencia=None), "dCompet") == "2026-11-01"
    assert text(build(competencia=date(2026, 10, 1)), "dCompet") == "2026-10-01"


def test_optional_municipal_registration() -> None:
    assert not has(build(inscricao_municipal=None), "IM")
    assert validate_dps(build(inscricao_municipal=None)) == []


# ---- taker ----


def test_taker_with_cpf_and_with_cnpj() -> None:
    xml = build()
    assert text(xml, "toma/CPF") == CPF and text(xml, "toma/xNome") == "Joao Souza"
    company = build(tomador_documento="11444777000161", tomador_nome="Empresa X")
    assert text(company, "toma/CNPJ") == "11444777000161" and not has(company, "CPF")
    assert validate_dps(company) == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {"tomador_documento": None},
        {"tomador_documento": None, "tomador_nome": None},
        {"tomador_nome": None},  # a document without a name cannot form a valid taker
        {"tomador_documento": "12345678900"},  # invalid CPF
    ],
)
def test_unidentified_taker_is_omitted(kwargs: dict[str, Any]) -> None:
    xml = build(**kwargs)
    assert not has(xml, "toma")
    assert validate_dps(xml) == []


# ---- escaping and robustness ----


def test_special_characters_are_escaped_and_still_valid() -> None:
    nasty = "Pintura & reparos <fachada> \"A\" 'B' ção"
    xml = build(descricao=nasty, razao_social="Silva & Filhos <ME>", tomador_nome="O'Brien & Cia")
    assert "&amp;" in xml and "&lt;" in xml and "<fachada>" not in xml
    assert text(xml, "xDescServ") == nasty
    assert text(xml, "prest/xNome") == "Silva & Filhos <ME>"
    assert validate_dps(xml) == []


@pytest.mark.parametrize("regime", ["simples_nacional", "mei", "lucro_presumido", "lucro_real"])
@pytest.mark.parametrize("valor", ["0.01", "1.00", "1500.00", "999999999999999.99"])
@pytest.mark.parametrize("with_taker", [True, False])
def test_every_combination_validates(regime: str, valor: str, with_taker: bool) -> None:
    kwargs: dict[str, Any] = {"regime": regime, "valor": Decimal(valor), "retencao_iss": True}
    if not with_taker:
        kwargs.update(tomador_documento=None, tomador_nome=None)
    assert validate_dps(build(**kwargs)) == []


def test_ai_output_is_not_an_input_of_the_builder() -> None:
    import inspect

    params = set(inspect.signature(build_dps).parameters)
    assert params == {"data", "number", "now"}  # DpsInput carries registered data only
    assert not {"extracted", "extraction", "ai", "llm"} & set(DpsInput.__dataclass_fields__)
