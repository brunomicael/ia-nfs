"""JSON actions on service requests: approve, reject, cancel (gestor only, CSRF header)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from core.security.deps import current_user, require_gestor, verify_csrf
from core.workflow.machine import InvalidTransitionError
from database.models import User
from database.session import get_session
from modules.review import service

router = APIRouter(prefix="/requests", dependencies=[Depends(current_user), Depends(verify_csrf)])
Gestor = Annotated[User, Depends(require_gestor)]
Db = Annotated[Session, Depends(get_session)]


class ReasonIn(BaseModel):
    reason: str | None = None


def _conflict(message: str) -> JSONResponse:
    # Returned (not raised) so the transaction commits and keeps the audit of the refusal.
    return JSONResponse({"detail": message}, status_code=409)


@router.post("/{request_id}/approve")
def approve(request_id: uuid.UUID, db: Db, user: Gestor) -> JSONResponse:
    try:
        approval = service.approve(db, user, request_id)
    except service.RequestNotFoundError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=404)
    except (service.ApprovalBlockedError, InvalidTransitionError) as exc:
        return _conflict(str(exc))
    return JSONResponse(
        {"id": str(request_id), "status": "approved_emission", "approval_id": str(approval.id)}
    )


@router.post("/{request_id}/reject")
def reject(request_id: uuid.UUID, body: ReasonIn, db: Db, user: Gestor) -> JSONResponse:
    try:
        approval = service.reject(db, user, request_id, body.reason)
    except service.RequestNotFoundError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=404)
    except service.ReasonRequiredError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=422)
    except InvalidTransitionError as exc:
        return _conflict(str(exc))
    return JSONResponse(
        {"id": str(request_id), "status": "rejected", "approval_id": str(approval.id)}
    )


@router.post("/{request_id}/cancel")
def cancel(request_id: uuid.UUID, body: ReasonIn, db: Db, user: Gestor) -> JSONResponse:
    try:
        service.cancel(db, user, request_id, body.reason)
    except service.RequestNotFoundError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=404)
    except InvalidTransitionError as exc:
        return _conflict(str(exc))
    return JSONResponse({"id": str(request_id), "status": "cancelled"})
