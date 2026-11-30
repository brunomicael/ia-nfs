"""GET /health: API status plus its dependencies (never leaks connection details)."""

import logging
from typing import Annotated

import httpx
import redis
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from core.config import Settings, get_settings
from core.tenancy import MultipleOfficesError, OfficeNotConfiguredError, get_office

router = APIRouter()
logger = logging.getLogger(__name__)

CHECK_TIMEOUT_S = 2


def check_database(url: str) -> str:
    engine = create_engine(url, connect_args={"connect_timeout": CHECK_TIMEOUT_S})
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return "ok"
    except Exception:
        logger.warning("health: database check failed", exc_info=False)
        return "unavailable"
    finally:
        engine.dispose()


def check_office(url: str) -> str:
    """`ok` when exactly one office exists, `not_configured` otherwise."""
    engine = create_engine(url, connect_args={"connect_timeout": CHECK_TIMEOUT_S})
    try:
        with Session(engine) as session:
            get_office(session)
        return "ok"
    except (OfficeNotConfiguredError, MultipleOfficesError):
        return "not_configured"
    except Exception:
        return "unavailable"
    finally:
        engine.dispose()


def check_redis(url: str) -> str:
    try:
        client = redis.Redis.from_url(
            url, socket_connect_timeout=CHECK_TIMEOUT_S, socket_timeout=CHECK_TIMEOUT_S
        )
        client.ping()
        return "ok"
    except Exception:
        logger.warning("health: redis check failed", exc_info=False)
        return "unavailable"


def check_http_service(url: str, path: str = "") -> str:
    """Optional services (DANFSe, RTC): `not_configured` without a URL, `ok` only on HTTP 200."""
    if not url:
        return "not_configured"
    try:
        response = httpx.get(url.rstrip("/") + path, timeout=CHECK_TIMEOUT_S)
    except Exception:
        return "unavailable"
    return "ok" if response.status_code == 200 else "unavailable"


@router.get("/health")
def health(settings: Annotated[Settings, Depends(get_settings)]) -> JSONResponse:
    checks = {
        "database": check_database(settings.database_url.get_secret_value()),
        "office": check_office(settings.database_url.get_secret_value()),
        "redis": check_redis(settings.redis_url.get_secret_value()),
        "danfse": check_http_service(settings.danfse_url, "/health/ready"),
        "rtc_simples": check_http_service(settings.rtc_simples_url, "/api/versao"),
    }
    # Only the services the MVP foundation depends on decide the overall status.
    healthy = checks["database"] == "ok" and checks["redis"] == "ok"
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={"status": "ok" if healthy else "unavailable", "checks": checks},
    )
