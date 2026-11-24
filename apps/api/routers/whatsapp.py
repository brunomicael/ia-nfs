"""WhatsApp Cloud API webhook: verify, authenticate, store, enqueue. No replies, ever."""

import hmac
import json
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from sqlalchemy.orm import Session

from core.config import Settings, get_settings
from core.tenancy import MultipleOfficesError, OfficeNotConfiguredError, get_office
from database.session import get_session
from modules.whatsapp.dedup import DedupCache, RedisDedupCache
from modules.whatsapp.ingestion import apply_status, has_request, mask_phone, record_inbound
from modules.whatsapp.parser import parse_payload
from modules.whatsapp.queue import EnqueueError, JobQueue, RqJobQueue
from modules.whatsapp.signature import is_valid_signature

router = APIRouter(prefix="/webhooks/whatsapp")
logger = logging.getLogger(__name__)

Db = Annotated[Session, Depends(get_session)]
Config = Annotated[Settings, Depends(get_settings)]


def get_job_queue(settings: Config) -> JobQueue:
    return RqJobQueue(settings.redis_url.get_secret_value())


def get_dedup(settings: Config) -> DedupCache:
    return RedisDedupCache(settings.redis_url.get_secret_value())


@router.get("")
def verify(
    settings: Config,
    mode: Annotated[str | None, Query(alias="hub.mode")] = None,
    token: Annotated[str | None, Query(alias="hub.verify_token")] = None,
    challenge: Annotated[str | None, Query(alias="hub.challenge")] = None,
) -> Response:
    expected = settings.whatsapp_verify_token.get_secret_value()
    if (
        mode == "subscribe"
        and expected
        and token is not None
        and challenge is not None
        and hmac.compare_digest(expected, token)
    ):
        return PlainTextResponse(challenge)
    raise HTTPException(status_code=403, detail="Verificação recusada")


@router.post("")
async def receive(
    request: Request,
    settings: Config,
    db: Db,
    queue: Annotated[JobQueue, Depends(get_job_queue)],
    dedup: Annotated[DedupCache, Depends(get_dedup)],
) -> Response:
    body = await request.body()
    secret = settings.whatsapp_app_secret.get_secret_value()
    if not is_valid_signature(secret, body, request.headers.get("x-hub-signature-256")):
        raise HTTPException(status_code=401, detail="Assinatura inválida")

    try:
        data = json.loads(body)
    except ValueError:
        logger.warning("whatsapp webhook: invalid JSON body ignored")
        return JSONResponse({"status": "ignored"})
    parsed = parse_payload(data)

    try:
        tenant_id = get_office(db).id
    except (OfficeNotConfiguredError, MultipleOfficesError) as exc:
        logger.error("whatsapp webhook: %s", exc)
        raise HTTPException(status_code=503, detail="Escritório não configurado") from exc

    for msg in parsed.messages:
        if dedup.seen(msg.wa_message_id):
            continue
        message, created = record_inbound(db, tenant_id, msg)
        db.commit()  # durable before enqueueing, so the worker always finds the message
        if created or not has_request(db, message.id):
            try:
                queue.enqueue_inbound(message.id)
            except EnqueueError as exc:
                logger.error("whatsapp webhook: enqueue failed for %s", mask_phone(msg.from_phone))
                raise HTTPException(status_code=503, detail="Fila indisponível") from exc
        dedup.mark(msg.wa_message_id)

    for event in parsed.statuses:
        apply_status(db, event)
    db.commit()
    return JSONResponse({"status": "ok"})
