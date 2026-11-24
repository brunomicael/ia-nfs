"""Pure validation helpers for client registry data."""

import re
from decimal import Decimal

UFS = frozenset(
    "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split()
)
REGIMES = ("simples_nacional", "lucro_presumido", "lucro_real", "mei")
MAX_ISS_PERCENT = Decimal("5")


def _cnpj_digit(base: str) -> str:
    weights = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    ws = weights[-len(base) :]
    total = sum(int(d) * w for d, w in zip(base, ws, strict=True))
    rest = total % 11
    return "0" if rest < 2 else str(11 - rest)


def normalize_cnpj(raw: str) -> str:
    """Strip the mask and verify length and check digits; raise ``ValueError`` if invalid."""
    digits = re.sub(r"\D", "", raw)
    if len(digits) != 14 or len(set(digits)) == 1:
        raise ValueError("CNPJ inválido: deve ter 14 dígitos")
    first = _cnpj_digit(digits[:12])
    second = _cnpj_digit(digits[:12] + first)
    if digits[12:] != first + second:
        raise ValueError("CNPJ inválido: dígitos verificadores incorretos")
    return digits


def mask_cnpj(cnpj: str) -> str:
    """Mask for logs/audit: keep only the last 2 digits."""
    return f"{'*' * 12}{cnpj[-2:]}"


def normalize_uf(raw: str) -> str:
    uf = raw.strip().upper()
    if uf not in UFS:
        raise ValueError("UF inválida")
    return uf


def validate_municipio_ibge(raw: str) -> str:
    if not re.fullmatch(r"\d{7}", raw.strip()):
        raise ValueError("Código IBGE do município deve ter 7 dígitos")
    return raw.strip()


def validate_aliquota_iss(value: Decimal) -> Decimal:
    if not (Decimal("0") <= value <= MAX_ISS_PERCENT):
        raise ValueError("Alíquota de ISS deve estar entre 0 e 5 (%)")
    return value


def make_valid_cnpj(base12: str) -> str:
    """Complete 12 digits with check digits (used by seed and tests)."""
    first = _cnpj_digit(base12)
    return base12 + first + _cnpj_digit(base12 + first)
