from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import Request
from fastapi.templating import Jinja2Templates
from starlette.responses import Response

from core.security.deps import session_csrf_token

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
SP = ZoneInfo("America/Sao_Paulo")

STATUS_LABELS = {
    "received": "Recebida",
    "processing": "Em análise pela IA",
    "needs_human": "Precisa de atenção",
    "awaiting_info": "Aguardando informação",
    "awaiting_review": "Aguardando revisão",
    "rejected": "Rejeitada",
    "approved_emission": "Emissão aprovada",
    "blocked_credentialing": "Bloqueada (credenciamento)",
    "emission_error": "Erro na emissão",
    "issued": "Nota emitida",
    "ready_to_send": "Pronta para enviar",
    "sent": "Enviada",
    "cancelled": "Cancelada",
}


def localtime(value: datetime | None) -> str:
    """UTC in the database, America/Sao_Paulo on screen."""
    return value.astimezone(SP).strftime("%d/%m/%Y %H:%M") if value else ""


def brl(value: Decimal | str | None) -> str:
    if value is None or value == "":
        return ""
    amount = Decimal(str(value)).quantize(Decimal("0.01"))
    whole, cents = f"{amount:.2f}".split(".")
    groups = f"{int(whole):,}".replace(",", ".")
    return f"R$ {groups},{cents}"


def status_label(status: str) -> str:
    return STATUS_LABELS.get(status, status)


templates.env.filters["localtime"] = localtime
templates.env.filters["brl"] = brl
templates.env.filters["status_label"] = status_label
STATIC_DIR = Path(__file__).parent / "static"


def render(request: Request, name: str, *, status_code: int = 200, **context: Any) -> Response:
    context.setdefault("user", None)
    context["csrf_token"] = session_csrf_token(request)
    context["office_name"] = request.session.get("office_name", "")
    return templates.TemplateResponse(request, name, context, status_code=status_code)
