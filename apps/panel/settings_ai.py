"""Panel screen: Configurações → Inteligência artificial (gestor only)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.responses import Response

from apps.api.deps.ai import get_credential_store, get_provider_factory
from apps.panel.common import render
from apps.panel.forms import errors_pt
from core.ai.provider import ProviderFactory
from core.config import Settings, get_settings
from core.security.credentials import CredentialStore, MasterKeyError
from core.security.deps import current_user, require_gestor, verify_csrf
from database.models import User
from database.session import get_session
from modules.ai_settings.service import (
    AiSettingsUpdate,
    KeyRejectedError,
    alerts,
    get_view,
    update_settings,
    usage_report,
)

router = APIRouter(
    prefix="/panel/settings/ai", dependencies=[Depends(current_user), Depends(verify_csrf)]
)
Gestor = Annotated[User, Depends(require_gestor)]
Db = Annotated[Session, Depends(get_session)]
Config = Annotated[Settings, Depends(get_settings)]


def _page(
    request: Request,
    db: Session,
    user: User,
    settings: Settings,
    *,
    status_code: int = 200,
    values: dict[str, Any] | None = None,
    errors: dict[str, str] | None = None,
    error: str | None = None,
) -> Response:
    view = get_view(db, user.tenant_id, settings)
    month, usage = usage_report(db, user.tenant_id)
    shown = values or {
        "model_primary": view.model_primary,
        "model_fallback": view.model_fallback,
        "fallback_enabled": "on" if view.fallback_enabled else "",
        "monthly_token_cap": view.monthly_token_cap or "",
        "confidence_threshold": f"{view.confidence_threshold:.2f}",
    }
    return render(
        request,
        "ai_settings.html",
        status_code=status_code,
        user=user,
        view=view,
        values=shown,
        errors=errors or {},
        error=error,
        month=month,
        usage=usage,
        alerts=alerts(db, user.tenant_id),
        saved=request.query_params.get("saved") == "1",
        key_ok=request.query_params.get("key") == "ok",
    )


@router.get("")
def show(request: Request, db: Db, user: Gestor, settings: Config) -> Response:
    return _page(request, db, user, settings)


@router.post("")
async def save(
    request: Request,
    db: Db,
    user: Gestor,
    settings: Config,
    store: Annotated[CredentialStore, Depends(get_credential_store)],
    factory: Annotated[ProviderFactory, Depends(get_provider_factory)],
) -> Response:
    form = await request.form()
    raw = {k: v for k, v in form.items() if isinstance(v, str)}
    # Echo back everything except the key: it must never be rendered again.
    values = {k: v for k, v in raw.items() if k not in ("csrf_token", "api_key")}
    try:
        data = AiSettingsUpdate(
            api_key=raw.get("api_key"),
            model_primary=raw.get("model_primary") or None,
            model_fallback=raw.get("model_fallback") or None,
            fallback_enabled="fallback_enabled" in raw,
            monthly_token_cap=(raw.get("monthly_token_cap") or None),
            confidence_threshold=(raw.get("confidence_threshold") or "0.8").replace(",", "."),
        )
        update_settings(db, user, data, store=store, provider_factory=factory, settings=settings)
    except ValidationError as exc:
        return _page(request, db, user, settings, status_code=422, values=values,
                     errors=errors_pt(exc))  # fmt: skip
    except KeyRejectedError as exc:
        return _page(request, db, user, settings, status_code=422, values=values, error=str(exc))
    except MasterKeyError as exc:
        return _page(request, db, user, settings, status_code=503, values=values, error=str(exc))
    target = "/panel/settings/ai?saved=1" + ("&key=ok" if data.api_key else "")
    return RedirectResponse(target, status_code=303)
