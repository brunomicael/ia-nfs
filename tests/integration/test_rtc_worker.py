"""CBS/IBS preview job through a real RQ worker, plus the queue wiring."""

import time
import uuid
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from redis import Redis
from rq import Queue, SimpleWorker
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from apps.worker import jobs
from core.config import Settings, get_settings
from database.models import SnAliquotaEfetiva, TaxCalculation
from modules.rtc.calculator import FakeRtcCalculator, RtcCalculator
from modules.whatsapp.queue import RTC_PREVIEW_JOB, EnqueueError, FakeJobQueue, RqJobQueue
from tests.integration.review_world import World

DPS = (Path(__file__).resolve().parents[1] / "fixtures/nfse/dps_valid.xml").read_text().strip()
REDIS_URL = "redis://localhost:6379/0"


def test_fake_queue_records_previews() -> None:
    queue, rid = FakeJobQueue(), uuid.uuid4()
    queue.enqueue_rtc_preview(rid, 2)
    assert queue.rtc_previews == [(rid, 2)]
    with pytest.raises(EnqueueError):
        FakeJobQueue(fail=True).enqueue_rtc_preview(rid, 1)


def test_rq_queue_enqueues_the_preview_job_without_rq_retry() -> None:
    rid = uuid.uuid4()
    RqJobQueue(REDIS_URL).enqueue_rtc_preview(rid, 3)
    [job] = [j for j in Queue("default", connection=Redis.from_url(REDIS_URL)).get_jobs()
             if j.args == (str(rid), 3)]  # fmt: skip
    try:
        assert job.func_name == RTC_PREVIEW_JOB and job.retries_left is None
    finally:
        job.delete()


def test_http_calculator_only_when_configured() -> None:
    base = Settings(_env_file=None, database_url="postgresql+psycopg://u:p@h/d")
    assert jobs._http_rtc_calculator(base) is None
    configured = base.model_copy(update={"rtc_simples_url": "http://rtc-simples:8082"})
    assert jobs._http_rtc_calculator(configured) is not None


@pytest.fixture
def rq_env(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Queue, Redis, str, FakeRtcCalculator]]:
    with Session(engine) as s:
        w = World(s)
        w.profile.c_ativ_sn, w.profile.c_class_trib = "07", "000001"
        s.add(SnAliquotaEfetiva(tenant_id=w.tenant.id, client_id=w.client.id,
                                competencia=date(2026, 11, 1),
                                anexos={"III": {"pCBSSN": "2", "pIBSSN": "0.1"}}))  # fmt: skip
        request = w.request("awaiting_review")
        w.draft(request, dps=DPS)
        s.commit()
        request_id = str(request.id)
    monkeypatch.setenv("DATABASE_URL", engine.url.render_as_string(hide_password=False))
    get_settings.cache_clear()
    calc = FakeRtcCalculator()

    def factory(settings: Settings) -> RtcCalculator:
        return calc

    monkeypatch.setattr(jobs, "RTC_CALCULATOR_FACTORY", factory)
    redis = Redis.from_url(REDIS_URL)
    queue = Queue(f"test-rtc-{time.time_ns()}", connection=redis)
    yield queue, redis, request_id, calc
    queue.delete(delete_jobs=True)
    get_settings.cache_clear()


def test_preview_job_runs_in_a_real_worker(
    rq_env: tuple[Queue, Redis, str, FakeRtcCalculator], engine: Engine
) -> None:
    queue, redis, request_id, calc = rq_env
    job = queue.enqueue(RTC_PREVIEW_JOB, request_id, 1)
    SimpleWorker([queue], connection=redis).work(burst=True)
    assert job.is_finished and job.return_value() == "ok"
    assert len(calc.received) == 1
    with Session(engine) as s:
        [row] = s.scalars(select(TaxCalculation)).all()
        assert row.status == "ok" and row.draft_versao == 1
