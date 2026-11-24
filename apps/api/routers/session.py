from typing import Annotated

from fastapi import APIRouter, Depends, Request

from core.security.deps import current_user, session_csrf_token
from database.models import User

router = APIRouter()


@router.get("/session")
def session_info(request: Request, user: Annotated[User, Depends(current_user)]) -> dict[str, str]:
    """Who is logged in plus the CSRF token JSON clients must send as X-CSRF-Token."""
    return {"nome": user.nome, "papel": user.papel, "csrf_token": session_csrf_token(request)}
