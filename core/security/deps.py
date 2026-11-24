"""FastAPI dependencies: authenticated user, role check and CSRF."""

import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from core.security.csrf import new_token, tokens_match
from database.models import User
from database.session import get_session

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class NotAuthenticated(Exception):
    """Raised when a protected route is accessed without a valid session."""


def current_user(request: Request, session: Annotated[Session, Depends(get_session)]) -> User:
    raw = request.session.get("user_id")
    user = None
    if raw:
        try:
            user = session.get(User, uuid.UUID(raw))
        except ValueError:
            user = None
    if user is None:
        raise NotAuthenticated
    return user


def require_gestor(user: Annotated[User, Depends(current_user)]) -> User:
    if user.papel != "gestor":
        raise HTTPException(status_code=403, detail="Ação permitida apenas ao gestor")
    return user


def session_csrf_token(request: Request) -> str:
    token = request.session.get("csrf")
    if not token:
        token = new_token()
        request.session["csrf"] = token
    return str(token)


async def verify_csrf(request: Request) -> None:
    """Header ``X-CSRF-Token`` (JSON clients) or form field ``csrf_token`` (panel forms)."""
    if request.method in SAFE_METHODS:
        return
    received = request.headers.get("x-csrf-token")
    if received is None and "form" in request.headers.get("content-type", ""):
        form = await request.form()
        value = form.get("csrf_token")
        received = value if isinstance(value, str) else None
    if not tokens_match(request.session.get("csrf"), received):
        raise HTTPException(status_code=403, detail="Token CSRF inválido")
