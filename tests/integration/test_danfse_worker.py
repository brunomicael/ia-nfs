"""DANFSe generation through a real RQ worker, plus the queue wiring."""

import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from redis import Redis
from rq import Queue, SimpleWorker
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from apps.worker import jobs
from core.config import Settings, get_settings
from database.models import Document, ServiceRequest
from modules.danfse.client import DanfseClient, DanfseUnavailableError, FakeDanfseClient
from modules.documents.storage import FileDocumentStorage, save_document
from modules.whatsapp.queue import (
    DANFSE_JOB,
    DANFSE_RETRY_INTERVALS,
    EnqueueError,
    FakeJobQueue,
    RqJobQueue,
)
from tests.integration.review_world import World

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
NFSE_XML = (FIXTURES / "nfse" / "nfse_autorizada.xml").read_bytes()
PDF = (FIXTURES / "danfse" / "minimal.pdf").read_bytes()
REDIS_URL = "redis://localhost:6379/0"


def test_fake_queue_records_danfse_jobs() -> None:
    queue, rid = FakeJobQueue(), uuid.uuid4()
    queue.enqueue_danfse(rid)
    assert queue.danfses == [rid]
    with pytest.raises(EnqueueError):
        FakeJobQueue(fail=True).enqueue_danfse(rid)


def test_rq_queue_enqueues_the_danfse_job_with_retry() -> None:
    queue = RqJobQueue(REDIS_URL)
    rid = uuid.uuid4()
    queue.enqueue_danfse(rid)
    rq_queue = Queue("default", connection=Redis.from_url(REDIS_URL))
    [job] = [j for j in rq_queue.get_jobs() if j.args == (str(rid),)]
    try:
        assert job.func_name == DANFSE_JOB
        assert job.retries_left == len(DANFSE_RETRY_INTERVALS)
    finally:
        job.delete()


def test_http_client_is_built_only_when_configured() -> None:
    base = Settings(_env_file=None, database_url="postgresql+psycopg://u:p@h/d")
    assert jobs._http_danfse_client(base) is None
    configured = base.model_copy(update={"danfse_url": "http://danfse:8080"})
    assert jobs._http_danfse_client(configured) is not None


class Fixture:
    def __init__(self, engine: Engine, tmp_path: Path, mp: pytest.MonkeyPatch) -> None:
        self.engine = engine
        self.api: DanfseClient | None = FakeDanfseClient(result=PDF)
        storage = FileDocumentStorage(tmp_path / "docs")
        with Session(engine) as s:
            w = World(s)
            request = w.request("issued")
            save_document(s, storage, request, "nfse_xml", NFSE_XML, chave_acesso="3" * 50)
            s.commit()
            self.request_id = str(request.id)
        mp.setenv("DATABASE_URL", engine.url.render_as_string(hide_password=False))
        mp.setenv("STORAGE_DIR", str(tmp_path / "docs"))
        get_settings.cache_clear()
        mp.setattr(jobs, "DANFSE_CLIENT_FACTORY", lambda settings: self.api)

    def status(self) -> str:
        with Session(self.engine) as s:
            return str(s.scalars(select(ServiceRequest)).one().status)

    def pdfs(self) -> int:
        with Session(self.engine) as s:
            return len(s.scalars(select(Document).where(Document.tipo == "danfse_pdf")).all())


@pytest.fixture
def rq_env(
    engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Queue, Redis, Fixture]]:
    fixture = Fixture(engine, tmp_path, monkeypatch)
    redis = Redis.from_url(REDIS_URL)
    queue = Queue(f"test-danfse-{time.time_ns()}", connection=redis)
    yield queue, redis, fixture
    queue.delete(delete_jobs=True)
    get_settings.cache_clear()


def test_issued_request_gets_its_danfse_from_a_real_worker(
    rq_env: tuple[Queue, Redis, Fixture],
) -> None:
    queue, redis, fx = rq_env
    job = queue.enqueue(DANFSE_JOB, fx.request_id)
    SimpleWorker([queue], connection=redis).work(burst=True)
    assert job.is_finished, job.exc_info and job.exc_info[-400:]
    assert job.result == "generated" and fx.status() == "ready_to_send" and fx.pdfs() == 1


def test_unavailable_generator_fails_the_job_so_rq_retries_it(
    rq_env: tuple[Queue, Redis, Fixture],
) -> None:
    queue, redis, fx = rq_env
    fx.api = FakeDanfseClient(result=DanfseUnavailableError("fora do ar"))
    job = queue.enqueue(DANFSE_JOB, fx.request_id)
    SimpleWorker([queue], connection=redis).work(burst=True)
    assert job.is_failed and "DanfseRetryError" in (job.exc_info or "")
    assert fx.status() == "issued" and fx.pdfs() == 0


def test_not_configured_finishes_without_retry(rq_env: tuple[Queue, Redis, Fixture]) -> None:
    queue, redis, fx = rq_env
    fx.api = None
    job = queue.enqueue(DANFSE_JOB, fx.request_id)
    SimpleWorker([queue], connection=redis).work(burst=True)
    assert job.is_finished and job.result == "not_configured" and fx.status() == "issued"
