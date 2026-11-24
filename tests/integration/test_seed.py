from sqlalchemy import func, select
from sqlalchemy.orm import Session

from database.models import Client, ClientContact, InvoiceProfile, Tenant, User
from scripts.seed import GESTOR_EMAIL, run


def counts(s: Session) -> tuple[int, ...]:
    return tuple(
        s.scalar(select(func.count()).select_from(m)) or 0
        for m in (Tenant, User, Client, ClientContact, InvoiceProfile)
    )


def test_seed_is_idempotent(session: Session) -> None:
    run(session, "pw-teste-123")
    session.flush()
    first = counts(session)
    assert first[:3] == (1, 2, 5)
    assert first[3] == 5 and first[4] >= 5
    run(session, "outra-senha")
    session.flush()
    assert counts(session) == first


def test_seed_users_have_hashed_passwords(session: Session) -> None:
    run(session, "pw-teste-123")
    user = session.scalar(select(User).where(User.email == GESTOR_EMAIL))
    assert user and user.papel == "gestor" and user.hash_senha.startswith("$argon2")
    assert "pw-teste-123" not in user.hash_senha
