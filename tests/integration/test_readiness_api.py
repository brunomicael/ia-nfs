"""Readiness API: roles, isolation, computed from registered data."""

from datetime import date, timedelta

from fastapi.testclient import TestClient

from modules.readiness.checklist import NOTICE
from tests.integration.test_clients_api import CLIENT, h, login, seeded  # noqa: F401


def _make(app_client: TestClient) -> tuple[str, str]:
    tok = login(app_client, "gestor.a@x.com")
    return tok, app_client.post("/clients", json=CLIENT, headers=h(tok)).json()["id"]


def _phase(body: dict, code: str) -> dict:  # type: ignore[type-arg]
    return next(p for p in body["fases"] if p["fase"] == code)


def test_client_readiness_reflects_registered_data(app_client: TestClient, seeded: None) -> None:  # noqa: F811
    tok, cid = _make(app_client)
    body = app_client.get(f"/clients/{cid}/readiness").json()
    assert body["aviso"] == NOTICE
    assert not _phase(body, "pgdas")["pronto"]
    app_client.put(
        f"/clients/{cid}/procuration",
        json={
            "servicos": ["PGDASD"],
            "situacao": "ativa",
            "validade": (date.today() + timedelta(days=30)).isoformat(),
        },
        headers=h(tok),
    )
    crit = {
        c["codigo"]: c
        for c in _phase(app_client.get(f"/clients/{cid}/readiness").json(), "pgdas")["criterios"]
    }
    assert crit["procuracao"]["status"] == "ok" and crit["servico_pgdasd"]["status"] == "ok"
    assert crit["fonte_integra"]["status"] == "faltando"  # sources are not confirmed


def test_office_matrix_lists_active_clients_only(app_client: TestClient, seeded: None) -> None:  # noqa: F811
    tok, cid = _make(app_client)
    other = {**CLIENT, "cnpj": "11444777000161", "razao_social": "Outro"}
    cid2 = app_client.post("/clients", json=other, headers=h(tok)).json()["id"]
    app_client.delete(f"/clients/{cid2}", headers=h(tok))  # deactivate
    ids = [c["client_id"] for c in app_client.get("/readiness").json()["clientes"]]
    assert ids == [cid]


def test_operator_403_and_other_office_404_and_empty_matrix(
    app_client: TestClient,
    seeded: None,  # noqa: F811
) -> None:
    _, cid = _make(app_client)
    op = TestClient(app_client.app, follow_redirects=False)
    login(op, "operador.a@x.com")
    assert op.get(f"/clients/{cid}/readiness").status_code == 403
    assert op.get("/readiness").status_code == 403
    other = TestClient(app_client.app, follow_redirects=False)
    login(other, "gestor.b@x.com")
    assert other.get(f"/clients/{cid}/readiness").status_code == 404
    assert other.get("/readiness").json()["clientes"] == []
    assert TestClient(app_client.app).get("/readiness").status_code == 401
