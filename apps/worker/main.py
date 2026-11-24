"""Minimal RQ worker: connects to Redis and idles (real jobs arrive in later steps)."""

import logging

from redis import Redis
from rq import Queue, Worker

from core.config import get_settings

logger = logging.getLogger(__name__)
QUEUE_NAME = "default"


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    logger.info("starting worker with config: %s", settings.safe_summary())
    connection = Redis.from_url(settings.redis_url.get_secret_value())
    Worker([Queue(QUEUE_NAME, connection=connection)], connection=connection).work(
        with_scheduler=True  # delayed jobs (analysis after the grouping window)
    )


if __name__ == "__main__":
    main()
