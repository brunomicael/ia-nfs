import uuid
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import AuditLog, Tenant, User
from modules.clients import service
from modules.clients.schemas import ClientIn, ContactIn, ProfileIn

CNPJ = "11.222.333/0001-81"
CNPJ2 = "11.444.777/0001-61"


def make_user(session: Session, nome: str = "Gestor") -> User:
    tenant = Tenant(nome="Escritório", cnpj="11222333000181")
    session.add(tenant)
    session.flush()
    user = User(
        tenant_id=tenant.id,
        nome=nome,
        email=f"{uuid.uuid4()}@x.com",
        hash_senha="h",
        papel="gestor",
    )
    session.add(user)
    session.flush()
    return user


def client_data(cnpj: str = CNPJ, **kw: Any) -> ClientIn:
    base: dict[str, Any] = dict(
        cnpj=cnpj, razao_social="Pinturas Ltda", regime_tributario="simples_nacional",
        municipio_ibge="3106200", uf="mg",
    )  # fmt: skip
    return ClientIn(**{**base, **kw})


def profile_data(**kw: Any) -> ProfileIn:
    base: dict[str, Any] = dict(
        nome="Serviço de pintura", palavras_chave=["Pintura", " tinta "],
        cod_servico_nacional="07.02.01", descricao_padrao="Serviço de pintura predial",
        aliquota_iss=Decimal("2.5"),
    )  # fmt: skip
    return ProfileIn(**{**base, **kw})


# ---- clients ----


def test_create_client_defaults_and_audit(session: Session) -> None:
    user = make_user(session)
    c = service.create_client(session, user, client_data())
    assert c.cnpj == "11222333000181" and c.uf == "MG"
    assert c.opcao_ibs_cbs == "nao_informado" and c.situacao == "ativo"
    log = session.scalars(select(AuditLog).where(AuditLog.entidade == "clients")).one()
    assert log.actor == str(user.id) and log.acao == "create"
    assert "11222333000181" not in str(log.detalhes)  # CNPJ masked in the audit trail


def test_invalid_client_data_is_rejected() -> None:
    with pytest.raises(ValidationError):
        client_data(cnpj="11.222.333/0001-82")
    with pytest.raises(ValidationError):
        client_data(municipio_ibge="310620")
    with pytest.raises(ValidationError):
        client_data(uf="XX")
    with pytest.raises(ValidationError):
        client_data(regime_tributario="outro")
    with pytest.raises(ValidationError):
        client_data(razao_social="")


def test_duplicate_cnpj_conflicts(session: Session) -> None:
    user = make_user(session)
    service.create_client(session, user, client_data())
    with pytest.raises(service.ConflictError):
        service.create_client(session, user, client_data())


def test_same_cnpj_allowed_in_other_tenant(session: Session) -> None:
    a, b = make_user(session), make_user(session)
    service.create_client(session, a, client_data())
    service.create_client(session, b, client_data())


def test_deactivate_keeps_record(session: Session) -> None:
    user = make_user(session)
    c = service.create_client(session, user, client_data())
    service.deactivate_client(session, user, c.id)
    assert service.get_client(session, user, c.id).situacao == "inativo"
    assert session.scalars(select(AuditLog).where(AuditLog.acao == "deactivate")).one()


def test_update_client(session: Session) -> None:
    user = make_user(session)
    c = service.create_client(session, user, client_data())
    updated = service.update_client(session, user, c.id, client_data(razao_social="Nova Ltda"))
    assert updated.razao_social == "Nova Ltda"


def test_tenant_isolation(session: Session) -> None:
    a, b = make_user(session), make_user(session)
    c = service.create_client(session, a, client_data())
    with pytest.raises(service.NotFoundError):
        service.get_client(session, b, c.id)
    with pytest.raises(service.NotFoundError):
        service.update_client(session, b, c.id, client_data())
    with pytest.raises(service.NotFoundError):
        service.create_contact(session, b, c.id, ContactIn(telefone="31999999999"))
    with pytest.raises(service.NotFoundError):
        service.list_profiles(session, b, c.id)
    assert service.list_clients(session, b) == []


# ---- contacts ----


def test_contact_phone_normalized_and_unique(session: Session) -> None:
    user = make_user(session)
    c1 = service.create_client(session, user, client_data())
    c2 = service.create_client(session, user, client_data(CNPJ2))
    contact = service.create_contact(
        session, user, c1.id, ContactIn(telefone="(31) 99999-9999", autorizado_a_solicitar=True)
    )
    assert contact.telefone_e164 == "+5531999999999" and contact.autorizado_a_solicitar
    with pytest.raises(service.ConflictError):
        service.create_contact(session, user, c2.id, ContactIn(telefone="31999999999"))


def test_invalid_phone_rejected() -> None:
    with pytest.raises(ValidationError):
        ContactIn(telefone="abc")


def test_update_and_delete_contact(session: Session) -> None:
    user = make_user(session)
    c = service.create_client(session, user, client_data())
    contact = service.create_contact(session, user, c.id, ContactIn(telefone="31999999999"))
    service.update_contact(
        session, user, c.id, contact.id, ContactIn(telefone="31988887777", nome="Ana")
    )
    assert service.get_contact(session, user, c.id, contact.id).telefone_e164 == "+5531988887777"
    service.delete_contact(session, user, c.id, contact.id)
    assert service.list_contacts(session, user, c.id) == []
    logs = session.scalars(select(AuditLog).where(AuditLog.entidade == "client_contacts"))
    assert {"create", "update", "delete"} <= {row.acao for row in logs}


# ---- profiles ----


def test_complete_profile_created_active(session: Session) -> None:
    user = make_user(session)
    c = service.create_client(session, user, client_data())
    p = service.create_profile(session, user, c.id, profile_data())
    assert p.ativo and p.palavras_chave == ["pintura", "tinta"]
    assert p.aliquota_iss == Decimal("2.5") and isinstance(p.aliquota_iss, Decimal)


def test_profile_missing_required_field() -> None:
    with pytest.raises(ValidationError):
        profile_data(cod_servico_nacional="")
    with pytest.raises(ValidationError):
        profile_data(descricao_padrao="")
    with pytest.raises(ValidationError):
        profile_data(palavras_chave=[" ", ""])


@pytest.mark.parametrize("bad", ["5.01", "-1", "10"])
def test_profile_aliquota_out_of_range(bad: str) -> None:
    with pytest.raises(ValidationError):
        profile_data(aliquota_iss=Decimal(bad))


def test_update_and_deactivate_profile(session: Session) -> None:
    user = make_user(session)
    c = service.create_client(session, user, client_data())
    p = service.create_profile(session, user, c.id, profile_data())
    service.update_profile(session, user, c.id, p.id, profile_data(nome="Pintura externa"))
    service.deactivate_profile(session, user, c.id, p.id)
    got = service.get_profile(session, user, c.id, p.id)
    assert got.nome == "Pintura externa" and got.ativo is False
