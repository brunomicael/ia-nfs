"""Office AI settings: key (vault), models, limits, usage and alerts."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.ai.keys import api_key_ref
from core.ai.provider import AUTH_ERROR, OK, ProviderFactory
from core.audit import record
from core.config import Settings
from core.security.credentials import CredentialError, CredentialStore
from database.models import LlmCall, TenantSettings, User
from modules.ai_settings.usage import ModelUsage, cap_reached, monthly_usage

FAILING_STREAK = 3


class KeyRejectedError(Exception):
    """The key or model failed the pre-save check; nothing was stored."""


@dataclass(frozen=True)
class AiSettingsView:
    """What the API/panel may show. The key itself is never part of it."""

    configured: bool
    key_last4: str | None
    provider: str
    model_primary: str
    model_fallback: str
    fallback_enabled: bool
    monthly_token_cap: int | None
    confidence_threshold: float


@dataclass(frozen=True)
class Alert:
    code: str
    message: str


class AiSettingsUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    api_key: str | None = None  # blank/None keeps the stored key
    model_primary: str | None = Field(default=None, min_length=1, max_length=100)
    model_fallback: str | None = Field(default=None, max_length=100)
    fallback_enabled: bool = True
    monthly_token_cap: int | None = Field(default=None, gt=0)
    confidence_threshold: float = Field(default=0.80, ge=0, le=1)

    @field_validator("api_key", "model_fallback", mode="before")
    @classmethod
    def _blank_to_none(cls, v: object) -> object:
        return None if isinstance(v, str) and not v.strip() else v


def _get_row(session: Session, tenant_id: uuid.UUID) -> TenantSettings | None:
    return session.scalar(select(TenantSettings).where(TenantSettings.tenant_id == tenant_id))


def get_view(session: Session, tenant_id: uuid.UUID, settings: Settings) -> AiSettingsView:
    row = _get_row(session, tenant_id)
    if row is None:
        return AiSettingsView(
            False, None, settings.llm_provider_default, settings.llm_model_primary_default,
            settings.llm_model_fallback_default, True, None, settings.llm_confidence_threshold,
        )  # fmt: skip
    return AiSettingsView(
        configured=bool(row.llm_api_key_ref),
        key_last4=row.llm_key_last4,
        provider=row.llm_provider,
        model_primary=row.llm_model_primary or settings.llm_model_primary_default,
        model_fallback=row.llm_model_fallback or settings.llm_model_fallback_default,
        fallback_enabled=row.llm_fallback_enabled,
        monthly_token_cap=row.llm_monthly_token_cap,
        confidence_threshold=float(row.llm_confidence_threshold),
    )


def update_settings(
    session: Session,
    user: User,
    data: AiSettingsUpdate,
    *,
    store: CredentialStore,
    provider_factory: ProviderFactory,
    settings: Settings,
) -> AiSettingsView:
    """Validate (key + models) BEFORE saving anything; the key goes to the vault only."""
    tenant_id = user.tenant_id
    row = _get_row(session, tenant_id)
    if row is None:
        row = TenantSettings(tenant_id=tenant_id, llm_provider=settings.llm_provider_default)
        session.add(row)
        session.flush()

    primary = data.model_primary or row.llm_model_primary or settings.llm_model_primary_default
    fallback = data.model_fallback
    ref = api_key_ref(tenant_id)

    key = data.api_key
    if key is None and row.llm_api_key_ref:
        try:
            key = store.get(row.llm_api_key_ref)
        except CredentialError:
            key = None
    new_key = data.api_key is not None
    if key is not None:
        provider = provider_factory(key)
        models_to_check = [primary] + ([fallback] if fallback and data.fallback_enabled else [])
        for model in models_to_check:
            check = provider.check_key(model)
            if not check.valid:
                raise KeyRejectedError(check.error or "Chave ou modelo recusado")

    changed = ["models", "limits"]
    if new_key and data.api_key is not None:
        store.put(ref, data.api_key)
        row.llm_api_key_ref = ref
        row.llm_key_last4 = data.api_key[-4:]
        changed.append("api_key")
    row.llm_model_primary = primary
    row.llm_model_fallback = fallback
    row.llm_fallback_enabled = data.fallback_enabled
    row.llm_monthly_token_cap = data.monthly_token_cap
    row.llm_confidence_threshold = Decimal(str(round(data.confidence_threshold, 2)))
    session.flush()
    record(
        session,
        tenant_id=tenant_id,
        actor=str(user.id),
        acao="ai_settings_updated",
        entidade="tenant_settings",
        entidade_id=row.id,
        detalhes={
            "campos": changed,
            "modelo_primario": primary,
            "fallback": data.fallback_enabled,
            "limite": data.monthly_token_cap,
        },
    )
    return get_view(session, tenant_id, settings)


def usage_report(
    session: Session, tenant_id: uuid.UUID, now: datetime | None = None
) -> tuple[str, list[ModelUsage]]:
    now = now or datetime.now(UTC)
    return now.strftime("%Y-%m"), monthly_usage(session, tenant_id, now)


def alerts(session: Session, tenant_id: uuid.UUID, now: datetime | None = None) -> list[Alert]:
    """Problems the manager must know about, derived from current state (no extra table)."""
    now = now or datetime.now(UTC)
    row = _get_row(session, tenant_id)
    found: list[Alert] = []
    if row is None or not row.llm_api_key_ref:
        found.append(
            Alert(
                "not_configured",
                "IA não configurada: cadastre a chave em Configurações → Inteligência artificial. "
                "Pedidos vão para revisão manual.",
            )
        )
        return found
    recent = list(
        session.scalars(
            select(LlmCall)
            .where(LlmCall.tenant_id == tenant_id)
            .order_by(LlmCall.created_at.desc(), LlmCall.id)
            .limit(FAILING_STREAK)
        )
    )
    if recent and recent[0].status == AUTH_ERROR:
        found.append(
            Alert("key_rejected", "A Anthropic recusou a chave da IA. Cadastre uma chave válida.")
        )
    elif len(recent) == FAILING_STREAK and all(c.status != OK for c in recent):
        found.append(
            Alert(
                "ai_failing",
                f"As últimas {FAILING_STREAK} chamadas à IA falharam. Verifique a conta Anthropic.",
            )
        )
    if cap_reached(session, tenant_id, row.llm_monthly_token_cap, now):
        found.append(
            Alert(
                "cap_reached",
                "Limite mensal de tokens da IA atingido: novos pedidos vão para revisão manual.",
            )
        )
    return found
