"""JSON API for the office's automatic-menu switch (gestor only; CSRF header on writes)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from core.config import Settings, get_settings
from core.security.deps import current_user, require_gestor, verify_csrf
from database.models import User
from database.session import get_session
from modules.intake_flow.settings import AutoRepliesState, get_state, set_enabled

router = APIRouter(
    prefix="/settings/auto-replies", dependencies=[Depends(current_user), Depends(verify_csrf)]
)
Gestor = Annotated[User, Depends(require_gestor)]
Db = Annotated[Session, Depends(get_session)]
Config = Annotated[Settings, Depends(get_settings)]


class AutoRepliesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


def _body(state: AutoRepliesState) -> dict[str, Any]:
    return {"master_enabled": state.master_enabled, "enabled": state.office_enabled,
            "active": state.active}  # fmt: skip


@router.get("")
def read(db: Db, user: Gestor, settings: Config) -> dict[str, Any]:
    return _body(get_state(db, user.tenant_id, settings))


@router.put("")
def write(data: AutoRepliesIn, db: Db, user: Gestor, settings: Config) -> dict[str, Any]:
    return _body(set_enabled(db, user, data.enabled, settings))
