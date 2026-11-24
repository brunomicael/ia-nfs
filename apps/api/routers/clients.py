"""JSON API for clients, contacts and invoice profiles (gestor only; CSRF header on writes)."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from core.security.deps import current_user, require_gestor, verify_csrf
from database.models import User
from database.session import get_session
from modules.clients import service
from modules.clients.schemas import (
    ClientIn,
    ClientOut,
    ContactIn,
    ContactOut,
    ProfileIn,
    ProfileOut,
)

Gestor = Annotated[User, Depends(require_gestor)]
Db = Annotated[Session, Depends(get_session)]

# Authentication first (401), then CSRF on writes (403).
router = APIRouter(dependencies=[Depends(current_user), Depends(verify_csrf)])


@router.get("/clients", response_model=list[ClientOut])
def list_clients(db: Db, user: Gestor) -> Any:
    return service.list_clients(db, user)


@router.post("/clients", response_model=ClientOut, status_code=201)
def create_client(data: ClientIn, db: Db, user: Gestor) -> Any:
    return service.create_client(db, user, data)


@router.get("/clients/{client_id}", response_model=ClientOut)
def get_client(client_id: uuid.UUID, db: Db, user: Gestor) -> Any:
    return service.get_client(db, user, client_id)


@router.put("/clients/{client_id}", response_model=ClientOut)
def update_client(client_id: uuid.UUID, data: ClientIn, db: Db, user: Gestor) -> Any:
    return service.update_client(db, user, client_id, data)


@router.delete("/clients/{client_id}", response_model=ClientOut)
def deactivate_client(client_id: uuid.UUID, db: Db, user: Gestor) -> Any:
    return service.deactivate_client(db, user, client_id)


@router.get("/clients/{client_id}/contacts", response_model=list[ContactOut])
def list_contacts(client_id: uuid.UUID, db: Db, user: Gestor) -> Any:
    return service.list_contacts(db, user, client_id)


@router.post("/clients/{client_id}/contacts", response_model=ContactOut, status_code=201)
def create_contact(client_id: uuid.UUID, data: ContactIn, db: Db, user: Gestor) -> Any:
    return service.create_contact(db, user, client_id, data)


@router.put("/clients/{client_id}/contacts/{contact_id}", response_model=ContactOut)
def update_contact(
    client_id: uuid.UUID, contact_id: uuid.UUID, data: ContactIn, db: Db, user: Gestor
) -> Any:
    return service.update_contact(db, user, client_id, contact_id, data)


@router.delete("/clients/{client_id}/contacts/{contact_id}", status_code=204)
def delete_contact(client_id: uuid.UUID, contact_id: uuid.UUID, db: Db, user: Gestor) -> Response:
    service.delete_contact(db, user, client_id, contact_id)
    return Response(status_code=204)


@router.get("/clients/{client_id}/invoice-profiles", response_model=list[ProfileOut])
def list_profiles(client_id: uuid.UUID, db: Db, user: Gestor) -> Any:
    return service.list_profiles(db, user, client_id)


@router.post("/clients/{client_id}/invoice-profiles", response_model=ProfileOut, status_code=201)
def create_profile(client_id: uuid.UUID, data: ProfileIn, db: Db, user: Gestor) -> Any:
    return service.create_profile(db, user, client_id, data)


@router.put("/clients/{client_id}/invoice-profiles/{profile_id}", response_model=ProfileOut)
def update_profile(
    client_id: uuid.UUID, profile_id: uuid.UUID, data: ProfileIn, db: Db, user: Gestor
) -> Any:
    return service.update_profile(db, user, client_id, profile_id, data)


@router.delete("/clients/{client_id}/invoice-profiles/{profile_id}", response_model=ProfileOut)
def deactivate_profile(client_id: uuid.UUID, profile_id: uuid.UUID, db: Db, user: Gestor) -> Any:
    return service.deactivate_profile(db, user, client_id, profile_id)
