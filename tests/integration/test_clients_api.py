import re
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from core.security.passwords import hash_password
from database.models import Tenant, User

PASSWORD = "senha-segura-123"
CLIENT = {
    "cnpj": "11.222.333/0001-81", "razao_social": "Pinturas Ltda",
    "regime_tributario": "simples_nacional", "municipio_ibge": "3106200", "uf": "MG",
}  # fmt: skip
PROFILE = {
    "nome": "Serviço de pintura", "palavras_chave": ["pintura"],
    "cod_servico_nacional": "07.02.01", "descricao_padrao": "Pintura predial",
    "aliquota_iss": "2.5",
}  # fmt: skip


@pytest.fixture
def seeded(engine: Engine) -> None:
    with Session(engine) as s:
        for nome, cnpj, papeis in (
            ("A", "11222333000181", ("gestor", "operador")),
            ("B", "11444777000161", ("gestor",)),
        ):
            t = Tenant(nome=nome, cnpj=cnpj)
            s.add(t)
            s.flush()
            for papel in papeis:
                s.add(User(tenant_id=t.id, nome=papel, email=f"{papel}.{nome.lower()}@x.com",
                           hash_senha=hash_password(PASSWORD), papel=papel))  # fmt: skip
        s.commit()


def login(c: TestClient, email: str) -> str:
    html = c.get("/panel/login").text
    tok = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert tok
    r = c.post("/panel/login", data={"email": email, "password": PASSWORD, "csrf_token": tok[1]})
    assert r.status_code == 303
    return str(c.get("/session").json()["csrf_token"])


def h(token: str) -> dict[str, str]:
    return {"X-CSRF-Token": token}


def test_requires_authentication(app_client: TestClient, seeded: None) -> None:
    assert app_client.get("/clients").status_code == 401
    assert app_client.post("/clients", json=CLIENT).status_code == 401


def test_operador_forbidden(app_client: TestClient, seeded: None) -> None:
    tok = login(app_client, "operador.a@x.com")
    assert app_client.get("/clients", headers=h(tok)).status_code == 403
    assert app_client.post("/clients", json=CLIENT, headers=h(tok)).status_code == 403
    gestor = TestClient(app_client.app, follow_redirects=False)
    gt = login(gestor, "gestor.a@x.com")
    assert gestor.get("/clients", headers=h(gt)).json() == []  # nothing was written


def test_write_requires_csrf_header(app_client: TestClient, seeded: None) -> None:
    login(app_client, "gestor.a@x.com")
    assert app_client.post("/clients", json=CLIENT).status_code == 403


def test_create_validate_conflict(app_client: TestClient, seeded: None) -> None:
    tok = login(app_client, "gestor.a@x.com")
    r = app_client.post("/clients", json=CLIENT, headers=h(tok))
    assert r.status_code == 201
    body = r.json()
    assert body["cnpj"] == "11222333000181" and body["opcao_ibs_cbs"] == "nao_informado"
    assert app_client.post("/clients", json=CLIENT, headers=h(tok)).status_code == 409
    bad: dict[str, Any] = {**CLIENT, "cnpj": "11.222.333/0001-82"}
    assert app_client.post("/clients", json=bad, headers=h(tok)).status_code == 422
    bad = {**CLIENT, "cnpj": "11.444.777/0001-61", "municipio_ibge": "123"}
    assert app_client.post("/clients", json=bad, headers=h(tok)).status_code == 422


def test_contacts_and_profiles_flow(app_client: TestClient, seeded: None) -> None:
    tok = login(app_client, "gestor.a@x.com")
    cid = app_client.post("/clients", json=CLIENT, headers=h(tok)).json()["id"]
    contacts = f"/clients/{cid}/contacts"
    profiles = f"/clients/{cid}/invoice-profiles"
    r = app_client.post(
        contacts,
        headers=h(tok),
        json={"telefone": "(31) 99999-9999", "autorizado_a_solicitar": True},
    )
    assert r.status_code == 201 and r.json()["telefone_e164"] == "+5531999999999"
    dup = app_client.post(contacts, json={"telefone": "31999999999"}, headers=h(tok))
    assert dup.status_code == 409
    bad_phone = app_client.post(contacts, json={"telefone": "abc"}, headers=h(tok))
    assert bad_phone.status_code == 422

    r = app_client.post(profiles, json=PROFILE, headers=h(tok))
    assert r.status_code == 201 and r.json()["ativo"] is True
    pid = r.json()["id"]
    missing = {k: v for k, v in PROFILE.items() if k != "cod_servico_nacional"}
    assert app_client.post(profiles, json=missing, headers=h(tok)).status_code == 422
    high = {**PROFILE, "aliquota_iss": "5.5"}
    assert app_client.post(profiles, json=high, headers=h(tok)).status_code == 422
    d = app_client.delete(f"/clients/{cid}/invoice-profiles/{pid}", headers=h(tok))
    assert d.status_code == 200 and d.json()["ativo"] is False
    dc = app_client.delete(f"/clients/{cid}", headers=h(tok))
    assert dc.json()["situacao"] == "inativo"
    assert app_client.get(f"/clients/{cid}").json()["situacao"] == "inativo"


def test_other_tenant_gets_404(app_client: TestClient, seeded: None) -> None:
    tok = login(app_client, "gestor.a@x.com")
    cid = app_client.post("/clients", json=CLIENT, headers=h(tok)).json()["id"]
    other = TestClient(app_client.app, follow_redirects=False)
    ot = login(other, "gestor.b@x.com")
    assert other.get(f"/clients/{cid}", headers=h(ot)).status_code == 404
    assert other.put(f"/clients/{cid}", json=CLIENT, headers=h(ot)).status_code == 404
    assert other.get(f"/clients/{cid}/contacts", headers=h(ot)).status_code == 404
    assert other.get("/clients", headers=h(ot)).json() == []


def test_profile_preview_codes(app_client: TestClient, seeded: None) -> None:
    tok = login(app_client, "gestor.a@x.com")
    cid = app_client.post("/clients", json=CLIENT, headers=h(tok)).json()["id"]
    profiles = f"/clients/{cid}/invoice-profiles"
    r = app_client.post(
        profiles, json={**PROFILE, "c_ativ_sn": "01", "c_class_trib": "000001"}, headers=h(tok)
    )
    assert r.status_code == 201
    assert (r.json()["c_ativ_sn"], r.json()["c_class_trib"]) == ("01", "000001")
    blank = app_client.post(
        profiles, json={**PROFILE, "c_ativ_sn": " ", "c_class_trib": ""}, headers=h(tok)
    )
    assert blank.status_code == 201 and blank.json()["c_ativ_sn"] is None
    for bad in ({"c_ativ_sn": "AB"}, {"c_ativ_sn": "1"}, {"c_class_trib": "00001"}):
        resp = app_client.post(profiles, json={**PROFILE, **bad}, headers=h(tok))
        assert resp.status_code == 422, bad
