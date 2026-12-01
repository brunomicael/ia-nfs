"""Readiness checklist JSON API (gestor only; read-only, computed on every call)."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from core.security.deps import current_user, require_gestor
from database.models import User
from database.session import get_session
from modules.readiness import service
from modules.readiness.checklist import NOTICE

Gestor = Annotated[User, Depends(require_gestor)]
Db = Annotated[Session, Depends(get_session)]

router = APIRouter(dependencies=[Depends(current_user)])


@router.get("/clients/{client_id}/readiness")
def client_readiness(client_id: uuid.UUID, db: Db, user: Gestor) -> dict[str, Any]:
    client, phases = service.client_readiness(db, user, client_id)
    return {"client_id": str(client.id), "aviso": NOTICE, "fases": service.to_dict(phases)}


@router.get("/readiness")
def office_readiness(db: Db, user: Gestor) -> dict[str, Any]:
    return {
        "aviso": NOTICE,
        "clientes": [
            {"client_id": str(c.id), "razao_social": c.razao_social, "fases": service.to_dict(p)}
            for c, p in service.office_readiness(db, user)
        ],
    }
