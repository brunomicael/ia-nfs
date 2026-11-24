import json
import time
import uuid
from pathlib import Path

import pytest
from redis import Redis
from rq import Queue, SimpleWorker
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from apps.worker import jobs
from core.config import get_settings
from database.models import (
    AuditLog,
    Client,
    ClientContact,
    Conversation,
    Message,
    ServiceRequest,
    Tenant,
)
from modules.requests.intake import process_inbound_message
from modules.whatsapp.ingestion import record_inbound
from modules.whatsapp.parser import parse_payload
from modules.whatsapp.queue import INBOUND_JOB, FakeJobQueue

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "whatsapp"
CLIENT_PHONE = "+5531999999999"
CNPJ_A, CNPJ_B = "11222333000181", "11444777000161"


def make_client(session: Session, tenant: Tenant, cnpj: str = CNPJ_A, **kw: object) -> Client:
    client = Client(
        tenant_id=tenant.id,
        cnpj=cnpj,
        razao_social="Pinturas Ltda",
        regime_tributario="simples_nacional",
        municipio_ibge="3106200",
        uf="MG",
        **kw,
    )
    session.add(client)
    session.flush()
    return client


def add_contact(
    session: Session, client: Client, phone: str = CLIENT_PHONE, auth: bool = True
) -> None:
    session.add(ClientContact(tenant_id=client.tenant_id, client_id=client.id,
                              telefone_e164=phone, autorizado_a_solicitar=auth))  # fmt: skip
    session.flush()


def ingest(session: Session, tenant: Tenant, name: str) -> list[Message]:
    data = json.loads((FIXTURES / f"{name}.json").read_text())
    out = []
    for msg in parse_payload(data).messages:
        message, _ = record_inbound(session, tenant.id, msg)
        out.append(message)
    session.flush()
    return out


@pytest.fixture
def tenant(session: Session) -> Tenant:
    t = Tenant(nome="Escritório", cnpj=CNPJ_A)
    session.add(t)
    session.flush()
    return t


def run(session: Session, tenant: Tenant, name: str) -> ServiceRequest:
    (message,) = ingest(session, tenant, name)
    request = process_inbound_message(session, message.id)
    assert request is not None
    return request


def test_authorized_client_gets_a_received_request(session: Session, tenant: Tenant) -> None:
    client = make_client(session, tenant)
    add_contact(session, client)
    req = run(session, tenant, "text_message")
    assert (req.status, req.client_id, req.intent) == ("received", client.id, None)
    conv = session.scalars(select(Conversation)).one()
    assert conv.client_id == client.id
    assert len(req.message_ids) == 1


def test_number_without_ninth_digit_identifies_the_client(session: Session, tenant: Tenant) -> None:
    client = make_client(session, tenant)
    add_contact(session, client)  # registered WITH the 9
    req = run(session, tenant, "text_no_ninth_digit")  # Meta sent it WITHOUT
    assert req.client_id == client.id and req.status == "received"


def test_unknown_sender(session: Session, tenant: Tenant) -> None:
    make_client(session, tenant)
    req = run(session, tenant, "unknown_sender")
    assert (req.status, req.intent, req.client_id) == ("needs_human", "unknown_sender", None)
    assert session.scalars(select(Conversation)).one().client_id is None


def test_unauthorized_contact(session: Session, tenant: Tenant) -> None:
    client = make_client(session, tenant)
    add_contact(session, client, auth=False)
    req = run(session, tenant, "text_message")
    assert req.status == "needs_human" and req.client_id == client.id
    assert req.review_notes and "não autorizado" in req.review_notes


def test_inactive_client(session: Session, tenant: Tenant) -> None:
    client = make_client(session, tenant, situacao="inativo")
    add_contact(session, client)
    req = run(session, tenant, "text_message")
    assert req.status == "needs_human" and req.review_notes == "Cliente inativo"


@pytest.mark.parametrize("name", ["image_message", "document_message", "audio_message"])
def test_media_is_stored_and_sent_to_a_human(session: Session, tenant: Tenant, name: str) -> None:
    client = make_client(session, tenant)
    add_contact(session, client)
    req = run(session, tenant, name)
    assert req.status == "needs_human" and req.review_notes == "mídia não interpretada"
    kind = name.removesuffix("_message")
    assert session.scalars(select(Message).where(Message.tipo == kind)).one().payload_bruto


def test_exact_number_wins_over_its_ninth_digit_variant(session: Session, tenant: Tenant) -> None:
    a, b = make_client(session, tenant), make_client(session, tenant, CNPJ_B)
    add_contact(session, a, "+5531999999999")
    add_contact(session, b, "+553199999999")  # the same line, registered without the 9
    assert run(session, tenant, "text_no_ninth_digit").client_id == b.id
    assert run(session, tenant, "text_message").client_id == a.id  # same conversation, own sender


def test_job_is_idempotent(session: Session, tenant: Tenant) -> None:
    client = make_client(session, tenant)
    add_contact(session, client)
    (message,) = ingest(session, tenant, "text_message")
    first = process_inbound_message(session, message.id)
    second = process_inbound_message(session, message.id)
    assert first is not None and second is not None and first.id == second.id
    assert session.scalar(select(func.count()).select_from(ServiceRequest)) == 1


def test_missing_message_is_a_noop(session: Session, tenant: Tenant) -> None:
    assert process_inbound_message(session, uuid.uuid4()) is None


def test_audit_trail_without_full_phone(session: Session, tenant: Tenant) -> None:
    client = make_client(session, tenant)
    add_contact(session, client)
    req = run(session, tenant, "text_message")
    logs = list(session.scalars(select(AuditLog).where(AuditLog.actor == "system")))
    assert {entry.acao for entry in logs} >= {"message_received", "request_created"}
    assert any(entry.entidade_id == str(req.id) for entry in logs)
    for entry in logs:
        assert "5531999999999" not in json.dumps(entry.detalhes)
        assert entry.detalhes and entry.detalhes["telefone"] == "***9999"


def test_real_rq_worker_processes_the_job(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    url = engine.url.render_as_string(hide_password=False)
    with Session(engine) as s:
        t = Tenant(nome="Escritório", cnpj=CNPJ_A)
        s.add(t)
        s.flush()
        client = make_client(s, t)
        add_contact(s, client)
        (message,) = ingest(s, t, "text_message")
        s.commit()
        message_id = str(message.id)

    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()
    analysis_queue = FakeJobQueue()
    monkeypatch.setattr(jobs, "get_queue", lambda settings: analysis_queue)
    redis = Redis.from_url("redis://localhost:6379/0")
    queue_name = f"test-inbound-{time.time_ns()}"  # isolated from the running worker container
    queue = Queue(queue_name, connection=redis)
    job = queue.enqueue(INBOUND_JOB, message_id)
    SimpleWorker([queue], connection=redis).work(burst=True)
    assert job.is_finished, job.exc_info
    with Session(engine) as s:
        req = s.scalars(select(ServiceRequest)).one()
        assert req.status == "received" and job.result == str(req.id)
        assert analysis_queue.analyses == [(req.id, 20)]  # analysis scheduled after the window
    queue.delete(delete_jobs=True)
    get_settings.cache_clear()
