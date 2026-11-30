import time
import uuid
from collections.abc import Iterator
from decimal import Decimal

import pytest
from redis import Redis
from rq import Queue, SimpleWorker
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from apps.worker import jobs
from core.ai.keys import api_key_ref
from core.ai.provider import FakeLLMProvider, ok_call
from core.ai.schemas import Extraction
from core.ai.stt import NullSpeechToText
from core.config import get_settings
from core.security.credentials import InMemoryCredentialStore
from database.models import (
    Client,
    ClientContact,
    InvoiceProfile,
    NfseDraft,
    ServiceRequest,
    Tenant,
    TenantSettings,
)
from modules.whatsapp.ingestion import record_inbound
from modules.whatsapp.parser import InboundMessage
from modules.whatsapp.queue import ANALYSIS_JOB, INBOUND_JOB, FakeJobQueue

PHONE = "+5531999999999"
WorkerEnv = tuple[Queue, Redis, FakeJobQueue, InMemoryCredentialStore, FakeLLMProvider]


def test_null_stt_never_transcribes() -> None:
    assert NullSpeechToText().transcribe(b"\x00\x01", "audio/ogg") is None


def seed(engine: Engine, kind: str) -> str:
    with Session(engine) as s:
        t = Tenant(nome="E", cnpj="11222333000181")
        s.add(t)
        s.flush()
        s.add(
            TenantSettings(
                tenant_id=t.id,
                llm_model_primary="haiku-x",
                llm_model_fallback="sonnet-x",
                llm_api_key_ref=api_key_ref(t.id),
            )
        )
        c = Client(
            tenant_id=t.id,
            cnpj="11444777000161",
            razao_social="Pinturas Silva",
            regime_tributario="simples_nacional",
            municipio_ibge="3106200",
            uf="MG",
        )
        s.add(c)
        s.flush()
        s.add(ClientContact(tenant_id=t.id, client_id=c.id, telefone_e164=PHONE,
                            autorizado_a_solicitar=True))  # fmt: skip
        s.add(InvoiceProfile(tenant_id=t.id, client_id=c.id, nome="Serviço de pintura",
                             palavras_chave=["pintura"], cod_servico_nacional="07.02.01",
                             descricao_padrao="Serviço de pintura predial",
                             aliquota_iss=Decimal("2.5")))  # fmt: skip
        raw = {"from": "5531999999999", "type": kind}
        text = "Preciso de uma nota de R$ 1.500,00 de pintura" if kind == "text" else None
        msg = InboundMessage(f"wamid.{uuid.uuid4()}", PHONE, kind, text, None, None, raw)
        message, _ = record_inbound(s, t.id, msg)
        s.commit()
        return str(message.id)


@pytest.fixture
def worker_env(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[WorkerEnv]:
    monkeypatch.setenv("DATABASE_URL", engine.url.render_as_string(hide_password=False))
    monkeypatch.setenv("AI_GROUP_WINDOW_SECONDS", "0")
    get_settings.cache_clear()
    analysis_queue = FakeJobQueue()
    store = InMemoryCredentialStore()
    extraction = Extraction.model_validate(
        {
            "intent": "emitir_nota_fiscal",
            "service_profile_id": None,
            "service_profile_hint": "pintura",
            "amount": "1500.00",
            "description_extra": None,
            "tomador": {"nome": None},
            "competence": None,
            "missing_fields": [],
            "confidence": 0.95,
            "summary_for_manager": "Pedido de pintura",
        }
    )
    provider = FakeLLMProvider([ok_call(extraction)])
    monkeypatch.setattr(jobs, "get_queue", lambda settings: analysis_queue)
    monkeypatch.setattr(jobs, "get_store", lambda settings: store)
    monkeypatch.setattr(jobs, "PROVIDER_FACTORY", lambda key: provider)
    redis = Redis.from_url("redis://localhost:6379/0")
    queue = Queue(f"test-ai-{time.time_ns()}", connection=redis)
    yield queue, redis, analysis_queue, store, provider
    queue.delete(delete_jobs=True)
    get_settings.cache_clear()


def test_message_to_review_through_real_rq_workers(engine: Engine, worker_env: WorkerEnv) -> None:
    queue, redis, analysis_queue, store, provider = worker_env
    message_id = seed(engine, "text")
    with Session(engine) as s:
        tenant = s.scalars(select(Tenant)).one()
    store.put(api_key_ref(tenant.id), "sk-ant-chave-de-teste")

    job1 = queue.enqueue(INBOUND_JOB, message_id)
    SimpleWorker([queue], connection=redis).work(burst=True)
    assert job1.is_finished, job1.exc_info
    request_id = job1.result
    assert analysis_queue.analyses == [(uuid.UUID(request_id), 0)]  # analysis scheduled

    job2 = queue.enqueue(ANALYSIS_JOB, request_id)
    SimpleWorker([queue], connection=redis).work(burst=True)
    assert job2.is_finished, job2.exc_info and job2.exc_info[-400:]
    assert job2.result == "awaiting_review"
    with Session(engine) as s:
        req = s.scalars(select(ServiceRequest)).one()
        assert (req.status, req.intent) == ("awaiting_review", "emitir_nota_fiscal")
        draft = s.scalars(select(NfseDraft)).one()
        assert draft.valor == Decimal("1500.00") and draft.dps_xml and not draft.validation_errors
    assert len(provider.calls) == 1
    # step 6b: a valid DPS queues the informational CBS/IBS preview of version 1
    assert analysis_queue.rtc_previews == [(uuid.UUID(request_id), 1)]


def test_audio_stays_with_the_manager_and_is_never_analyzed(
    engine: Engine, worker_env: WorkerEnv
) -> None:
    queue, redis, analysis_queue, _store, provider = worker_env
    message_id = seed(engine, "audio")
    job = queue.enqueue(INBOUND_JOB, message_id)
    SimpleWorker([queue], connection=redis).work(burst=True)
    assert job.is_finished, job.exc_info
    with Session(engine) as s:
        req = s.scalars(select(ServiceRequest)).one()
        assert req.status == "needs_human" and req.review_notes == "mídia não interpretada"
    assert analysis_queue.analyses == [] and provider.calls == []
