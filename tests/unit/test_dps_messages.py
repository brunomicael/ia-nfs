import re
from pathlib import Path

import pytest

from modules.nfse.messages import LABELS, PHRASES, humanize, humanize_all
from modules.nfse.xsd_validator import XsdIssue, validate_dps

VALID = (
    (Path(__file__).resolve().parents[1] / "fixtures" / "nfse" / "dps_valid.xml")
    .read_text()
    .strip()
)


def messages(xml: str) -> list[str]:
    return humanize_all(validate_dps(xml))


@pytest.mark.parametrize(
    ("mutation", "expected"),
    [
        (("1500.00", "1500,00"), "Valor do serviço: formato inválido"),
        (("<tpAmb>2</tpAmb>", "<tpAmb>9</tpAmb>"), "Ambiente: valor não permitido"),
        (
            ("Servico de pintura predial", "x" * 2100),
            "Descrição do serviço: tamanho acima do permitido",
        ),
        (("52998224725", "123"), "CPF: formato inválido"),
        (("070201", "0702"), "Código de serviço nacional: formato inválido"),
        (("2026-11-01", "01/11/2026"), "Competência: formato inválido"),
        (
            ("<regEspTrib>0</regEspTrib>", "<regEspTrib>7</regEspTrib>"),
            "Regime especial de tributação: valor não permitido",
        ),
        (
            ("<dhEmi>2026-11-24T10:00:00-03:00</dhEmi>", ""),
            "Data e hora de emissão: campo obrigatório ausente",
        ),
        (("<tpAmb>2</tpAmb>", ""), "Ambiente: campo obrigatório ausente"),
        (('Id="DPS3106', 'Id="DPS31'), "Identificador da DPS: formato inválido"),
    ],
)
def test_real_xsd_errors_become_field_messages(mutation: tuple[str, str], expected: str) -> None:
    assert expected in messages(VALID.replace(*mutation))


def test_empty_description_reports_the_field() -> None:
    xml = VALID.replace(
        "<xDescServ>Servico de pintura predial</xDescServ>", "<xDescServ></xDescServ>"
    )
    assert any(m.startswith("Descrição do serviço:") for m in messages(xml))


def test_no_technical_terms_leak() -> None:
    mutated = [
        VALID.replace("1500.00", "1500,00"),
        VALID.replace("<tpAmb>2</tpAmb>", ""),
        VALID.replace("070201", "0702"),
        VALID.replace("Servico de pintura predial", "x" * 2100),
        "<DPS>",
    ]
    banned = re.compile(
        r"\{http|facet|xs:|pattern|maxLength|minLength|enumeration|vServ|xDescServ|infDPS|sped\.fazenda",
        re.I,
    )
    for xml in mutated:
        for message in messages(xml):
            assert not banned.search(message), message


def test_every_kind_has_a_phrase_and_unknown_elements_are_generic() -> None:
    for kind in PHRASES:
        assert humanize(XsdIssue("vServ", kind, "x")).startswith("Valor do serviço: ")
    assert humanize(XsdIssue("campoNovo", "pattern", "x")) == "Campo da DPS: formato inválido"
    assert humanize(XsdIssue(None, "malformed", "x")) == "A DPS gerada está mal formada"
    assert humanize(XsdIssue("vServ", "algo-novo", "x")) == "Valor do serviço: valor inválido"


def test_duplicates_are_collapsed_and_order_is_kept() -> None:
    issues = [XsdIssue("vServ", "pattern", "a"), XsdIssue("serie", "pattern", "b"),
              XsdIssue("vServ", "pattern", "c")]  # fmt: skip
    assert humanize_all(issues) == [
        "Valor do serviço: formato inválido",
        "Série da DPS: formato inválido",
    ]


def test_valid_dps_has_no_messages_and_every_label_is_plain_text() -> None:
    assert messages(VALID) == []
    assert all(label and "{" not in label for label in LABELS.values())
