"""Derived procuration status and stale-verification alert (pure functions)."""

from datetime import date, timedelta

from database.models import ClientProcuration
from modules.procuration.service import effective_situacao, is_stale, is_usable

TODAY = date(2026, 12, 1)


def row(**kw: object) -> ClientProcuration:
    base: dict[str, object] = {"situacao": "ativa", "servicos": [], "forma_verificacao": "manual"}
    return ClientProcuration(**{**base, **kw})


def test_expired_by_validity_whatever_is_stored() -> None:
    r = row(validade=TODAY - timedelta(days=1))
    assert effective_situacao(r, TODAY) == "expirada"
    assert not is_usable(r, TODAY)


def test_valid_on_the_last_day_and_without_validity() -> None:
    assert is_usable(row(validade=TODAY), TODAY)
    assert is_usable(row(validade=None), TODAY)


def test_pending_and_revoked_are_never_usable() -> None:
    assert not is_usable(row(situacao="pendente"), TODAY)
    assert not is_usable(row(situacao="revogada"), TODAY)
    assert not is_usable(None, TODAY)


def test_stale_verification() -> None:
    assert is_stale(row(verificada_em=None), TODAY, 90)
    assert not is_stale(row(verificada_em=TODAY - timedelta(days=90)), TODAY, 90)
    assert is_stale(row(verificada_em=TODAY - timedelta(days=91)), TODAY, 90)
