"""Panel: readiness matrix (clients x phases) and the register of verified official sources."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.responses import Response

from apps.panel.common import render
from apps.panel.forms import errors_pt
from core.security.deps import current_user, require_gestor, verify_csrf
from database.models import User
from database.session import get_session
from modules.clients.service import NotFoundError
from modules.readiness import service
from modules.readiness.checklist import NOTICE, PHASES
from modules.readiness.sources import (
    SourceIn,
    confirm_source,
    create_source,
    list_sources,
    load_seed_sources,
)

router = APIRouter(
    prefix="/panel/readiness", dependencies=[Depends(current_user), Depends(verify_csrf)]
)
Gestor = Annotated[User, Depends(require_gestor)]
Db = Annotated[Session, Depends(get_session)]


def _page(
    request: Request, db: Session, user: User, status: int = 200,
    values: dict[str, Any] | None = None, errors: dict[str, str] | None = None,
) -> Response:  # fmt: skip
    return render(
        request,
        "readiness.html",
        status_code=status,
        user=user,
        notice=NOTICE,
        phases=PHASES,
        rows=service.office_readiness(db, user),
        sources=list_sources(db, user.tenant_id),
        values=values or {},
        errors=errors or {},
    )


@router.get("/")
def matrix(request: Request, db: Db, user: Gestor) -> Response:
    return _page(request, db, user)


@router.post("/sources")
async def add_source(request: Request, db: Db, user: Gestor) -> Response:
    data = await request.form()
    values = {k: v for k, v in data.items() if k != "csrf_token" and isinstance(v, str)}
    try:
        create_source(db, user, SourceIn(**{k: v or None for k, v in values.items()}))
    except ValidationError as exc:
        return _page(request, db, user, 422, values, errors_pt(exc))
    return RedirectResponse("/panel/readiness/#fontes", status_code=303)


@router.post("/sources/load-initial")
def load_initial(db: Db, user: Gestor) -> Response:
    load_seed_sources(db, user)
    return RedirectResponse("/panel/readiness/#fontes", status_code=303)


@router.post("/sources/{source_id}/confirm")
def confirm(source_id: uuid.UUID, db: Db, user: Gestor) -> Response:
    try:
        confirm_source(db, user, source_id)
    except NotFoundError:
        return Response(status_code=404)
    return RedirectResponse("/panel/readiness/#fontes", status_code=303)
