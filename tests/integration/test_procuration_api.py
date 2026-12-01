"""Procuration JSON API: roles, isolation, derived status and audit without sensitive data."""

from datetime import date, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import AuditLog
from tests.integration.test_clients_api import CLIENT, h, login, seeded  # noqa: F401

BODY = {
    "servicos": ["PGDASD", "PARCELAMENTO"],
    "validade": (date.today() + timedelta(days=365)).isoformat(),
    "situacao": "ativa",
    "verificada_em": date.today().isoformat(),
    "forma_verificacao": "manual",
    "observacao": "segredo-que-nao-vai-pro-log",
}


def _client(app_client: TestClient) -> tuple[str, str]:
    tok = login(app_client, "gestor.a@x.com")
    return tok, app_client.post("/clients", json=CLIENT, headers=h(tok)).json()["id"]


def test_gestor_creates_replaces_reads_and_deletes(app_client: TestClient, seeded: None) -> None:  # noqa: F811
    tok, cid = _client(app_client)
    url = f"/clients/{cid}/procuration"
    assert app_client.get(url).status_code == 404
    created = app_client.put(url, json=BODY, headers=h(tok))
    assert created.status_code == 201
    out = created.json()
    assert out["utilizavel"] and out["situacao_efetiva"] == "ativa" and not out["desatualizada"]
    replaced = app_client.put(url, json={**BODY, "situacao": "revogada"}, headers=h(tok))
    assert replaced.status_code == 200 and not replaced.json()["utilizavel"]
    assert app_client.get(url).json()["situacao"] == "revogada"
    assert app_client.delete(url, headers=h(tok)).status_code == 204
    assert app_client.get(url).status_code == 404


def test_expired_and_pending_are_not_usable(app_client: TestClient, seeded: None) -> None:  # noqa: F811
    tok, cid = _client(app_client)
    url = f"/clients/{cid}/procuration"
    past = (date.today() - timedelta(days=1)).isoformat()
    out = app_client.put(url, json={**BODY, "validade": past}, headers=h(tok)).json()
    assert out["situacao"] == "ativa" and out["situacao_efetiva"] == "expirada"
    assert not out["utilizavel"]
    pend = app_client.put(url, json={**BODY, "situacao": "pendente"}, headers=h(tok)).json()
    assert not pend["utilizavel"]


def test_stale_verification_alert(app_client: TestClient, seeded: None) -> None:  # noqa: F811
    tok, cid = _client(app_client)
    old = (date.today() - timedelta(days=200)).isoformat()
    out = app_client.put(
        f"/clients/{cid}/procuration", json={**BODY, "verificada_em": old}, headers=h(tok)
    ).json()
    assert out["desatualizada"]


def test_invalid_values_are_422(app_client: TestClient, seeded: None) -> None:  # noqa: F811
    tok, cid = _client(app_client)
    bad = app_client.put(
        f"/clients/{cid}/procuration", json={**BODY, "situacao": "inventada"}, headers=h(tok)
    )
    assert bad.status_code == 422


def test_operator_403_csrf_403_other_office_404(app_client: TestClient, seeded: None) -> None:  # noqa: F811
    tok, cid = _client(app_client)
    url = f"/clients/{cid}/procuration"
    assert app_client.put(url, json=BODY).status_code == 403  # no CSRF header
    op = TestClient(app_client.app, follow_redirects=False)
    assert op.put(url, json=BODY, headers=h(login(op, "operador.a@x.com"))).status_code == 403
    assert op.get(url).status_code == 403
    other = TestClient(app_client.app, follow_redirects=False)
    ot = login(other, "gestor.b@x.com")
    assert other.put(url, json=BODY, headers=h(ot)).status_code == 404
    assert other.get(url).status_code == 404
    assert other.delete(url, headers=h(ot)).status_code == 404


def test_audit_has_no_free_text(app_client: TestClient, seeded: None, session: Session) -> None:  # noqa: F811
    tok, cid = _client(app_client)
    url = f"/clients/{cid}/procuration"
    app_client.put(url, json=BODY, headers=h(tok))
    app_client.put(url, json={**BODY, "situacao": "revogada"}, headers=h(tok))
    app_client.delete(url, headers=h(tok))
    session.expire_all()
    logs = session.scalars(
        select(AuditLog)
        .where(AuditLog.entidade == "client_procurations")
        .order_by(AuditLog.created_at)
    ).all()
    assert [a.acao for a in logs] == [
        "procuration_created",
        "procuration_updated",
        "procuration_deleted",
    ]
    assert "segredo-que-nao-vai-pro-log" not in str([a.detalhes for a in logs])
