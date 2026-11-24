"""Job queue boundary: RQ in production, a fake in tests."""

import uuid
from functools import lru_cache
from typing import Protocol

from redis import Redis
from rq import Queue

INBOUND_JOB = "apps.worker.jobs.process_inbound_message"
QUEUE_NAME = "default"


class EnqueueError(Exception):
    pass


class JobQueue(Protocol):
    def enqueue_inbound(self, message_id: uuid.UUID) -> None: ...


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


class FakeJobQueue:
    """Records enqueued message ids; set ``fail`` to simulate a broken queue."""

    def __init__(self, fail: bool = False) -> None:
        self.enqueued: list[uuid.UUID] = []
        self.fail = fail

    def enqueue_inbound(self, message_id: uuid.UUID) -> None:
        if self.fail:
            raise EnqueueError("queue unavailable")
        self.enqueued.append(message_id)
