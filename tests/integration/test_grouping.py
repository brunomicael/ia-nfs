import uuid
from datetime import timedelta

import pytest
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from apps.worker import jobs
from core.config import get_settings
from database.models import (
    AuditLog,
    Client,
    ClientContact,
    Message,
    ServiceRequest,
    Tenant,
)
from modules.requests.intake import process_inbound_message
from modules.whatsapp.ingestion import record_inbound
from modules.whatsapp.parser import InboundMessage
from modules.whatsapp.queue import FakeJobQueue

PHONE = "+5531999999999"


def inbound(session: Session, tenant: Tenant, text: str, wa_id: str, phone: str = PHONE) -> Message:
    msg = InboundMessage(wa_id, phone, "text", text, None, None, {"from": phone.removeprefix("+")})
    message, _ = record_inbound(session, tenant.id, msg)
    session.flush()
    return message


@pytest.fixture
def tenant(session: Session) -> Tenant:
    t = Tenant(nome="E", cnpj="11222333000181")
    session.add(t)
    session.flush()
    return t


def add_client(session: Session, tenant: Tenant, cnpj: str, phone: str) -> Client:
    client = Client(
        tenant_id=tenant.id,
        cnpj=cnpj,
        razao_social=f"Cliente {cnpj}",
        regime_tributario="simples_nacional",
        municipio_ibge="3106200",
        uf="MG",
    )
    session.add(client)
    session.flush()
    session.add(ClientContact(tenant_id=tenant.id, client_id=client.id, telefone_e164=phone,
                              autorizado_a_solicitar=True))  # fmt: skip
    session.flush()
    return client


def test_three_quick_messages_become_one_request(session: Session, tenant: Tenant) -> None:
    client = add_client(session, tenant, "11444777000161", PHONE)
    first = process_inbound_message(session, inbound(session, tenant, "Olá", "w1").id)
    second = process_inbound_message(session, inbound(session, tenant, "Preciso de nota", "w2").id)
    third = process_inbound_message(session, inbound(session, tenant, "R$ 300,00", "w3").id)
    assert first is not None and second is not None and third is not None
    assert first.id == second.id == third.id
    requests = list(session.scalars(select(ServiceRequest)))
    assert len(requests) == 1 and len(requests[0].message_ids) == 3
    assert requests[0].client_id == client.id and requests[0].status == "received"
    extended = session.scalars(select(AuditLog).where(AuditLog.acao == "request_extended")).all()
    assert len(extended) == 2


def test_message_after_analysis_started_opens_a_new_request(
    session: Session, tenant: Tenant
) -> None:
    add_client(session, tenant, "11444777000161", PHONE)
    first = process_inbound_message(session, inbound(session, tenant, "Olá", "w1").id)
    assert first is not None
    first.status = "processing"
    session.flush()
    second = process_inbound_message(session, inbound(session, tenant, "Outra", "w2").id)
    assert second is not None and second.id != first.id
    assert len(list(session.scalars(select(ServiceRequest)))) == 2


def test_message_after_the_window_opens_a_new_request(session: Session, tenant: Tenant) -> None:
    add_client(session, tenant, "11444777000161", PHONE)
    first_msg = inbound(session, tenant, "Olá", "w1")
    first = process_inbound_message(session, first_msg.id, group_window_seconds=20)
    assert first is not None
    session.execute(  # the first message is now 5 minutes older than the next one
        update(Message).where(Message.id == first_msg.id).values(
            created_at=first_msg.created_at - timedelta(minutes=5))
    )  # fmt: skip
    session.expire_all()
    second = process_inbound_message(session, inbound(session, tenant, "Depois", "w2").id)
    assert second is not None and second.id != first.id


def test_different_clients_are_never_grouped(session: Session, tenant: Tenant) -> None:
    add_client(session, tenant, "11444777000161", PHONE)
    add_client(session, tenant, "11222333000181", "+5511977776666")
    a = process_inbound_message(session, inbound(session, tenant, "Oi", "w1").id)
    b = process_inbound_message(session, inbound(session, tenant, "Oi", "w2", "+5511977776666").id)
    assert a is not None and b is not None and a.id != b.id


def test_job_schedules_analysis_after_the_window_only_for_authorized_clients(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with Session(engine) as s:
        t = Tenant(nome="E", cnpj="11222333000181")
        s.add(t)
        s.flush()
        add_client(s, t, "11444777000161", PHONE)
        m1 = inbound(s, t, "Preciso de nota", "w1")
        m2 = inbound(s, t, "R$ 100,00", "w2")
        unknown = inbound(s, t, "Quem é?", "w3", "+5511966665555")
        s.commit()
        ids = [str(m1.id), str(m2.id), str(unknown.id)]

    monkeypatch.setenv("DATABASE_URL", engine.url.render_as_string(hide_password=False))
    monkeypatch.setenv("AI_GROUP_WINDOW_SECONDS", "15")
    get_settings.cache_clear()
    queue = FakeJobQueue()
    monkeypatch.setattr(jobs, "get_queue", lambda settings: queue)

    request_id = jobs.process_inbound_message(ids[0])
    assert request_id and queue.analyses == [(uuid.UUID(request_id), 15)]
    assert jobs.process_inbound_message(ids[1]) == request_id  # joined the same request
    assert queue.analyses == [(uuid.UUID(request_id), 15)] * 2  # window restarts with each message
    unknown_request = jobs.process_inbound_message(ids[2])
    assert unknown_request and len(queue.analyses) == 2  # needs_human: no analysis scheduled
    get_settings.cache_clear()
