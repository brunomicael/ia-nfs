"""Structured output the model must return (validated again by the backend)."""

import re
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

INTENTS = (
    "emitir_nota_fiscal",
    "declaracao_faturamento",
    "recalcular_guia",
    "atualizar_parcelamento",
    "consultar_documento",
    "consultar_solicitacao",
    "atendimento_humano",
    "fora_de_contexto",
)
Intent = Literal[
    "emitir_nota_fiscal",
    "declaracao_faturamento",
    "recalcular_guia",
    "atualizar_parcelamento",
    "consultar_documento",
    "consultar_solicitacao",
    "atendimento_humano",
    "fora_de_contexto",
]
_COMPETENCE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class TomadorHint(BaseModel):
    """Only the name comes from the model; the document is parsed by code (privacy)."""

    model_config = ConfigDict(extra="forbid")
    nome: str | None


class Extraction(BaseModel):
    # All fields are required (nullable where optional): the schema stays strict for the API.
    model_config = ConfigDict(extra="forbid")

    intent: Intent
    service_profile_id: str | None
    service_profile_hint: str | None
    amount: str | None  # decimal string with a dot, never a float
    description_extra: str | None
    tomador: TomadorHint
    competence: str | None  # YYYY-MM
    missing_fields: list[str]
    confidence: float = Field(ge=0, le=1)
    summary_for_manager: str

    @field_validator("amount")
    @classmethod
    def _amount_is_decimal(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            parsed = Decimal(value)
        except InvalidOperation as exc:
            raise ValueError("amount deve ser um decimal com ponto, ex.: '1500.00'") from exc
        if not parsed.is_finite() or parsed <= 0:
            raise ValueError("amount deve ser positivo")
        return value

    @field_validator("competence")
    @classmethod
    def _competence_format(cls, value: str | None) -> str | None:
        if value is not None and not _COMPETENCE.match(value):
            raise ValueError("competence deve estar no formato AAAA-MM")
        return value

    @property
    def amount_decimal(self) -> Decimal | None:
        return Decimal(self.amount).quantize(Decimal("0.01")) if self.amount else None
