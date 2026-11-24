from datetime import date
from decimal import Decimal

import pytest

from modules.nfse.checks import check_input
from modules.nfse.dps_input import DpsInput

CPF = "52998224725"


def good(**kw: object) -> DpsInput:
    base: dict[str, object] = dict(
        cnpj="11222333000181", razao_social="Pinturas Silva Ltda", inscricao_municipal="12345",
        municipio_ibge="3106200", regime="simples_nacional", cod_servico_nacional="07.02.01",
        aliquota_iss=Decimal("2.5"), descricao="Serviço de pintura", valor=Decimal("1500.00"),
        competencia=date(2026, 11, 1), tomador_nome="João", tomador_documento=CPF,
        client_found=True, profile_found=True,
    )  # fmt: skip
    return DpsInput(**{**base, **kw})  # type: ignore[arg-type]


def test_complete_data_has_no_problems() -> None:
    assert check_input(good()) == []
    assert check_input(good(tomador_nome=None, tomador_documento=None)) == []  # tomador is optional


@pytest.mark.parametrize(
    ("kwargs", "fragment"),
    [
        ({"client_found": False}, "Cliente não identificado"),
        ({"cnpj": "11222333000182"}, "CNPJ do prestador"),
        ({"municipio_ibge": "31062"}, "Município do prestador"),
        ({"regime": "outro"}, "Regime tributário"),
        ({"inscricao_municipal": "1" * 16}, "Inscrição municipal"),
        ({"profile_found": False}, "Perfil de nota não definido"),
        ({"cod_servico_nacional": "07.02"}, "6 dígitos"),
        ({"nbs": "1.0101.20"}, "NBS"),
        ({"cod_tributacao_municipal": "12"}, "tributação municipal"),
        ({"valor": None}, "Valor do serviço"),
        ({"valor": Decimal("0")}, "Valor do serviço"),
        ({"valor": Decimal("-5")}, "Valor do serviço"),
        ({"valor": Decimal("10.123")}, "Valor do serviço"),
        ({"valor": Decimal("1" * 16)}, "Valor do serviço"),
        ({"descricao": ""}, "Descrição do serviço é obrigatória"),
        ({"descricao": "x" * 2001}, "2000 caracteres"),
        ({"tomador_documento": "12345678900"}, "Documento do tomador"),
        ({"tomador_documento": "123"}, "Documento do tomador"),
        ({"tomador_nome": None}, "nome do tomador"),
        ({"tomador_nome": "x" * 301}, "300 caracteres"),
    ],
)
def test_each_pendency_becomes_a_readable_error(kwargs: dict[str, object], fragment: str) -> None:
    problems = check_input(good(**kwargs))
    assert any(fragment in p for p in problems), problems


def test_boundaries_are_accepted() -> None:
    assert check_input(good(descricao="x" * 2000, valor=Decimal("999999999999999.99"))) == []
    assert check_input(good(nbs="1.0101.20.00", cod_tributacao_municipal="123")) == []
    assert check_input(good(tomador_documento="11222333000181")) == []  # a company as the taker


def test_problems_are_collected_not_short_circuited() -> None:
    problems = check_input(good(valor=None, descricao="", cnpj="1"))
    assert len(problems) >= 3


def test_control_characters_are_reported_instead_of_crashing_the_xml_builder() -> None:
    assert any("caracteres inválidos" in p for p in check_input(good(descricao="a\x01b")))
    assert any("caracteres inválidos" in p for p in check_input(good(tomador_nome="a\x00b")))
    assert any("caracteres inválidos" in p for p in check_input(good(razao_social="x\x0bz")))
    assert check_input(good(descricao="linha 1\nlinha 2\tok")) == []  # newline and tab are fine
