"""Simples Nacional effective CBS/IBS rates typed by the manager (one record per client and month).

Rates are percentage points as ``Decimal`` (0-100, up to 4 decimal places) and are stored as decimal
strings in the calculator's own shape, because the calculator uses every digit it receives.
They feed only the informational CBS/IBS preview; nothing here is ever estimated.
"""

import re
import uuid
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

Anexo = Literal["I", "II", "III", "IV", "V"]
ANEXOS: tuple[Anexo, ...] = ("I", "II", "III", "IV", "V")
WITH_ISS: frozenset[str] = frozenset({"III", "IV", "V"})
MONTH = re.compile(r"^(\d{4})-(\d{2})(?:-\d{2})?$")


def _rate(value: Any) -> Decimal | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        rate = Decimal(str(value).strip().replace(",", "."))
    except InvalidOperation as exc:
        raise ValueError("Alíquota inválida: use um número como 2,3874") from exc
    if not rate.is_finite() or rate < 0 or rate > 100:
        raise ValueError("A alíquota deve estar entre 0 e 100")
    exponent = rate.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -4:
        raise ValueError("Use no máximo 4 casas decimais")
    return rate


class _In(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class RatePair(_In):
    p_cbs: Decimal | None = None
    p_ibs: Decimal | None = None

    _rates = field_validator("p_cbs", "p_ibs", mode="before")(lambda cls, v: _rate(v))

    def empty(self) -> bool:
        return self.p_cbs is None and self.p_ibs is None


class AnexoRates(RatePair):
    sem_redistribuicao_iss: RatePair | None = None


def parse_competencia(value: Any) -> date:
    if isinstance(value, date):
        return value.replace(day=1)
    m = MONTH.match(str(value or "").strip())
    if not m or not 1 <= int(m[2]) <= 12:
        raise ValueError("Informe a competência no formato AAAA-MM")
    return date(int(m[1]), int(m[2]), 1)


class SnRatesIn(_In):
    competencia: date
    fator_r: bool | None = None
    impedimento_sublimite: bool = False
    anexos: dict[Anexo, AnexoRates]

    @field_validator("competencia", mode="before")
    @classmethod
    def _competencia(cls, v: Any) -> date:
        return parse_competencia(v)

    @model_validator(mode="after")
    def _consistent(self) -> "SnRatesIn":
        filled = {k: v for k, v in self.anexos.items() if not v.empty()}
        if not any(v.p_cbs is not None for v in filled.values()):
            raise ValueError("Informe a alíquota de CBS de ao menos um anexo")
        for anexo, rates in filled.items():
            pairs: list[RatePair] = [rates]
            if rates.sem_redistribuicao_iss is not None:
                if anexo not in WITH_ISS:
                    raise ValueError(f"Anexo {anexo}: o par sem redistribuição do ISS só vale "
                                     "para os anexos III, IV e V")  # fmt: skip
                if not rates.sem_redistribuicao_iss.empty():
                    pairs.append(rates.sem_redistribuicao_iss)
            for pair in pairs:
                if pair.p_cbs is None:
                    raise ValueError(f"Anexo {anexo}: informe a alíquota de CBS")
                if pair.p_ibs is None and not self.impedimento_sublimite:
                    raise ValueError(
                        f"Anexo {anexo}: informe a alíquota de IBS "
                        "(só pode ficar vazia com impedimento por sublimite)"
                    )
        self.anexos = filled
        return self

    def anexos_json(self) -> dict[str, Any]:
        """The stored shape, which mirrors the calculator contract (decimal strings)."""

        def pair(p: RatePair) -> dict[str, str | None]:
            return {"pCBSSN": _text(p.p_cbs), "pIBSSN": _text(p.p_ibs)}

        result: dict[str, Any] = {}
        for anexo in ANEXOS:
            rates = self.anexos.get(anexo)
            if rates is None:
                continue
            entry: dict[str, Any] = pair(rates)
            sem = rates.sem_redistribuicao_iss
            if sem is not None and not sem.empty():
                entry["semRedistribuicaoISS"] = pair(sem)
            result[anexo] = entry
        return result


def _text(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


class SnRatesOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    client_id: uuid.UUID
    competencia: date
    fator_r: bool | None
    impedimento_sublimite: bool
    anexos: dict[str, Any]
