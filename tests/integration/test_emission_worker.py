"""Emission through real RQ workers, plus the static guard on who may transmit."""

import re
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from redis import Redis
from rq import Queue, SimpleWorker
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from apps.worker import jobs
from core.config import get_settings
from database.models import AuditLog, Document, ServiceRequest
from modules.nfse.certificates import LoadedCertificate, env_password_name
from modules.nfse.client import FakeNfseClient, NfseClient, authorized
from modules.nfse.response_handler import Unavailable
from modules.review import service as review
from modules.whatsapp.queue import EMISSION_JOB, EMISSION_RETRY_INTERVALS, FakeJobQueue
from scripts.register_certificate import register_certificate
from tests.cert_factory import make_cert, write_pfx
from tests.integration.review_world import World

ROOT = Path(__file__).resolve().parents[2]
DPS = (ROOT / "tests/fixtures/nfse/dps_valid.xml").read_text().strip()
PASSWORD = "senha-do-pfx"  # noqa: S105 - test password
CHAVE = "3" * 50


# ---- static guard: only modules/nfse/emission.py may call submit() ----


def test_only_the_emission_module_transmits() -> None:
    offenders = []
    for folder in ("apps", "core", "modules", "scripts"):
        for path in (ROOT / folder).rglob("*.py"):
            if re.search(r"\.submit\(", path.read_text()):
                offenders.append(path.relative_to(ROOT).as_posix())
    assert offenders == ["modules/nfse/emission.py"]


def test_the_emission_job_is_only_enqueued_by_the_approval_and_retry_paths() -> None:
    callers = sorted(
        p.relative_to(ROOT).as_posix()
        for folder in ("apps", "core", "modules", "scripts")
        for p in (ROOT / folder).rglob("*.py")
        if "enqueue_emission(" in p.read_text() and "def enqueue_emission" not in p.read_text()
    )
    assert all(c.startswith(("apps/", "modules/review/")) for c in callers)


def test_fake_queue_records_emissions() -> None:
    queue = FakeJobQueue()
    import uuid

    rid = uuid.uuid4()
    queue.enqueue_emission(rid)
    assert queue.emissions == [rid]
    assert EMISSION_RETRY_INTERVALS == sorted(EMISSION_RETRY_INTERVALS)


# ---- real RQ worker ----

Env = tuple[Queue, Redis, "Fixture"]


class Fixture:
    def __init__(self, engine: Engine, tmp_path: Path, mp: pytest.MonkeyPatch) -> None:
        self.engine = engine
        self.api = FakeNfseClient(submit_results=[authorized(CHAVE, "<NFSe>ok</NFSe>")])
        certs = tmp_path / "certs"
        env = {env_password_name("silva"): PASSWORD}
        for key, value in env.items():
            mp.setenv(key, value)
        with Session(engine) as s:
            w = World(s)
            cert = make_cert(w.client.cnpj)
            write_pfx(certs, "silva", cert, PASSWORD)
            register_certificate(s, client_cnpj=w.client.cnpj, ref="silva", certs_dir=certs,
                                 environ=env)  # fmt: skip
            request = w.request("awaiting_review")
            w.draft(request, dps=DPS)
            review.approve(s, w.gestor, request.id)
            s.commit()
            self.request_id = str(request.id)
        mp.setenv("DATABASE_URL", engine.url.render_as_string(hide_password=False))
        mp.setenv("CERTS_DIR", str(certs))
        mp.setenv("STORAGE_DIR", str(tmp_path / "docs"))
        mp.setenv("NFSE_BASE_URL", "https://sefin.producaorestrita.nfse.gov.br/API/SefinNacional")
        get_settings.cache_clear()

        def factory(base_url: str) -> Callable[[LoadedCertificate], NfseClient]:
            return lambda certificate: self.api

        mp.setattr(jobs, "NFSE_CLIENT_FACTORY", factory)
        self.next_queue = FakeJobQueue()  # where the DANFSe job is chained to
        mp.setattr(jobs, "get_queue", lambda settings: self.next_queue)

    def status(self) -> str:
        with Session(self.engine) as s:
            return str(s.scalars(select(ServiceRequest)).one().status)


@pytest.fixture
def rq_env(
    engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Queue, Redis, Fixture]]:
    fixture = Fixture(engine, tmp_path, monkeypatch)
    redis = Redis.from_url("redis://localhost:6379/0")
    queue = Queue(f"test-emission-{time.time_ns()}", connection=redis)
    yield queue, redis, fixture
    queue.delete(delete_jobs=True)
    get_settings.cache_clear()


def test_approved_request_is_emitted_by_a_real_worker(rq_env: tuple[Queue, Redis, Fixture]) -> None:
    queue, redis, fx = rq_env
    job = queue.enqueue(EMISSION_JOB, fx.request_id)
    SimpleWorker([queue], connection=redis).work(burst=True)
    assert job.is_finished, job.exc_info and job.exc_info[-400:]
    assert job.result == "authorized" and fx.status() == "issued"
    with Session(fx.engine) as s:
        assert {d.tipo for d in s.scalars(select(Document))} == {"dps_xml", "nfse_xml"}
    assert [str(r) for r in fx.next_queue.danfses] == [fx.request_id]


def test_a_broken_queue_after_authorization_keeps_issued_and_does_not_reemit(
    rq_env: tuple[Queue, Redis, Fixture],
) -> None:
    queue, redis, fx = rq_env
    fx.next_queue.fail = True
    job = queue.enqueue(EMISSION_JOB, fx.request_id)
    SimpleWorker([queue], connection=redis).work(burst=True)
    assert job.is_finished and job.result == "authorized" and fx.status() == "issued"
    assert len(fx.api.sent) == 1
    with Session(fx.engine) as s:
        failed = s.scalars(select(AuditLog).where(AuditLog.acao == "danfse_enqueue_failed")).all()
        assert len(failed) == 1 and failed[0].resultado == "error"


def test_an_unavailable_api_fails_the_job_so_rq_retries_it(
    rq_env: tuple[Queue, Redis, Fixture],
) -> None:
    queue, redis, fx = rq_env
    fx.api.submit_results = [Unavailable("tempo esgotado")]
    job = queue.enqueue(EMISSION_JOB, fx.request_id)
    SimpleWorker([queue], connection=redis).work(burst=True)
    assert job.is_failed and "EmissionRetryError" in (job.exc_info or "")
    assert fx.status() == "approved_emission"  # state untouched; the retry looks up first
    assert fx.next_queue.danfses == []
