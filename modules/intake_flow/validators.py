"""Deterministic validators of the guided answers (pure; no AI, no I/O)."""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from modules.requests.amounts import parse_brl_amounts, parse_money_input
from modules.requests.documents import extract_documents
from modules.requests.profiles import normalize

SKIP_WORDS = frozenset({"pular", "pula", "nao", "nao sei", "sem"})
MAX_NAME = 150
MAX_VALUE = Decimal("99999999.99")


@dataclass(frozen=True)
class Tomador:
    tipo: str  # "cpf" | "cnpj"
    documento: str  # digits only


def is_skip(text: str) -> bool:
    return normalize(text) in SKIP_WORDS


def parse_valor(text: str) -> Decimal | None:
    """One positive amount with at most 2 decimals: ``R$ 1.500,00``, ``1500``, ``1.500,5``."""
    amounts = parse_brl_amounts(text)
    if len(amounts) == 1:
        value: Decimal | None = next(iter(amounts))
    elif amounts:
        return None  # ambiguous: more than one amount
    else:
        try:
            value = Decimal(parse_money_input(text))
        except InvalidOperation:
            return None
    if value is None or not value.is_finite() or value <= 0 or value > MAX_VALUE:
        return None
    if value != value.quantize(Decimal("0.01")):
        return None
    return value.quantize(Decimal("0.01"))


def parse_choice(text: str, size: int) -> int | None:
    """A menu/list number between 1 and ``size`` (digits only, optional trailing dot)."""
    match = re.fullmatch(r"\s*(\d{1,2})\s*[.)-]?\s*", text or "")
    if match is None:
        return None
    number = int(match.group(1))
    return number if 1 <= number <= size else None


def parse_tomador_documento(text: str) -> Tomador | None:
    found = extract_documents(text)
    if len(found) != 1:
        return None
    return Tomador(found[0].tipo, found[0].numero)


def parse_nome(text: str) -> str | None:
    name = re.sub(r"\s+", " ", (text or "").strip())
    if len(name) < 2 or len(name) > MAX_NAME or not re.search(r"[A-Za-zÀ-ÿ]", name):
        return None
    return name


def parse_competencia(text: str, today: date) -> date | None:
    """``MM/AAAA`` or ``AAAA-MM`` (day 1), not in the future and not older than 5 years."""
    raw = (text or "").strip()
    match = re.fullmatch(r"(\d{1,2})\s*[/-]\s*(\d{4})", raw) or re.fullmatch(
        r"(\d{4})\s*[/-]\s*(\d{1,2})", raw
    )
    if match is None:
        return None
    a, b = int(match.group(1)), int(match.group(2))
    month, year = (a, b) if b > 12 else (b, a)
    if not 1 <= month <= 12:
        return None
    competence = date(year, month, 1)
    first_of_today = today.replace(day=1)
    if competence > first_of_today or competence.year < today.year - 5:
        return None
    return competence
