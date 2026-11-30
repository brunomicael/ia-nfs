"""JSON actions on service requests: approve, retries, send, reject, cancel (gestor, CSRF)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from apps.api.deps.whatsapp import get_whatsapp_client
from apps.api.routers.documents import get_document_storage
from apps.api.routers.whatsapp import get_job_queue
from core.config import Settings, get_settings
from core.security.deps import current_user, require_gestor, verify_csrf
from core.workflow.machine import InvalidTransitionError
from database.models import User
from database.session import get_session
from modules.delivery.service import MAX_TEXT_CHARS, DeliveryRefusedError
from modules.documents.storage import DocumentStorage
from modules.nfse.drafts import DraftEditError, DraftNotEditableError, edit_draft
from modules.review import service
from modules.whatsapp.client import WhatsAppClient
from modules.whatsapp.queue import JobQueue

router = APIRouter(prefix="/requests", dependencies=[Depends(current_user), Depends(verify_csrf)])
Gestor = Annotated[User, Depends(require_gestor)]
Db = Annotated[Session, Depends(get_session)]
AnyUser = Annotated[User, Depends(current_user)]
Config = Annotated[Settings, Depends(get_settings)]
Queue = Annotated[JobQueue, Depends(get_job_queue)]
WhatsApp = Annotated[WhatsAppClient, Depends(get_whatsapp_client)]
Storage = Annotated[DocumentStorage, Depends(get_document_storage)]


class SendIn(BaseModel):
    text: str | None = Field(default=None, max_length=MAX_TEXT_CHARS)


class ReasonIn(BaseModel):
    reason: str | None = None


def _conflict(message: str) -> JSONResponse:
    # Returned (not raised) so the transaction commits and keeps the audit of the refusal.
    return JSONResponse({"detail": message}, status_code=409)


@router.post("/{request_id}/approve")
def approve(request_id: uuid.UUID, db: Db, user: Gestor, queue: Queue) -> JSONResponse:
    try:
        approval = service.approve(db, user, request_id)
    except service.RequestNotFoundError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=404)
    except (service.ApprovalBlockedError, InvalidTransitionError) as exc:
        return _conflict(str(exc))
    queued = service.start_emission(db, queue, request_id)  # commits, then queues; never transmits
    return JSONResponse(
        {
            "id": str(request_id),
            "status": "approved_emission",
            "approval_id": str(approval.id),
            "emission_queued": queued,
        }
    )


@router.post("/{request_id}/retry-emission")
def retry_emission(request_id: uuid.UUID, db: Db, user: Gestor, queue: Queue) -> JSONResponse:
    try:
        service.retry_emission(db, user, request_id)
    except service.RequestNotFoundError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=404)
    except (service.RetryNotAllowedError, InvalidTransitionError) as exc:
        return _conflict(str(exc))
    queued = service.start_emission(db, queue, request_id)
    return JSONResponse({"id": str(request_id), "status": "approved_emission",
                         "emission_queued": queued})  # fmt: skip


@router.post("/{request_id}/retry-danfse")
def retry_danfse(request_id: uuid.UUID, db: Db, user: Gestor, queue: Queue) -> JSONResponse:
    try:
        service.retry_danfse(db, user, request_id)
    except service.RequestNotFoundError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=404)
    except service.RetryNotAllowedError as exc:
        return _conflict(str(exc))
    queued = service.start_danfse(db, queue, request_id)  # commits, then queues
    return JSONResponse({"id": str(request_id), "status": "issued", "danfse_queued": queued})


@router.post("/{request_id}/send")
def send(
    request_id: uuid.UUID,
    body: SendIn,
    db: Db,
    user: Gestor,
    wa: WhatsApp,
    storage: Storage,
    settings: Config,
) -> JSONResponse:
    """Send the DANFSe (or the clarification question) to the client: the manager's explicit act."""
    try:
        result = service.send_message(
            db, user, request_id, text=body.text, wa=wa, storage=storage,
            template_name=settings.whatsapp_template_documento_pronto,
            template_language=settings.whatsapp_template_language,
        )  # fmt: skip
    except service.RequestNotFoundError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=404)
    except service.SendNotAllowedError as exc:
        return _conflict(str(exc))
    except DeliveryRefusedError as exc:
        return _conflict(exc.motivo)
    if result.outcome == "failed":
        return JSONResponse({"detail": result.error, "outcome": "failed"}, status_code=502)
    return JSONResponse(
        {"id": str(request_id), "outcome": result.outcome, "wa_message_id": result.wa_message_id}
    )


@router.post("/{request_id}/rtc-preview")
def rtc_preview(request_id: uuid.UUID, db: Db, user: AnyUser, queue: Queue) -> JSONResponse:
    """Recalculate the informational CBS/IBS preview of the current draft (gestor or operador)."""
    try:
        versao = service.request_rtc_preview(db, user, request_id)
    except service.RequestNotFoundError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=404)
    except service.PreviewNotAllowedError as exc:
        return _conflict(str(exc))
    queued = service.start_rtc_preview(db, queue, request_id, versao)
    return JSONResponse(
        {"id": str(request_id), "draft_versao": versao, "previa_enfileirada": queued}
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


class DraftEditIn(BaseModel):
    """Only what the manager/operator may change; fiscal data comes from the registered profile."""

    model_config = ConfigDict(extra="forbid")
    valor: str | None = None  # decimal string with a dot, e.g. "1500.00"
    descricao: str | None = None
    tomador_nome: str | None = None
    tomador_documento: str | None = None
    competencia: str | None = None  # YYYY-MM
    profile_id: str | None = None


@router.patch("/{request_id}/draft")
def patch_draft(
    request_id: uuid.UUID,
    body: DraftEditIn,
    db: Db,
    user: AnyUser,
    settings: Config,
    queue: Queue,
) -> JSONResponse:
    changes = {name: getattr(body, name) for name in body.model_fields_set}
    try:
        result = edit_draft(db, user, request_id, changes, xsd_version=settings.nfse_xsd_version)
    except service.RequestNotFoundError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=404)
    except DraftNotEditableError as exc:
        return _conflict(str(exc))
    except DraftEditError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=422)
    payload = {
        "versao": result.draft.versao,
        "valida": result.valid,
        "erros": result.errors,
        "dps_gerada": bool(result.draft.dps_xml),
        "status": result.status,
        "previa_enfileirada": False,
    }
    if result.valid and result.draft.dps_xml:  # commits the edit, then queues the CBS/IBS preview
        payload["previa_enfileirada"] = service.start_rtc_preview(
            db, queue, request_id, result.draft.versao
        )
    return JSONResponse(payload)
