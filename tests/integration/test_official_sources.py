"""Official source register: seeded rows are 'to confirm'; only a human check makes them count."""

from datetime import date, timedelta

from sqlalchemy.orm import Session

from database.models import AuditLog, User
from modules.readiness.sources import (
    LEIAUTE_IBS_CBS,
    SEED_SOURCES,
    SourceIn,
    confirm_source,
    create_source,
    has_recent_source,
    list_sources,
)
from tests.integration.test_registry_service import make_user  # noqa: F401


def _gestor(session: Session) -> User:
    return make_user(session)


def test_unverified_source_does_not_count_and_confirmation_does(session: Session) -> None:
    user = _gestor(session)
    assunto, url, obs = SEED_SOURCES[0]
    row = create_source(session, user, SourceIn(assunto=assunto, url=url, observacao=obs))
    assert row.verificado_em is None
    assert not has_recent_source(session, user.tenant_id, LEIAUTE_IBS_CBS)
    confirm_source(session, user, row.id)
    assert has_recent_source(session, user.tenant_id, LEIAUTE_IBS_CBS)


def test_old_verification_expires(session: Session) -> None:
    user = _gestor(session)
    old = date.today() - timedelta(days=400)
    create_source(session, user, SourceIn(assunto="x", url="https://a.gov.br/x"),
                  verified=True, today=old)  # fmt: skip
    assert not has_recent_source(session, user.tenant_id, "x")
    assert has_recent_source(session, user.tenant_id, "x", max_age_days=500)


def test_url_must_be_https_and_isolated_by_tenant(session: Session) -> None:
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        SourceIn(assunto="x", url="http://a.gov.br/x")
    user = _gestor(session)
    create_source(session, user, SourceIn(assunto="x", url="https://a.gov.br/x"), verified=True)
    import uuid

    assert list_sources(session, uuid.uuid4()) == []
    assert has_recent_source(session, user.tenant_id, "x")


def test_creation_and_confirmation_are_audited(session: Session) -> None:
    from sqlalchemy import select

    user = _gestor(session)
    row = create_source(session, user, SourceIn(assunto="x", url="https://a.gov.br/x"))
    confirm_source(session, user, row.id)
    acoes = [
        a.acao
        for a in session.scalars(
            select(AuditLog).where(AuditLog.entidade == "official_source_checks")
        )
    ]
    assert sorted(acoes) == ["official_source_confirmed", "official_source_created"]


def test_seed_sources_are_idempotent_and_unconfirmed(session: Session) -> None:
    from modules.readiness.sources import load_seed_sources

    user = _gestor(session)
    assert load_seed_sources(session, user) == len(SEED_SOURCES)
    assert load_seed_sources(session, user) == 0
    assert all(r.verificado_em is None for r in list_sources(session, user.tenant_id))
