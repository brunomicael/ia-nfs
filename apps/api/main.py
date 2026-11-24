import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from apps.api.routers import health
from core.config import get_settings

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()  # fails fast on invalid configuration (e.g. NFSE_AMBIENTE)
    logging.basicConfig(level=logging.INFO)
    logger.info("starting api with config: %s", settings.safe_summary())
    yield


app = FastAPI(title="contabil-ai", lifespan=lifespan)
app.include_router(health.router)
