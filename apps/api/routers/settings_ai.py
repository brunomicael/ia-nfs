"""JSON API for the office's AI settings (gestor only; CSRF header on writes)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from apps.api.deps.ai import get_credential_store, get_provider_factory
from core.ai.provider import ProviderFactory
from core.config import Settings, get_settings
from core.security.credentials import CredentialStore, MasterKeyError
from core.security.deps import current_user, require_gestor, verify_csrf
from database.models import User
from database.session import get_session
from modules.ai_settings.service import (
    AiSettingsUpdate,
    KeyRejectedError,
    get_view,
    update_settings,
    usage_report,
)

router = APIRouter(
    prefix="/settings/ai", dependencies=[Depends(current_user), Depends(verify_csrf)]
)
Gestor = Annotated[User, Depends(require_gestor)]
Db = Annotated[Session, Depends(get_session)]
Config = Annotated[Settings, Depends(get_settings)]


@router.get("")
def read_settings(db: Db, user: Gestor, settings: Config) -> dict[str, Any]:
    view = get_view(db, user.tenant_id, settings)
    return {
        "configured": view.configured,
        "key_last4": view.key_last4,
        "provider": view.provider,
        "model_primary": view.model_primary,
        "model_fallback": view.model_fallback,
        "fallback_enabled": view.fallback_enabled,
        "monthly_token_cap": view.monthly_token_cap,
        "confidence_threshold": view.confidence_threshold,
    }


@router.put("")
def write_settings(
    data: AiSettingsUpdate,
    db: Db,
    user: Gestor,
    settings: Config,
    store: Annotated[CredentialStore, Depends(get_credential_store)],
    factory: Annotated[ProviderFactory, Depends(get_provider_factory)],
) -> dict[str, Any]:
    try:
        update_settings(db, user, data, store=store, provider_factory=factory, settings=settings)
    except KeyRejectedError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except MasterKeyError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return read_settings(db, user, settings)


@router.get("/usage")
def read_usage(db: Db, user: Gestor) -> dict[str, Any]:
    month, rows = usage_report(db, user.tenant_id)
    return {
        "month": month,
        "total_tokens": sum(r.input_tokens + r.output_tokens for r in rows),
        "models": [
            {"model": r.modelo, "calls": r.calls, "input_tokens": r.input_tokens,
             "output_tokens": r.output_tokens}
            for r in rows
        ],
    }  # fmt: skip
