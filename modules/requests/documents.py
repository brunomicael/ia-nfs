"""CPF/CNPJ handling for messages: redact before the AI, extract by code."""

import re
from dataclasses import dataclass

from modules.clients.validation import normalize_cnpj

_CNPJ = re.compile(r"(?<!\d)\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}(?!\d)")
_CPF = re.compile(r"(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)")


@dataclass(frozen=True)
class Documento:
    tipo: str  # "cpf" | "cnpj"
    numero: str  # digits only


def is_valid_cpf(raw: str) -> bool:
    digits = re.sub(r"\D", "", raw)
    if len(digits) != 11 or len(set(digits)) == 1:
        return False
    for size in (9, 10):
        total = sum(int(d) * w for d, w in zip(digits[:size], range(size + 1, 1, -1), strict=True))
        check = (total * 10) % 11 % 10
        if check != int(digits[size]):
            return False
    return True


def _is_cnpj(raw: str) -> bool:
    try:
        normalize_cnpj(raw)
    except ValueError:
        return False
    return True


def _punctuated(raw: str) -> bool:
    return any(c in raw for c in ".-/")


def redact_documents(text: str) -> str:
    """Replace CPF/CNPJ by placeholders. Plain digit runs are masked only if they validate."""

    def cnpj(m: re.Match[str]) -> str:
        return "[CNPJ]" if _punctuated(m.group()) or _is_cnpj(m.group()) else m.group()

    def cpf(m: re.Match[str]) -> str:
        return "[CPF]" if _punctuated(m.group()) or is_valid_cpf(m.group()) else m.group()

    return _CPF.sub(cpf, _CNPJ.sub(cnpj, text))


def extract_documents(text: str) -> list[Documento]:
    """Valid CPF/CNPJ found in the text, unique, in order of appearance."""
    found: list[tuple[int, Documento]] = []
    for match in _CNPJ.finditer(text):
        if _is_cnpj(match.group()):
            found.append((match.start(), Documento("cnpj", re.sub(r"\D", "", match.group()))))
    covered = [(m.start(), m.end()) for m in _CNPJ.finditer(text)]
    for match in _CPF.finditer(text):
        inside = any(s <= match.start() < e for s, e in covered)
        if not inside and is_valid_cpf(match.group()):
            found.append((match.start(), Documento("cpf", re.sub(r"\D", "", match.group()))))
    unique: list[Documento] = []
    for _, doc in sorted(found, key=lambda x: x[0]):
        if doc not in unique:
            unique.append(doc)
    return unique
