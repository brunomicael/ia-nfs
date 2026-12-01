"""Panel screen: Configurações → Menu automático (gestor only)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from starlette.responses import Response

from apps.panel.common import render
from core.config import Settings, get_settings
from core.security.deps import current_user, require_gestor, verify_csrf
from database.models import User
from database.session import get_session
from modules.intake_flow.settings import get_state, set_enabled

router = APIRouter(
    prefix="/panel/settings/auto-replies",
    dependencies=[Depends(current_user), Depends(verify_csrf)],
)
Gestor = Annotated[User, Depends(require_gestor)]
Db = Annotated[Session, Depends(get_session)]
Config = Annotated[Settings, Depends(get_settings)]


@router.get("")
def show(request: Request, db: Db, user: Gestor, settings: Config) -> Response:
    return render(
        request,
        "auto_replies.html",
        user=user,
        state=get_state(db, user.tenant_id, settings),
        saved=request.query_params.get("saved") == "1",
    )


@router.post("")
async def save(request: Request, db: Db, user: Gestor, settings: Config) -> Response:
    form = await request.form()
    set_enabled(db, user, "enabled" in form, settings)
    return RedirectResponse("/panel/settings/auto-replies?saved=1", status_code=303)
