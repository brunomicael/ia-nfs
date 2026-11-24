from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.templating import Jinja2Templates
from starlette.responses import Response

from core.security.deps import session_csrf_token

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
STATIC_DIR = Path(__file__).parent / "static"


def render(request: Request, name: str, *, status_code: int = 200, **context: Any) -> Response:
    context.setdefault("user", None)
    context["csrf_token"] = session_csrf_token(request)
    context["office_name"] = request.session.get("office_name", "")
    return templates.TemplateResponse(request, name, context, status_code=status_code)
