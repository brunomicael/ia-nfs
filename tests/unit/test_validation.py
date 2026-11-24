from decimal import Decimal

import pytest

from modules.clients.validation import (
    make_valid_cnpj,
    mask_cnpj,
    normalize_cnpj,
    normalize_uf,
    validate_aliquota_iss,
    validate_municipio_ibge,
)


def test_cnpj_with_mask() -> None:
    assert normalize_cnpj("11.222.333/0001-81") == "11222333000181"


def test_make_valid_cnpj_round_trip() -> None:
    assert make_valid_cnpj("112223330001") == "11222333000181"


@pytest.mark.parametrize(
    "raw", ["11.222.333/0001-82", "123", "00000000000000", "abcdefghijklmn", ""]
)
def test_invalid_cnpj(raw: str) -> None:
    with pytest.raises(ValueError):
        normalize_cnpj(raw)


def test_mask_cnpj_hides_digits() -> None:
    assert mask_cnpj("11222333000181") == "************81"


def test_uf() -> None:
    assert normalize_uf(" mg ") == "MG"
    with pytest.raises(ValueError):
        normalize_uf("XX")


def test_ibge() -> None:
    assert validate_municipio_ibge("3106200") == "3106200"
    for bad in ("310620", "31062000", "abcdefg"):
        with pytest.raises(ValueError):
            validate_municipio_ibge(bad)


def test_aliquota_bounds() -> None:
    assert validate_aliquota_iss(Decimal("2.5")) == Decimal("2.5")
    assert validate_aliquota_iss(Decimal("0")) == Decimal("0")
    assert validate_aliquota_iss(Decimal("5")) == Decimal("5")
    for bad in ("-0.1", "5.01"):
        with pytest.raises(ValueError):
            validate_aliquota_iss(Decimal(bad))
