import uuid
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi import HTTPException

from core.security.csrf import new_token, tokens_match
from core.security.deps import require_gestor
from core.security.passwords import hash_password, verify_password


def test_hash_is_argon2_and_verifies() -> None:
    h = hash_password("s3nha-forte")
    assert h.startswith("$argon2")
    assert "s3nha-forte" not in h
    assert verify_password(h, "s3nha-forte")
    assert not verify_password(h, "errada")


def test_unknown_user_never_verifies() -> None:
    assert not verify_password(None, "qualquer")


def test_csrf_tokens() -> None:
    t = new_token()
    assert tokens_match(t, t)
    assert not tokens_match(t, "outro")
    assert not tokens_match(t, None)
    assert not tokens_match(None, t)


def _user(papel: str) -> Any:
    return cast(Any, SimpleNamespace(id=uuid.uuid4(), papel=papel))


def test_gestor_allowed_operador_forbidden() -> None:
    u = _user("gestor")
    assert require_gestor(u) is u
    with pytest.raises(HTTPException) as exc:
        require_gestor(_user("operador"))
    assert exc.value.status_code == 403
