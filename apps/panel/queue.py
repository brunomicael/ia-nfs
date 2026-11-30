"""Panel: review queue and request detail (gestor and operador); actions are gestor only."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from starlette.responses import Response

from apps.api.deps.whatsapp import get_whatsapp_client
from apps.api.routers.documents import get_document_storage
from apps.api.routers.whatsapp import get_job_queue
from apps.panel.common import STATUS_LABELS, render
from core.config import Settings, get_settings
from core.security.deps import current_user, require_gestor, verify_csrf
from core.workflow.machine import InvalidTransitionError
from database.models import User
from database.session import get_session
from modules.clients import service as clients
from modules.delivery.service import MAX_TEXT_CHARS, DeliveryRefusedError
from modules.documents.storage import DocumentStorage
from modules.nfse.drafts import DraftEditError, DraftNotEditableError, edit_draft
from modules.requests.amounts import parse_money_input
from modules.review import service
from modules.whatsapp.client import WhatsAppClient
from modules.whatsapp.queue import JobQueue

router = APIRouter(prefix="/panel", dependencies=[Depends(current_user), Depends(verify_csrf)])
Db = Annotated[Session, Depends(get_session)]
AnyUser = Annotated[User, Depends(current_user)]
Gestor = Annotated[User, Depends(require_gestor)]
Queue = Annotated[JobQueue, Depends(get_job_queue)]
Config = Annotated[Settings, Depends(get_settings)]
WhatsApp = Annotated[WhatsAppClient, Depends(get_whatsapp_client)]
Storage = Annotated[DocumentStorage, Depends(get_document_storage)]

NOTICES = {
    "draft": "Rascunho atualizado e DPS regenerada.",
    "approved": "Emissão aprovada e enviada para processamento.",
    "approved_noqueue": (
        "Emissão aprovada, mas a fila está indisponível. Use «Tentar emitir novamente»."
    ),
    "retry": "Nova tentativa de emissão enviada para processamento.",
    "danfse": "Nova geração do DANFSe enviada para processamento.",
    "danfse_noqueue": (
        "A fila está indisponível; a geração do DANFSe não foi enfileirada. Tente de novo."
    ),
    "rtc": "Recálculo da prévia CBS/IBS enviado para processamento.",
    "rtc_noqueue": "A fila está indisponível; a prévia CBS/IBS não foi enfileirada. Tente de novo.",
    "sent": "DANFSe enviado ao cliente.",
    "template_sent": (
        "Janela de 24 h fechada: só o template foi enviado. Envie o PDF quando o cliente responder."
    ),
    "question_sent": "Pergunta enviada ao cliente.",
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


def _form_values(detail: service.RequestDetail) -> dict[str, str]:
    """Current draft values, shown in the edit form."""
    draft = detail.draft
    tomador = (draft.tomador if draft else None) or {}
    return {
        "valor": f"{draft.valor:.2f}".replace(".", ",") if draft and draft.valor else "",
        "descricao": (draft.descricao if draft else "") or "",
        "tomador_nome": tomador.get("nome") or "",
        "tomador_documento": tomador.get("documento") or "",
        "competencia": draft.competencia.strftime("%m/%Y") if draft and draft.competencia else "",
        "profile_id": str(draft.profile_id) if draft and draft.profile_id else "",
    }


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
    form: dict[str, str] | None = None,
) -> Response:
    detail = service.get_detail(db, user, request_id)
    return render(
        request, "request_detail.html", status_code=status_code, user=user, d=detail,
        error=error, notice=notice, reason=reason, form=form or _form_values(detail),
    )  # fmt: skip


@router.get("/requests/{request_id}")
def detail(
    request: Request, request_id: uuid.UUID, db: Db, user: AnyUser, done: str | None = None
) -> Response:
    return _detail_page(request, db, user, request_id, notice=NOTICES.get(done or ""))


@router.post("/requests/{request_id}/approve")
def approve(
    request: Request, request_id: uuid.UUID, db: Db, user: Gestor, queue: Queue
) -> Response:
    try:
        service.approve(db, user, request_id)
    except (service.ApprovalBlockedError, InvalidTransitionError) as exc:
        return _detail_page(request, db, user, request_id, status_code=409, error=str(exc))
    queued = service.start_emission(db, queue, request_id)
    done = "approved" if queued else "approved_noqueue"
    return RedirectResponse(f"/panel/requests/{request_id}?done={done}", status_code=303)


@router.post("/requests/{request_id}/retry-emission")
def retry_emission(
    request: Request, request_id: uuid.UUID, db: Db, user: Gestor, queue: Queue
) -> Response:
    try:
        service.retry_emission(db, user, request_id)
    except (service.RetryNotAllowedError, InvalidTransitionError) as exc:
        return _detail_page(request, db, user, request_id, status_code=409, error=str(exc))
    queued = service.start_emission(db, queue, request_id)
    done = "retry" if queued else "approved_noqueue"
    return RedirectResponse(f"/panel/requests/{request_id}?done={done}", status_code=303)


@router.post("/requests/{request_id}/rtc-preview")
def rtc_preview(
    request: Request, request_id: uuid.UUID, db: Db, user: AnyUser, queue: Queue
) -> Response:
    try:
        versao = service.request_rtc_preview(db, user, request_id)
    except service.PreviewNotAllowedError as exc:
        return _detail_page(request, db, user, request_id, status_code=409, error=str(exc))
    queued = service.start_rtc_preview(db, queue, request_id, versao)
    done = "rtc" if queued else "rtc_noqueue"
    return RedirectResponse(f"/panel/requests/{request_id}?done={done}", status_code=303)


@router.post("/requests/{request_id}/retry-danfse")
def retry_danfse(
    request: Request, request_id: uuid.UUID, db: Db, user: Gestor, queue: Queue
) -> Response:
    try:
        service.retry_danfse(db, user, request_id)
    except service.RetryNotAllowedError as exc:
        return _detail_page(request, db, user, request_id, status_code=409, error=str(exc))
    queued = service.start_danfse(db, queue, request_id)
    done = "danfse" if queued else "danfse_noqueue"
    return RedirectResponse(f"/panel/requests/{request_id}?done={done}", status_code=303)


@router.post("/requests/{request_id}/send")
async def send(
    request: Request,
    request_id: uuid.UUID,
    db: Db,
    user: Gestor,
    wa: WhatsApp,
    storage: Storage,
    settings: Config,
) -> Response:
    form = await request.form()
    text = str(form.get("texto") or "")
    if len(text) > MAX_TEXT_CHARS:
        error = f"O texto excede {MAX_TEXT_CHARS} caracteres"
        return _detail_page(request, db, user, request_id, status_code=422, error=error)
    try:
        result = service.send_message(
            db, user, request_id, text=text, wa=wa, storage=storage,
            template_name=settings.whatsapp_template_documento_pronto,
            template_language=settings.whatsapp_template_language,
        )  # fmt: skip
    except (service.SendNotAllowedError, DeliveryRefusedError) as exc:
        message = exc.motivo if isinstance(exc, DeliveryRefusedError) else str(exc)
        db.commit()  # keep the audit of the refusal
        return _detail_page(request, db, user, request_id, status_code=409, error=message)
    if result.outcome == "failed":
        return _detail_page(request, db, user, request_id, status_code=502, error=result.error)
    return RedirectResponse(f"/panel/requests/{request_id}?done={result.outcome}", status_code=303)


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


def _competence(raw: str) -> str:
    """``MM/AAAA`` or ``AAAA-MM`` -> ``AAAA-MM``; anything else is left for validation."""
    text = raw.strip()
    if len(text) == 7 and text[2] == "/":
        return f"{text[3:]}-{text[:2]}"
    return text


@router.post("/requests/{request_id}/draft")
async def edit(
    request: Request,
    request_id: uuid.UUID,
    db: Db,
    user: AnyUser,
    settings: Annotated[Settings, Depends(get_settings)],
    queue: Queue,
) -> Response:
    form = await request.form()
    values = {k: str(v) for k, v in form.items() if k != "csrf_token"}
    current = _form_values(service.get_detail(db, user, request_id))
    changes: dict[str, str | None] = {}
    if values.get("valor", "").strip() and parse_money_input(values["valor"]) != parse_money_input(
        current["valor"]
    ):
        changes["valor"] = parse_money_input(values["valor"])
    for field in ("descricao", "tomador_nome", "tomador_documento"):
        if field in values and values[field].strip() != current[field].strip():
            changes[field] = values[field].strip()
    if values.get("competencia", "").strip() and _competence(values["competencia"]) != _competence(
        current["competencia"]
    ):
        changes["competencia"] = _competence(values["competencia"])
    if values.get("profile_id") and values["profile_id"] != current["profile_id"]:
        changes["profile_id"] = values["profile_id"]
    detail = service.get_detail(db, user, request_id)
    if not changes and detail.draft is not None and detail.draft.validation_errors:
        # nothing typed, but the DPS has errors (or is missing): saving again regenerates it
        changes["descricao"] = values.get("descricao", current["descricao"]).strip()
    try:
        if not changes:
            raise DraftEditError("Nenhuma alteração para salvar")
        result = edit_draft(
            db, user, request_id, dict(changes), xsd_version=settings.nfse_xsd_version
        )
    except DraftEditError as exc:
        return _detail_page(
            request, db, user, request_id, status_code=422, error=str(exc), form=values
        )
    except DraftNotEditableError as exc:
        return _detail_page(
            request, db, user, request_id, status_code=409, error=str(exc), form=values
        )
    if result.valid and result.draft.dps_xml:  # commits the edit, then queues the preview
        service.start_rtc_preview(db, queue, request_id, result.draft.versao)
    return RedirectResponse(f"/panel/requests/{request_id}?done=draft", status_code=303)
