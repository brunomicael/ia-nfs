"""Job queue boundary: RQ in production, a fake in tests."""

import uuid
from datetime import timedelta
from functools import lru_cache
from typing import Protocol

from redis import Redis
from rq import Queue, Retry

INBOUND_JOB = "apps.worker.jobs.process_inbound_message"
ANALYSIS_JOB = "apps.worker.jobs.analyze_request"
EMISSION_JOB = "apps.worker.jobs.emit_nfse"
EMISSION_RETRY_INTERVALS = [30, 120, 300]  # seconds; transient failures only
QUEUE_NAME = "default"


class EnqueueError(Exception):
    pass


class JobQueue(Protocol):
    def enqueue_inbound(self, message_id: uuid.UUID) -> None: ...

    def enqueue_analysis(self, request_id: uuid.UUID, delay_seconds: int) -> None: ...

    def enqueue_emission(self, request_id: uuid.UUID) -> None: ...


@lru_cache
def _redis(url: str) -> Redis:
    return Redis.from_url(url)


class RqJobQueue:
    def __init__(self, redis_url: str) -> None:
        self._queue = Queue(QUEUE_NAME, connection=_redis(redis_url))

    def enqueue_inbound(self, message_id: uuid.UUID) -> None:
        try:
            self._queue.enqueue(INBOUND_JOB, str(message_id), job_timeout=120)
        except Exception as exc:
            raise EnqueueError("could not enqueue inbound job") from exc

    def enqueue_analysis(self, request_id: uuid.UUID, delay_seconds: int) -> None:
        try:
            if delay_seconds > 0:
                self._queue.enqueue_in(
                    timedelta(seconds=delay_seconds), ANALYSIS_JOB, str(request_id), job_timeout=300
                )
            else:
                self._queue.enqueue(ANALYSIS_JOB, str(request_id), job_timeout=300)
        except Exception as exc:
            raise EnqueueError("could not enqueue analysis job") from exc

    def enqueue_emission(self, request_id: uuid.UUID) -> None:
        try:
            self._queue.enqueue(
                EMISSION_JOB,
                str(request_id),
                job_timeout=300,
                retry=Retry(max=len(EMISSION_RETRY_INTERVALS), interval=EMISSION_RETRY_INTERVALS),
            )
        except Exception as exc:
            raise EnqueueError("could not enqueue emission job") from exc


class FakeJobQueue:
    """Records enqueued message ids; set ``fail`` to simulate a broken queue."""

    def __init__(self, fail: bool = False) -> None:
        self.enqueued: list[uuid.UUID] = []
        self.analyses: list[tuple[uuid.UUID, int]] = []
        self.emissions: list[uuid.UUID] = []
        self.fail = fail

    def enqueue_inbound(self, message_id: uuid.UUID) -> None:
        if self.fail:
            raise EnqueueError("queue unavailable")
        self.enqueued.append(message_id)

    def enqueue_analysis(self, request_id: uuid.UUID, delay_seconds: int) -> None:
        if self.fail:
            raise EnqueueError("queue unavailable")
        self.analyses.append((request_id, delay_seconds))

    def enqueue_emission(self, request_id: uuid.UUID) -> None:
        if self.fail:
            raise EnqueueError("queue unavailable")
        self.emissions.append(request_id)
