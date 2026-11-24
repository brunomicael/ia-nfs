"""Panel: review queue and request detail (gestor and operador); actions are gestor only."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from starlette.responses import Response

from apps.panel.common import STATUS_LABELS, render
from core.security.deps import current_user, require_gestor, verify_csrf
from core.workflow.machine import InvalidTransitionError
from database.models import User
from database.session import get_session
from modules.clients import service as clients
from modules.review import service

router = APIRouter(prefix="/panel", dependencies=[Depends(current_user), Depends(verify_csrf)])
Db = Annotated[Session, Depends(get_session)]
AnyUser = Annotated[User, Depends(current_user)]
Gestor = Annotated[User, Depends(require_gestor)]

NOTICES = {
    "approved": "Emissão aprovada. A transmissão da nota acontece em etapa posterior.",
    "rejected": "Solicitação rejeitada.",
    "cancelled": "Solicitação cancelada.",
}


def _parse_uuid(value: str | None) -> uuid.UUID | None:
    try:
        return uuid.UUID(value) if value else None
    except ValueError:
        return None


@router.get("/queue")
def queue(
    request: Request,
    db: Db,
    user: AnyUser,
    status: str | None = None,
    client: str | None = None,
    done: str | None = None,
) -> Response:
    items = service.list_queue(db, user, status=status or None, client_id=_parse_uuid(client))
    return render(
        request,
        "queue.html",
        user=user,
        items=items,
        clients=clients.list_clients(db, user),
        statuses=[(s, STATUS_LABELS[s]) for s in service.known_statuses()],
        selected_status=status or "",
        selected_client=client or "",
        notice=NOTICES.get(done or ""),
    )


def _detail_page(
    request: Request,
    db: Session,
    user: User,
    request_id: uuid.UUID,
    *,
    status_code: int = 200,
    error: str | None = None,
    notice: str | None = None,
    reason: str = "",
) -> Response:
    detail = service.get_detail(db, user, request_id)
    return render(
        request, "request_detail.html", status_code=status_code, user=user, d=detail,
        error=error, notice=notice, reason=reason,
    )  # fmt: skip


@router.get("/requests/{request_id}")
def detail(
    request: Request, request_id: uuid.UUID, db: Db, user: AnyUser, done: str | None = None
) -> Response:
    return _detail_page(request, db, user, request_id, notice=NOTICES.get(done or ""))


@router.post("/requests/{request_id}/approve")
def approve(request: Request, request_id: uuid.UUID, db: Db, user: Gestor) -> Response:
    try:
        service.approve(db, user, request_id)
    except (service.ApprovalBlockedError, InvalidTransitionError) as exc:
        return _detail_page(request, db, user, request_id, status_code=409, error=str(exc))
    return RedirectResponse(f"/panel/requests/{request_id}?done=approved", status_code=303)


@router.post("/requests/{request_id}/reject")
async def reject(request: Request, request_id: uuid.UUID, db: Db, user: Gestor) -> Response:
    form = await request.form()
    reason = str(form.get("reason") or "")
    try:
        service.reject(db, user, request_id, reason)
    except service.ReasonRequiredError as exc:
        return _detail_page(
            request, db, user, request_id, status_code=422, error=str(exc), reason=reason
        )
    except InvalidTransitionError as exc:
        return _detail_page(request, db, user, request_id, status_code=409, error=str(exc))
    return RedirectResponse(f"/panel/requests/{request_id}?done=rejected", status_code=303)


@router.post("/requests/{request_id}/cancel")
async def cancel(request: Request, request_id: uuid.UUID, db: Db, user: Gestor) -> Response:
    form = await request.form()
    try:
        service.cancel(db, user, request_id, str(form.get("reason") or ""))
    except InvalidTransitionError as exc:
        return _detail_page(request, db, user, request_id, status_code=409, error=str(exc))
    return RedirectResponse("/panel/queue?done=cancelled", status_code=303)
