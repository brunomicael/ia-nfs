"""Guided-answer validators: deterministic, no AI."""

from datetime import date
from decimal import Decimal

import pytest

from modules.intake_flow.validators import (
    is_skip,
    parse_choice,
    parse_competencia,
    parse_nome,
    parse_tomador_documento,
    parse_valor,
)

TODAY = date(2026, 12, 15)


@pytest.mark.parametrize(
    ("text", "expected"),
    [("R$ 1.500,00", "1500.00"), ("1500", "1500.00"), ("1.500,5", "1500.50"), ("R$1500", "1500.00"),
     ("250,75", "250.75"), ("1500 reais", "1500.00")],
)  # fmt: skip
def test_valor_accepts_one_amount(text: str, expected: str) -> None:
    assert parse_valor(text) == Decimal(expected)


@pytest.mark.parametrize(
    "text", ["quinhentos", "", "0", "-10", "R$ 10 e R$ 20", "abc123", "1,234,56", "R$ 0,00",
             "10,555", "999999999999"],
)  # fmt: skip
def test_valor_rejects_the_rest(text: str) -> None:
    assert parse_valor(text) is None


def test_choice_by_number() -> None:
    assert parse_choice("1", 7) == 1 and parse_choice(" 7. ", 7) == 7 and parse_choice("2)", 7) == 2
    for bad in ("0", "8", "um", "1 2", "", "1,5"):
        assert parse_choice(bad, 7) is None


def test_tomador_documento_validates_check_digits() -> None:
    assert parse_tomador_documento("529.982.247-25") is not None  # valid CPF
    cnpj = parse_tomador_documento("11.444.777/0001-61")
    assert cnpj is not None and cnpj.tipo == "cnpj" and cnpj.documento == "11444777000161"
    assert parse_tomador_documento("123.456.789-00") is None
    assert parse_tomador_documento("529.982.247-25 e 11.444.777/0001-61") is None  # ambiguous
    assert parse_tomador_documento("sem documento") is None


def test_nome_and_skip() -> None:
    assert parse_nome("  João   da Silva ") == "João da Silva"
    for bad in ("", "a", "12345", "x" * 151):
        assert parse_nome(bad) is None
    assert is_skip("PULAR") and is_skip("pular.") and not is_skip("Maria")


@pytest.mark.parametrize(
    ("text", "expected"),
    [("12/2026", date(2026, 12, 1)), ("2026-11", date(2026, 11, 1)), ("1/2026", date(2026, 1, 1)),
     ("11 / 2025", date(2025, 11, 1))],
)  # fmt: skip
def test_competencia_valid(text: str, expected: date) -> None:
    assert parse_competencia(text, TODAY) == expected


@pytest.mark.parametrize(
    "text", ["01/2027", "13/2026", "00/2026", "12/2019", "dezembro", "", "12/26"]
)
def test_competencia_rejects_future_invalid_and_old(text: str) -> None:
    assert parse_competencia(text, TODAY) is None
