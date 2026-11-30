"""Pydantic schemas for the client registry (messages in Portuguese)."""

import uuid
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from modules.clients.phone import normalize_phone
from modules.clients.validation import (
    normalize_cnpj,
    normalize_uf,
    validate_aliquota_iss,
    validate_municipio_ibge,
)

Text200 = Annotated[str, Field(min_length=1, max_length=200)]
Regime = Literal["simples_nacional", "lucro_presumido", "lucro_real", "mei"]
Anexo = Literal["I", "II", "III", "IV", "V"]
OpcaoIbsCbs = Literal["no_das", "regime_regular", "nao_informado"]


class _In(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class ClientIn(_In):
    cnpj: str
    razao_social: Text200
    nome_contato: str | None = Field(default=None, max_length=200)
    regime_tributario: Regime
    municipio_ibge: str
    uf: str
    inscricao_municipal: str | None = Field(default=None, max_length=30)
    anexo_simples: Anexo | None = None
    opcao_ibs_cbs: OpcaoIbsCbs = "nao_informado"

    _cnpj = field_validator("cnpj")(normalize_cnpj)
    _uf = field_validator("uf")(normalize_uf)
    _ibge = field_validator("municipio_ibge")(validate_municipio_ibge)

    @field_validator("nome_contato", "inscricao_municipal", "anexo_simples", mode="before")
    @classmethod
    def _blank_to_none(cls, v: Any) -> Any:
        return None if isinstance(v, str) and not v.strip() else v


class ClientOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    cnpj: str
    razao_social: str
    nome_contato: str | None
    regime_tributario: str
    municipio_ibge: str
    uf: str
    inscricao_municipal: str | None
    anexo_simples: str | None
    opcao_ibs_cbs: str
    situacao: str


class ContactIn(_In):
    telefone: str
    nome: str | None = Field(default=None, max_length=200)
    autorizado_a_solicitar: bool = False

    _tel = field_validator("telefone")(normalize_phone)


class ContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    client_id: uuid.UUID
    telefone_e164: str
    nome: str | None
    autorizado_a_solicitar: bool


class ProfileIn(_In):
    nome: Text200
    palavras_chave: list[str]
    cod_servico_nacional: Annotated[str, Field(min_length=1, max_length=20)]
    cod_tributacao_municipal: str | None = Field(default=None, max_length=20)
    nbs: str | None = Field(default=None, max_length=20)
    descricao_padrao: Annotated[str, Field(min_length=1)]
    aliquota_iss: Decimal
    retencao_iss: bool = False
    tomador_padrao: dict[str, Any] | None = None
    ativo: bool = True
    # CBS/IBS preview only (Calculadora RTC – Simples Nacional); never used in the DPS.
    c_ativ_sn: str | None = None  # atividade do Simples Nacional, 2 dígitos
    c_class_trib: str | None = None  # classificação tributária IBS/CBS, 6 dígitos

    _aliquota = field_validator("aliquota_iss")(validate_aliquota_iss)

    @field_validator("palavras_chave")
    @classmethod
    def _keywords(cls, v: list[str]) -> list[str]:
        cleaned = [k.strip().lower() for k in v if k and k.strip()]
        if not cleaned:
            raise ValueError("Informe ao menos uma palavra-chave")
        return cleaned

    @field_validator("cod_tributacao_municipal", "nbs", "c_ativ_sn", "c_class_trib", mode="before")
    @classmethod
    def _blank_to_none(cls, v: Any) -> Any:
        return None if isinstance(v, str) and not v.strip() else v

    @field_validator("c_ativ_sn")
    @classmethod
    def _c_ativ_sn(cls, v: str | None) -> str | None:
        if v is not None and not (len(v) == 2 and v.isdigit()):
            raise ValueError("Informe os 2 dígitos da atividade do Simples Nacional (ex.: 01)")
        return v

    @field_validator("c_class_trib")
    @classmethod
    def _c_class_trib(cls, v: str | None) -> str | None:
        if v is not None and not (len(v) == 6 and v.isdigit()):
            raise ValueError("Informe os 6 dígitos da classificação tributária (ex.: 000001)")
        return v


class ProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    client_id: uuid.UUID
    nome: str
    palavras_chave: list[str]
    cod_servico_nacional: str
    cod_tributacao_municipal: str | None
    nbs: str | None
    descricao_padrao: str
    aliquota_iss: Decimal
    retencao_iss: bool
    tomador_padrao: dict[str, Any] | None
    ativo: bool
    c_ativ_sn: str | None = None
    c_class_trib: str | None = None
