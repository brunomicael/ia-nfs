"""Panel login, logout and home."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.responses import Response

from apps.panel.common import render
from core.audit import record
from core.security.csrf import new_token
from core.security.deps import current_user, verify_csrf
from core.security.passwords import verify_password
from database.models import Tenant, User
from database.session import get_session
from modules.ai_settings.service import alerts
from modules.review.service import pending_count

router = APIRouter(prefix="/panel")
GENERIC_LOGIN_ERROR = "E-mail ou senha incorretos."


@router.get("/login")
def login_form(request: Request) -> Response:
    if request.session.get("user_id"):
        return RedirectResponse("/panel/", status_code=303)
    return render(request, "login.html")


@router.post("/login", dependencies=[Depends(verify_csrf)])
def login(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    email: Annotated[str, Form()],
    password: Annotated[str, Form()],
) -> Response:
    user = session.scalar(select(User).where(User.email == email.strip().lower()))
    if not verify_password(user.hash_senha if user else None, password) or user is None:
        return render(request, "login.html", status_code=401, error=GENERIC_LOGIN_ERROR)
    request.session.clear()  # new session on login (prevents fixation)
    request.session["user_id"] = str(user.id)
    request.session["csrf"] = new_token()
    office = session.get(Tenant, user.tenant_id)
    request.session["office_name"] = office.nome if office else ""
    record(session, tenant_id=user.tenant_id, actor=str(user.id), acao="login",
           entidade="users", entidade_id=user.id)  # fmt: skip
    return RedirectResponse("/panel/", status_code=303)


@router.post("/logout", dependencies=[Depends(verify_csrf)])
def logout(request: Request) -> Response:
    request.session.clear()
    return RedirectResponse("/panel/login", status_code=303)


@router.get("/")
def home(
    request: Request,
    user: Annotated[User, Depends(current_user)],
    session: Annotated[Session, Depends(get_session)],
) -> Response:
    # AI alerts are for the manager (the one who can fix them).
    ai_alerts = alerts(session, user.tenant_id) if user.papel == "gestor" else []
    pending = pending_count(session, user)
    return render(request, "home.html", user=user, alerts=ai_alerts, pending=pending)
