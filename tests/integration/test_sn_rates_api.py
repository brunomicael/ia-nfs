"""Simples Nacional effective rates: JSON API and panel section (gestor only)."""

from fastapi.testclient import TestClient

from tests.integration.test_clients_api import CLIENT, h, login, seeded  # noqa: F401
from tests.integration.test_panel_clients import create_client, gestor, post  # noqa: F401

SEM = {"p_cbs": "2.3591", "p_ibs": "0.0260"}
RATES = {
    "competencia": "2027-01",
    "anexos": {"III": {"p_cbs": "2.3874", "p_ibs": "0.0263", "sem_redistribuicao_iss": SEM}},
}


def test_gestor_creates_replaces_lists_and_deletes(app_client: TestClient, seeded: None) -> None:  # noqa: F811
    tok = login(app_client, "gestor.a@x.com")
    cid = app_client.post("/clients", json=CLIENT, headers=h(tok)).json()["id"]
    url = f"/clients/{cid}/sn-rates"
    created = app_client.put(url, json=RATES, headers=h(tok))
    assert created.status_code == 201
    body = created.json()
    assert body["competencia"] == "2027-01-01"
    assert body["anexos"]["III"]["semRedistribuicaoISS"]["pIBSSN"] == "0.0260"
    replaced = app_client.put(
        url, json={**RATES, "anexos": {"III": {"p_cbs": "3", "p_ibs": "0.1"}}}, headers=h(tok)
    )
    assert replaced.status_code == 200 and replaced.json()["id"] == body["id"]
    listed = app_client.get(url).json()
    assert len(listed) == 1 and listed[0]["anexos"] == {"III": {"pCBSSN": "3", "pIBSSN": "0.1"}}
    assert app_client.delete(f"{url}/{body['id']}", headers=h(tok)).status_code == 204
    assert app_client.get(url).json() == []


def test_invalid_rates_are_422(app_client: TestClient, seeded: None) -> None:  # noqa: F811
    tok = login(app_client, "gestor.a@x.com")
    cid = app_client.post("/clients", json=CLIENT, headers=h(tok)).json()["id"]
    bad = {**RATES, "anexos": {"III": {"p_cbs": "150", "p_ibs": "1"}}}
    resp = app_client.put(f"/clients/{cid}/sn-rates", json=bad, headers=h(tok))
    assert resp.status_code == 422 and "entre 0 e 100" in resp.text


def test_operator_forbidden_other_office_404_and_csrf(app_client: TestClient, seeded: None) -> None:  # noqa: F811
    tok = login(app_client, "gestor.a@x.com")
    cid = app_client.post("/clients", json=CLIENT, headers=h(tok)).json()["id"]
    url = f"/clients/{cid}/sn-rates"
    assert app_client.put(url, json=RATES).status_code == 403  # no CSRF header
    op = TestClient(app_client.app, follow_redirects=False)
    assert op.put(url, json=RATES, headers=h(login(op, "operador.a@x.com"))).status_code == 403
    other = TestClient(app_client.app, follow_redirects=False)
    ot = login(other, "gestor.b@x.com")
    assert other.put(url, json=RATES, headers=h(ot)).status_code == 404
    assert other.get(url).status_code == 404


FORM = {"competencia": "2027-01", "anexo_III_p_cbs": "2,3874", "anexo_III_p_ibs": "0,0263",
        "anexo_III_sem_p_cbs": "2.3591", "anexo_III_sem_p_ibs": "0.0260"}  # fmt: skip


def test_panel_section_saves_and_shows_errors(gestor: TestClient) -> None:  # noqa: F811
    cid = create_client(gestor)
    page = f"/panel/clients/{cid}"
    assert "Alíquotas efetivas do Simples Nacional" in gestor.get(page).text
    ok = post(gestor, f"{page}/sn-rates", FORM, page)
    assert ok.status_code == 303
    html = gestor.get(page).text
    assert "01/2027" in html and "2.3874" in html and "2.3591" in html
    bad = post(gestor, f"{page}/sn-rates", {**FORM, "anexo_III_p_ibs": ""}, page)
    assert bad.status_code == 422 and "sublimite" in bad.text
    assert 'value="2,3874"' in bad.text  # input preserved
    none = post(gestor, f"{page}/sn-rates", {"competencia": "2027-02"}, page)
    assert none.status_code == 422 and "ao menos um anexo" in none.text
