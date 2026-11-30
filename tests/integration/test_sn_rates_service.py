from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import AuditLog, SnAliquotaEfetiva
from modules.sn_rates import service
from modules.sn_rates.schemas import SnRatesIn
from tests.integration.review_world import World

III = {"p_cbs": "2.3874", "p_ibs": "0.0263"}


def rates(competencia: str = "2027-01", p_cbs: str = "2.3874") -> SnRatesIn:
    return SnRatesIn(competencia=competencia, anexos={"III": {**III, "p_cbs": p_cbs}})


@pytest.fixture
def w(session: Session) -> World:
    return World(session)


def test_create_then_replace_the_same_month(w: World) -> None:
    row, created = service.upsert_rates(w.session, w.gestor, w.client.id, rates())
    assert created and row.competencia == date(2027, 1, 1)
    again, created = service.upsert_rates(w.session, w.gestor, w.client.id, rates(p_cbs="3"))
    assert not created and again.id == row.id
    rows = w.session.scalars(select(SnAliquotaEfetiva)).all()
    assert len(rows) == 1 and rows[0].anexos["III"]["pCBSSN"] == "3"
    acoes = [a.acao for a in w.session.scalars(select(AuditLog))]
    assert "sn_rates_created" in acoes and "sn_rates_replaced" in acoes
    replaced = w.session.scalars(select(AuditLog).where(AuditLog.acao == "sn_rates_replaced")).one()
    assert replaced.actor == str(w.gestor.id)
    assert (replaced.detalhes or {})["competencia"] == "2027-01"


def test_find_rates_by_any_day_of_the_month(w: World) -> None:
    service.upsert_rates(w.session, w.gestor, w.client.id, rates())
    found = service.find_rates(w.session, w.tenant.id, w.client.id, date(2027, 1, 20))
    assert found is not None
    assert service.find_rates(w.session, w.tenant.id, w.client.id, date(2027, 2, 1)) is None


def test_list_and_delete(w: World) -> None:
    service.upsert_rates(w.session, w.gestor, w.client.id, rates("2027-01"))
    row, _ = service.upsert_rates(w.session, w.gestor, w.client.id, rates("2027-02"))
    listed = service.list_rates(w.session, w.gestor, w.client.id)
    assert [r.competencia.month for r in listed] == [2, 1]
    service.delete_rates(w.session, w.gestor, w.client.id, row.id)
    assert len(service.list_rates(w.session, w.gestor, w.client.id)) == 1
    assert w.session.scalars(select(AuditLog).where(AuditLog.acao == "sn_rates_deleted")).one()


def test_other_office_is_not_found(w: World, session: Session) -> None:
    row, _ = service.upsert_rates(w.session, w.gestor, w.client.id, rates())
    other = World(session, cnpj="11444777000161")
    with pytest.raises(service.NotFoundError):
        service.list_rates(session, other.gestor, w.client.id)
    with pytest.raises(service.NotFoundError):
        service.upsert_rates(session, other.gestor, w.client.id, rates())
    with pytest.raises(service.NotFoundError):
        service.delete_rates(session, other.gestor, other.client.id, row.id)
