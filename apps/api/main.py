import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import Response
from starlette.types import ASGIApp

from apps.api.routers import (
    clients,
    documents,
    health,
    readiness,
    requests,
    session,
    settings_ai,
    settings_auto_replies,
    whatsapp,
)
from apps.panel import auth as panel_auth
from apps.panel import clients as panel_clients
from apps.panel import queue as panel_queue
from apps.panel import readiness as panel_readiness
from apps.panel import settings_ai as panel_settings_ai
from apps.panel import settings_auto_replies as panel_settings_auto_replies
from apps.panel.common import STATIC_DIR
from core.config import get_settings
from core.security.deps import NotAuthenticated
from modules.clients.service import ConflictError, NotFoundError
from modules.review.service import RequestNotFoundError

logger = logging.getLogger(__name__)


class AppSessionMiddleware(SessionMiddleware):
    """Signed-cookie session configured from settings when the middleware stack is built
    (first request), so importing the app does not require a configured environment."""

    def __init__(self, app: ASGIApp) -> None:
        settings = get_settings()
        super().__init__(
            app,
            secret_key=settings.session_secret.get_secret_value(),
            session_cookie="session",
            same_site="lax",
            https_only=settings.app_env != "dev",
            max_age=60 * 60 * 12,
        )


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()  # fails fast on invalid configuration (e.g. NFSE_AMBIENTE)
    logging.basicConfig(level=logging.INFO)
    logger.info("starting api with config: %s", settings.safe_summary())
    yield


async def not_authenticated_handler(request: Request, _exc: Exception) -> Response:
    if request.url.path.startswith("/panel"):
        return RedirectResponse("/panel/login", status_code=303)
    return JSONResponse({"detail": "Não autenticado"}, status_code=401)


async def not_found_handler(_request: Request, exc: Exception) -> Response:
    return JSONResponse({"detail": str(exc)}, status_code=404)


async def conflict_handler(_request: Request, exc: Exception) -> Response:
    return JSONResponse({"detail": str(exc)}, status_code=409)


async def request_not_found_handler(request: Request, exc: Exception) -> Response:
    if request.url.path.startswith("/panel"):
        return HTMLResponse("<h1>Solicitação não encontrada</h1>", status_code=404)
    return JSONResponse({"detail": str(exc)}, status_code=404)


app = FastAPI(title="contabil-ai", lifespan=lifespan)
app.add_middleware(AppSessionMiddleware)
app.add_exception_handler(NotAuthenticated, not_authenticated_handler)
app.add_exception_handler(NotFoundError, not_found_handler)
app.add_exception_handler(ConflictError, conflict_handler)
app.add_exception_handler(RequestNotFoundError, request_not_found_handler)
app.mount("/panel/static", StaticFiles(directory=STATIC_DIR), name="panel-static")
app.include_router(health.router)
app.include_router(session.router)
app.include_router(clients.router)
app.include_router(readiness.router)
app.include_router(settings_ai.router)
app.include_router(settings_auto_replies.router)
app.include_router(requests.router)
app.include_router(documents.router)
app.include_router(whatsapp.router)
app.include_router(panel_auth.router)
app.include_router(panel_clients.router)
app.include_router(panel_queue.router)
app.include_router(panel_readiness.router)
app.include_router(panel_settings_ai.router)
app.include_router(panel_settings_auto_replies.router)
