"""Deterministic parser of Brazilian currency amounts found in free text."""

import re
from decimal import Decimal, InvalidOperation

_NUMBER = r"\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?"
_AFTER_SYMBOL = re.compile(rf"R\$\s*({_NUMBER})", re.IGNORECASE)
_BEFORE_WORD = re.compile(rf"(?<![\d.,])({_NUMBER})\s*(?:reais|real)\b", re.IGNORECASE)
_THOUSANDS = re.compile(r"^\d{1,3}(\.\d{3})+(,\d{1,2})?$")


def _to_decimal(raw: str) -> Decimal | None:
    if _THOUSANDS.match(raw):
        raw = raw.replace(".", "").replace(",", ".")
    else:
        raw = raw.replace(",", ".")
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return None
    return value.quantize(Decimal("0.01")) if value > 0 else None


def parse_brl_amounts(text: str) -> set[Decimal]:
    """Amounts written as ``R$ 1.500,00``, ``R$1500``, ``1500,00 reais`` or ``1.500 reais``."""
    found: set[Decimal] = set()
    for pattern in (_AFTER_SYMBOL, _BEFORE_WORD):
        for match in pattern.finditer(text):
            value = _to_decimal(match.group(1))
            if value is not None:
                found.add(value)
    return found


def parse_money_input(raw: str) -> str:
    """Form input like ``1.500,00``, ``R$ 1500,5`` or ``1500.00`` -> a dot-decimal string.

    It only normalizes the notation; the caller validates the value (positive, 2 places).
    """
    text = re.sub(r"(?i)r\$|\s", "", raw or "")
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    return text
