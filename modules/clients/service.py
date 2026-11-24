"""Client registry rules: tenant isolation, uniqueness and auditing.

Routers (JSON API and panel) call these functions and never touch the models directly.
"""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.audit import record
from database.models import Client, ClientContact, InvoiceProfile, User
from modules.clients.schemas import ClientIn, ContactIn, ProfileIn
from modules.clients.validation import mask_cnpj


class NotFoundError(Exception):
    pass


class ConflictError(Exception):
    pass


def _audit(
    session: Session, user: User, acao: str, entidade: str, entity_id: uuid.UUID,
    detalhes: dict[str, Any] | None = None,
) -> None:  # fmt: skip
    record(session, tenant_id=user.tenant_id, actor=str(user.id), acao=acao,
           entidade=entidade, entidade_id=entity_id, detalhes=detalhes)  # fmt: skip


def _flush(session: Session, message: str) -> None:
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise ConflictError(message) from exc


# ---- clients -----------------------------------------------------------------------------


def list_clients(session: Session, user: User) -> list[Client]:
    stmt = select(Client).where(Client.tenant_id == user.tenant_id).order_by(Client.razao_social)
    return list(session.scalars(stmt))


def get_client(session: Session, user: User, client_id: uuid.UUID) -> Client:
    client = session.scalar(
        select(Client).where(Client.id == client_id, Client.tenant_id == user.tenant_id)
    )
    if client is None:
        raise NotFoundError("Cliente não encontrado")
    return client


def create_client(session: Session, user: User, data: ClientIn) -> Client:
    client = Client(tenant_id=user.tenant_id, **data.model_dump())
    session.add(client)
    _flush(session, "Já existe um cliente com este CNPJ")
    _audit(session, user, "create", "clients", client.id, {"cnpj": mask_cnpj(client.cnpj)})
    return client


def update_client(session: Session, user: User, client_id: uuid.UUID, data: ClientIn) -> Client:
    client = get_client(session, user, client_id)
    for field, value in data.model_dump().items():
        setattr(client, field, value)
    _flush(session, "Já existe um cliente com este CNPJ")
    _audit(session, user, "update", "clients", client.id, {"cnpj": mask_cnpj(client.cnpj)})
    return client


def deactivate_client(session: Session, user: User, client_id: uuid.UUID) -> Client:
    client = get_client(session, user, client_id)
    client.situacao = "inativo"
    session.flush()
    _audit(session, user, "deactivate", "clients", client.id)
    return client


# ---- contacts ----------------------------------------------------------------------------

PHONE_TAKEN = "Este telefone já está cadastrado em outro contato"


def list_contacts(session: Session, user: User, client_id: uuid.UUID) -> list[ClientContact]:
    get_client(session, user, client_id)
    stmt = (
        select(ClientContact)
        .where(ClientContact.client_id == client_id, ClientContact.tenant_id == user.tenant_id)
        .order_by(ClientContact.created_at)
    )
    return list(session.scalars(stmt))


def get_contact(
    session: Session, user: User, client_id: uuid.UUID, contact_id: uuid.UUID
) -> ClientContact:
    contact = session.scalar(
        select(ClientContact).where(
            ClientContact.id == contact_id,
            ClientContact.client_id == client_id,
            ClientContact.tenant_id == user.tenant_id,
        )
    )
    if contact is None:
        raise NotFoundError("Contato não encontrado")
    return contact


def create_contact(
    session: Session, user: User, client_id: uuid.UUID, data: ContactIn
) -> ClientContact:
    get_client(session, user, client_id)
    contact = ClientContact(
        tenant_id=user.tenant_id, client_id=client_id, telefone_e164=data.telefone,
        nome=data.nome, autorizado_a_solicitar=data.autorizado_a_solicitar,
    )  # fmt: skip
    session.add(contact)
    _flush(session, PHONE_TAKEN)
    _audit(session, user, "create", "client_contacts", contact.id,
           {"client_id": str(client_id), "autorizado": contact.autorizado_a_solicitar})  # fmt: skip
    return contact


def update_contact(
    session: Session, user: User, client_id: uuid.UUID, contact_id: uuid.UUID, data: ContactIn
) -> ClientContact:
    contact = get_contact(session, user, client_id, contact_id)
    contact.telefone_e164 = data.telefone
    contact.nome = data.nome
    contact.autorizado_a_solicitar = data.autorizado_a_solicitar
    _flush(session, PHONE_TAKEN)
    _audit(session, user, "update", "client_contacts", contact.id,
           {"client_id": str(client_id), "autorizado": contact.autorizado_a_solicitar})  # fmt: skip
    return contact


def delete_contact(
    session: Session, user: User, client_id: uuid.UUID, contact_id: uuid.UUID
) -> None:
    contact = get_contact(session, user, client_id, contact_id)
    session.delete(contact)
    session.flush()
    _audit(session, user, "delete", "client_contacts", contact_id, {"client_id": str(client_id)})


# ---- invoice profiles --------------------------------------------------------------------


def list_profiles(session: Session, user: User, client_id: uuid.UUID) -> list[InvoiceProfile]:
    get_client(session, user, client_id)
    stmt = (
        select(InvoiceProfile)
        .where(InvoiceProfile.client_id == client_id, InvoiceProfile.tenant_id == user.tenant_id)
        .order_by(InvoiceProfile.nome)
    )
    return list(session.scalars(stmt))


def get_profile(
    session: Session, user: User, client_id: uuid.UUID, profile_id: uuid.UUID
) -> InvoiceProfile:
    profile = session.scalar(
        select(InvoiceProfile).where(
            InvoiceProfile.id == profile_id,
            InvoiceProfile.client_id == client_id,
            InvoiceProfile.tenant_id == user.tenant_id,
        )
    )
    if profile is None:
        raise NotFoundError("Perfil não encontrado")
    return profile


def create_profile(
    session: Session, user: User, client_id: uuid.UUID, data: ProfileIn
) -> InvoiceProfile:
    get_client(session, user, client_id)
    profile = InvoiceProfile(tenant_id=user.tenant_id, client_id=client_id, **data.model_dump())
    session.add(profile)
    session.flush()
    _audit(session, user, "create", "invoice_profiles", profile.id, {"client_id": str(client_id)})
    return profile


def update_profile(
    session: Session, user: User, client_id: uuid.UUID, profile_id: uuid.UUID, data: ProfileIn
) -> InvoiceProfile:
    profile = get_profile(session, user, client_id, profile_id)
    for field, value in data.model_dump().items():
        setattr(profile, field, value)
    session.flush()
    _audit(session, user, "update", "invoice_profiles", profile.id, {"client_id": str(client_id)})
    return profile


def deactivate_profile(
    session: Session, user: User, client_id: uuid.UUID, profile_id: uuid.UUID
) -> InvoiceProfile:
    profile = get_profile(session, user, client_id, profile_id)
    profile.ativo = False
    session.flush()
    _audit(session, user, "deactivate", "invoice_profiles", profile.id,
           {"client_id": str(client_id)})  # fmt: skip
    return profile
