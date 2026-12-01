"""e-CAC procuration of a client (manager-typed; no secret is ever stored here)."""

import uuid
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_validator

Situacao = Literal["pendente", "ativa", "revogada", "expirada"]
Verificacao = Literal["manual", "consulta_oficial"]


class ProcurationIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    servicos: list[str] = []
    validade: date | None = None
    situacao: Situacao = "pendente"
    verificada_em: date | None = None
    forma_verificacao: Verificacao = "manual"
    observacao: str | None = None

    @field_validator("servicos", mode="before")
    @classmethod
    def _servicos(cls, value: Any) -> list[str]:
        items = value.split(",") if isinstance(value, str) else (value or [])
        cleaned = [str(i).strip() for i in items if str(i).strip()]
        return list(dict.fromkeys(cleaned))

    @field_validator("observacao")
    @classmethod
    def _blank_to_none(cls, value: str | None) -> str | None:
        return value or None


class ProcurationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    client_id: uuid.UUID
    servicos: list[str]
    validade: date | None
    situacao: Situacao
    situacao_efetiva: Situacao
    utilizavel: bool
    verificada_em: date | None
    forma_verificacao: Verificacao
    desatualizada: bool
    observacao: str | None
